# SPDX-License-Identifier: AGPL-3.0-or-later
"""Provedores de modelos de linguagem para o assistente: uma fila de modelos em ordem de prioridade.

Cada item da fila é um provedor e um modelo (e, conforme o provedor, chave, endereço, região ou projeto). O
assistente tenta o primeiro; se estiver no limite de uso, sobrecarregado, sem resposta ou retirado, passa ao
seguinte. A fila fica em assistente.json, na pasta de configuração, legível só pelo usuário (as chaves nunca
voltam para a interface).

Formas de acesso:
  gemini      API do Gemini (Google AI Studio), com chave
  vertex      Gemini no Vertex AI (Google Cloud), com o token do gcloud
  anthropic   Claude (API da Anthropic), com chave; usa o SDK oficial (pip install anthropic)
  bedrock     Amazon Bedrock (Amazon Nova e outros), com chave de API do Bedrock e região
  compativel  qualquer serviço no padrão de chat completions: OpenAI (ChatGPT), Mistral, xAI (Grok), DeepSeek,
              Groq, OpenRouter, Together, Moonshot (Kimi), MiniMax, Alibaba (Qwen), e os modelos locais do
              Ollama e do LM Studio (sem chave)
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request
import uuid

from ..config import DIR_CONFIG

log = logging.getLogger("tabsus.bi")

ARQ_FILA = DIR_CONFIG / "assistente.json"

# serviços no padrão de chat completions: endereço base, se pede chave, se aceita saída JSON forçada
COMPATIVEIS = {
    "openai": {"rotulo": "OpenAI (ChatGPT)", "endereco": "https://api.openai.com/v1", "json": True},
    "mistral": {"rotulo": "Mistral", "endereco": "https://api.mistral.ai/v1", "json": True},
    "xai": {"rotulo": "xAI (Grok)", "endereco": "https://api.x.ai/v1", "json": True},
    "deepseek": {"rotulo": "DeepSeek", "endereco": "https://api.deepseek.com/v1", "json": True},
    "groq": {"rotulo": "Groq (Llama, Qwen, Kimi e outros)", "endereco": "https://api.groq.com/openai/v1", "json": True},
    "openrouter": {"rotulo": "OpenRouter (centenas de modelos)", "endereco": "https://openrouter.ai/api/v1", "json": True},
    "together": {"rotulo": "Together AI", "endereco": "https://api.together.xyz/v1", "json": True},
    "moonshot": {"rotulo": "Moonshot (Kimi)", "endereco": "https://api.moonshot.ai/v1", "json": True},
    "minimax": {"rotulo": "MiniMax", "endereco": "https://api.minimax.io/v1", "json": False},
    "qwen": {"rotulo": "Alibaba Cloud (Qwen)", "endereco": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
             "json": True},
    "ollama": {"rotulo": "Ollama (modelo local)", "endereco": "http://localhost:11434/v1", "json": True, "local": True},
    "lmstudio": {"rotulo": "LM Studio (modelo local)", "endereco": "http://localhost:1234/v1", "json": False, "local": True},
    "outro": {"rotulo": "Outro serviço compatível (informe o endereço)", "endereco": "", "json": False},
}
PROVEDORES = {
    "gemini": {"rotulo": "Google Gemini (AI Studio)", "campos": ["chave"], "exemplo": "gemini-flash-latest"},
    "vertex": {"rotulo": "Google Gemini (Vertex AI)", "campos": ["projeto", "regiao"], "exemplo": "gemini-flash-latest"},
    "anthropic": {"rotulo": "Anthropic (Claude)", "campos": ["chave"], "exemplo": "claude-opus-5-5"},
    "bedrock": {"rotulo": "Amazon Bedrock (Amazon Nova e outros)", "campos": ["chave", "regiao"]},
    **{k: {"rotulo": v["rotulo"], "campos": ([] if v.get("local") else ["chave"]) + (["endereco"] if k == "outro" else []),
           "compativel": True, "local": bool(v.get("local"))} for k, v in COMPATIVEIS.items()},
}


class ErroProvedor(RuntimeError):
    pass


class Indisponivel(ErroProvedor):
    """Passageiro ou do modelo (limite, sobrecarga, sem resposta, retirado): vale tentar o próximo da fila."""

    def __init__(self, msg: str, codigo=None):
        super().__init__(msg)
        self.codigo = codigo


# ------------------------------------------------------------------ fila (configuração)

def ler_fila() -> list[dict] | None:
    """Fila gravada (pode estar vazia: modo manual); None se nunca foi configurada aqui."""
    try:
        d = json.loads(ARQ_FILA.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return []
    return [i for i in d.get("fila", []) if i.get("provedor") in PROVEDORES]


def gravar_fila(fila: list[dict]) -> None:
    ARQ_FILA.parent.mkdir(parents=True, exist_ok=True)
    tmp = ARQ_FILA.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)   # só o usuário lê (chaves)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"fila": fila}, f, ensure_ascii=False, indent=1)
    os.replace(tmp, ARQ_FILA)


def da_configuracao_antiga(a: dict) -> list[dict]:
    """Seção [assistente] do bi.toml (versões anteriores): Gemini com modelo principal e reservas."""
    prov = {"gemini_api": "gemini", "vertex": "vertex"}.get(a.get("provedor"))
    if not prov:
        return []
    base = {k: a[k] for k in ("chave", "projeto", "regiao") if a.get(k)}
    modelos = list(dict.fromkeys([a.get("modelo") or "gemini-flash-latest"] + [m for m in a.get("reserva", []) if m]))
    return [{"id": f"antigo-{i}", "provedor": prov, "modelo": m, "ativo": True, **base} for i, m in enumerate(modelos)]


def para_interface(fila: list[dict]) -> list[dict]:
    """A fila sem as chaves (só se há chave gravada)."""
    return [{**{k: v for k, v in i.items() if k != "chave"}, "tem_chave": bool(i.get("chave"))} for i in fila]


def mesclar(nova: list[dict], atual: list[dict] | None) -> list[dict]:
    """Fila vinda da interface: item sem chave preenchida mantém a chave já gravada (pelo id)."""
    # a chave só acompanha o item se provedor e endereço não mudaram (não vai para outro servidor)
    chaves = {i["id"]: (i.get("chave"), i["provedor"], endereco(i)) for i in atual or [] if i.get("id")}
    out = []
    for i in nova:
        prov = i.get("provedor")
        if prov not in PROVEDORES or not str(i.get("modelo") or "").strip():
            continue
        item = {"id": i.get("id") or uuid.uuid4().hex[:10], "provedor": prov, "modelo": str(i["modelo"]).strip(),
                "ativo": bool(i.get("ativo", True))}
        if i.get("rapido"):
            item["rapido"] = True   # tenta primeiro; os demais só se a resposta dele não passar na validação
        for k in ("projeto", "regiao", "endereco"):
            if str(i.get(k) or "").strip():
                item[k] = str(i[k]).strip()
        chave = str(i.get("chave") or "").strip()
        if chave:
            item["chave"] = chave
        elif not i.get("apagar_chave") and item["id"] in chaves:
            chave_ant, prov_ant, end_ant = chaves[item["id"]]
            if chave_ant and prov_ant == prov and end_ant == endereco(item):
                item["chave"] = chave_ant
        out.append(item)
    return out


def rotulo(item: dict) -> str:
    return f"{PROVEDORES[item['provedor']]['rotulo']}: {item['modelo']}"


# ------------------------------------------------------------------ chamada a um modelo

def _http(url: str, corpo: dict | None, cab: dict, limite_s: int, nome: str) -> dict:
    req = urllib.request.Request(url, data=json.dumps(corpo).encode() if corpo is not None else None,
                                 headers={"Content-Type": "application/json", **cab}, method="POST" if corpo is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=limite_s) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        detalhe = e.read().decode(errors="replace")[:400]
        if e.code in (404, 429, 500, 502, 503, 504, 529):
            motivo = {404: "modelo não encontrado ou retirado", 429: "limite de uso"}.get(e.code, "sobrecarregado")
            raise Indisponivel(f"{nome}: {motivo} (código {e.code})", e.code) from None
        if e.code in (401, 403):
            raise ErroProvedor(f"{nome}: acesso negado (código {e.code}); confira a chave") from None
        raise ErroProvedor(f"{nome} respondeu {e.code}: {detalhe}") from None
    except (TimeoutError, urllib.error.URLError) as e:
        motivo = getattr(e, "reason", e)
        if isinstance(motivo, TimeoutError) or isinstance(e, TimeoutError):
            raise Indisponivel(f"{nome}: sem resposta em {limite_s} s") from None
        raise Indisponivel(f"{nome}: sem conexão ({motivo})") from None


_token = (0.0, "")


def _token_vertex() -> str:
    global _token
    t, valor = _token
    if valor and time.time() - t < 45 * 60:
        return valor
    if not shutil.which("gcloud"):
        raise ErroProvedor("Vertex AI configurado, mas o gcloud não está instalado")
    p = subprocess.run(["gcloud", "auth", "print-access-token"], capture_output=True, text=True, timeout=60, check=False)
    if p.returncode != 0 or not p.stdout.strip():
        raise ErroProvedor(f"gcloud não forneceu token: {p.stderr.strip()[:300]} (rode: gcloud auth login)")
    _token = (time.time(), p.stdout.strip())
    return _token[1]


def _gemini(item, sistema, usuario, json_saida, temperatura, limite_s, esquema=None, max_saida=None) -> str:
    modelo = item["modelo"]
    if item["provedor"] == "gemini":
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent"
        cab = {"x-goog-api-key": item.get("chave", "")}
    else:
        regiao = item.get("regiao") or "global"
        host = "aiplatform.googleapis.com" if regiao == "global" else f"{regiao}-aiplatform.googleapis.com"
        url = f"https://{host}/v1/projects/{item.get('projeto')}/locations/{regiao}/publishers/google/models/{modelo}:generateContent"
        cab = {"Authorization": f"Bearer {_token_vertex()}"}
    if modelo.startswith("gemma"):   # Gemma: sem instrução de sistema nem saída JSON forçada
        corpo = {"contents": [{"role": "user", "parts": [{"text": sistema + "\n\n" + usuario}]}],
                 "generationConfig": {"temperature": temperatura}}
    else:
        corpo = {"systemInstruction": {"parts": [{"text": sistema}]},
                 "contents": [{"role": "user", "parts": [{"text": usuario}]}],
                 "generationConfig": {"temperature": temperatura,
                                      **({"responseMimeType": "application/json"} if json_saida else {})}}
    d = _http(url, corpo, cab, limite_s, "Gemini")
    try:
        return "".join(p.get("text", "") for p in d["candidates"][0]["content"]["parts"])
    except (KeyError, IndexError):
        raise ErroProvedor(f"resposta inesperada do Gemini: {json.dumps(d)[:300]}") from None


def _anthropic(item, sistema, usuario, json_saida, temperatura, limite_s, esquema=None, max_saida=None) -> str:
    try:
        import anthropic
    except ImportError:
        raise ErroProvedor("para usar o Claude, instale o SDK oficial: pip install anthropic") from None
    cliente = anthropic.Anthropic(api_key=item.get("chave"), timeout=float(limite_s), max_retries=0)
    try:
        # o sistema é sempre o mesmo: marcado para o cache de prompt (as perguntas seguintes pagam ~10% por ele)
        r = cliente.messages.create(model=item["modelo"], max_tokens=max_saida or 4000,
                                    system=[{"type": "text", "text": sistema, "cache_control": {"type": "ephemeral"}}],
                                    messages=[{"role": "user", "content": usuario}])
    except anthropic.NotFoundError:
        raise Indisponivel(f"Claude: modelo {item['modelo']} não encontrado", 404) from None
    except anthropic.RateLimitError:
        raise Indisponivel("Claude: limite de uso", 429) from None
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
        raise ErroProvedor("Claude: acesso negado; confira a chave") from None
    except anthropic.APIStatusError as e:
        if e.status_code >= 500:
            raise Indisponivel(f"Claude: sobrecarregado (código {e.status_code})", e.status_code) from None
        raise ErroProvedor(f"Claude respondeu {e.status_code}: {e.message}") from None
    except (anthropic.APITimeoutError, anthropic.APIConnectionError) as e:
        raise Indisponivel(f"Claude: sem resposta ou sem conexão ({e.__class__.__name__})") from None
    if r.stop_reason == "refusal":
        raise Indisponivel("Claude recusou o pedido")
    return "".join(b.text for b in r.content if b.type == "text")


def _bedrock(item, sistema, usuario, json_saida, temperatura, limite_s, esquema=None, max_saida=None) -> str:
    regiao = item.get("regiao") or "us-east-1"
    url = f"https://bedrock-runtime.{regiao}.amazonaws.com/model/{urllib.request.quote(item['modelo'], safe='')}/converse"
    corpo = {"system": [{"text": sistema}], "messages": [{"role": "user", "content": [{"text": usuario}]}],
             "inferenceConfig": {"temperature": temperatura, **({"maxTokens": max_saida} if max_saida else {})}}
    d = _http(url, corpo, {"Authorization": f"Bearer {item.get('chave', '')}"}, limite_s, "Amazon Bedrock")
    try:
        return "".join(c.get("text", "") for c in d["output"]["message"]["content"])
    except (KeyError, TypeError):
        raise ErroProvedor(f"resposta inesperada do Bedrock: {json.dumps(d)[:300]}") from None


def endereco(item: dict) -> str:
    return (item.get("endereco") or COMPATIVEIS.get(item["provedor"], {}).get("endereco") or "").rstrip("/")


def _contexto_ollama(sistema: str, usuario: str, max_saida: int | None) -> int:
    """Janela de contexto do Ollama em degraus fixos: mudar o tamanho a cada pedido obrigaria a recarregar o modelo
    (e perder o início do pedido já lido). O padrão do Ollama (4 mil a 8 mil) cortaria o catálogo sem aviso."""
    preciso = (len(sistema) + len(usuario)) // 3 + (max_saida or 1024) + 256
    return 8192 if preciso <= 8192 else 16384 if preciso <= 16384 else 32768


def _ollama(item, sistema, usuario, json_saida, temperatura, limite_s, esquema=None, max_saida=None) -> str:
    """API própria do Ollama: tamanho de contexto, saída no formato do esquema e modelo mantido carregado."""
    base = endereco(item).removesuffix("/v1")
    corpo = {"model": item["modelo"], "stream": False, "keep_alive": "5m",
             "messages": [{"role": "system", "content": sistema}, {"role": "user", "content": usuario}],
             "options": {"temperature": temperatura, "num_ctx": _contexto_ollama(sistema, usuario, max_saida),
                         **({"num_predict": max_saida} if max_saida else {})}}
    if json_saida:
        corpo["format"] = esquema or "json"
        # modelos com raciocínio (qwen3, deepseek-r1...) gastariam o limite de saída pensando, e no processador
        # levam minutos; para montar o JSON da análise o raciocínio não ajuda
        corpo["think"] = False
    d = _http(base + "/api/chat", corpo, {}, limite_s, "Ollama")
    try:
        return d["message"]["content"] or ""
    except (KeyError, TypeError):
        raise ErroProvedor(f"resposta inesperada do Ollama: {json.dumps(d)[:300]}") from None


def _compativel(item, sistema, usuario, json_saida, temperatura, limite_s, esquema=None, max_saida=None) -> str:
    base = endereco(item)
    if not base:
        raise ErroProvedor("informe o endereço do serviço (ex.: http://localhost:8000/v1)")
    nome = PROVEDORES[item["provedor"]]["rotulo"]
    corpo = {"model": item["modelo"], "temperature": temperatura,
             "messages": [{"role": "system", "content": sistema}, {"role": "user", "content": usuario}]}
    if json_saida and COMPATIVEIS.get(item["provedor"], {}).get("json"):
        corpo["response_format"] = {"type": "json_object"}
    cab = {"Authorization": f"Bearer {item['chave']}"} if item.get("chave") else {}
    try:
        d = _http(base + "/chat/completions", corpo, cab, limite_s, nome)
    except ErroProvedor as e:
        if "response_format" not in corpo or isinstance(e, Indisponivel):
            raise
        corpo.pop("response_format")   # serviço que não aceita saída JSON forçada: o pedido já exige JSON
        d = _http(base + "/chat/completions", corpo, cab, limite_s, nome)
    try:
        return d["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        raise ErroProvedor(f"resposta inesperada de {nome}: {json.dumps(d)[:300]}") from None


def chamar(item: dict, sistema: str, usuario: str, json_saida: bool, temperatura: float, limite_s: int,
           esquema: dict | None = None, max_saida: int | None = None) -> str:
    """esquema: JSON Schema da resposta (Ollama segue à risca; os demais recebem só "responda em JSON");
    max_saida: limite de tokens da resposta (onde o provedor aceita sem afetar o raciocínio do modelo)."""
    prov = item["provedor"]
    fn = {"gemini": _gemini, "vertex": _gemini, "anthropic": _anthropic, "bedrock": _bedrock, "ollama": _ollama}.get(prov, _compativel)
    texto = fn(item, sistema, usuario, json_saida, temperatura, limite_s, esquema=esquema, max_saida=max_saida)
    if json_saida:   # modelos sem saída JSON forçada às vezes cercam o JSON com texto ou ```
        ini, fim = texto.find("{"), texto.rfind("}")
        if ini >= 0 and fim > ini:
            texto = texto[ini:fim + 1]
    return texto


# ------------------------------------------------------------------ modelos disponíveis

def listar_modelos(item: dict, limite_s: int = 20) -> list[str]:
    prov = item["provedor"]
    if prov == "gemini":
        d = _http("https://generativelanguage.googleapis.com/v1beta/models?pageSize=200", None,
                  {"x-goog-api-key": item.get("chave", "")}, limite_s, "Gemini")
        return sorted(m["name"].split("/", 1)[1] for m in d.get("models", [])
                      if "generateContent" in m.get("supportedGenerationMethods", []))
    if prov == "anthropic":
        try:
            import anthropic
        except ImportError:
            raise ErroProvedor("para usar o Claude, instale o SDK oficial: pip install anthropic") from None
        try:
            return [m.id for m in anthropic.Anthropic(api_key=item.get("chave"), timeout=float(limite_s)).models.list()]
        except anthropic.APIError as e:
            raise ErroProvedor(f"Claude: não foi possível listar os modelos ({e.__class__.__name__})") from None
    if PROVEDORES[prov].get("compativel"):
        cab = {"Authorization": f"Bearer {item['chave']}"} if item.get("chave") else {}
        d = _http(endereco(item) + "/models", None, cab, limite_s, PROVEDORES[prov]["rotulo"])
        return sorted(m["id"] for m in d.get("data", []) if m.get("id"))
    return []


def locais(limite_s: float = 1.5) -> list[dict]:
    """Ollama e LM Studio rodando neste computador, com os modelos instalados."""
    out = []
    for prov in ("ollama", "lmstudio"):
        try:
            with urllib.request.urlopen(COMPATIVEIS[prov]["endereco"] + "/models", timeout=limite_s) as r:
                modelos = sorted(m["id"] for m in json.loads(r.read()).get("data", []))
            out.append({"provedor": prov, "rotulo": COMPATIVEIS[prov]["rotulo"], "modelos": modelos})
        except (OSError, ValueError):
            pass
    return out
