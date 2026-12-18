# SPDX-License-Identifier: AGPL-3.0-or-later
"""Assistente em linguagem natural: pergunta → análise → resposta em português.

O modelo NUNCA escreve SQL. Ele recebe o catálogo (ids, rótulos, classes, agregações) e devolve um
JSON no formato do estado da interface (linhas, colunas, valores, filtros, recorte, visual). O servidor
valida esse JSON compilando-o pelo motor (ids só do catálogo, valores como parâmetros) e, se houver
erro, tenta de novo uma vez com o conjunto inteiro. Depois executa e escreve um resumo automático do resultado
(sem modelo); o comentário do modelo sobre o resultado é opcional (botão na interface).

Economia (contexto.py): só o conjunto e as variáveis que a pergunta pede, com apelidos curtos; regras só do
conjunto escolhido; início do pedido sempre igual (reaproveitado pelos provedores e pelo Ollama); saída JSON
forçada e curta; perguntas repetidas reaproveitam a análise sem chamar o modelo; modelo "rápido" primeiro.

Modelos: uma fila em ordem de prioridade, de qualquer provedor (ver provedores.py), configurada no painel
(menu ⋯ → Assistente de IA). Sem fila, vale a seção [assistente] do bi.toml de versões anteriores; sem nenhuma
das duas, a interface oferece o modo manual (copiar o pedido para qualquer chat de IA e colar a resposta).
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import threading
import time

from . import contexto, motor, provedores
from .metadados import Catalogo

log = logging.getLogger("tabsus.bi")

class ErroAssistente(RuntimeError):
    pass


# ------------------------------------------------------------------ acesso aos modelos

def configuracao(cfg: dict) -> dict:
    """Fila de modelos ativos (assistente.json; senão, [assistente] do bi.toml) e opções gerais."""
    antiga = dict(cfg.get("assistente") or {})
    fila = provedores.ler_fila()
    if fila is None:
        fila = provedores.da_configuracao_antiga(antiga)
    ativos = [i for i in fila if i.get("ativo", True)]
    return {"fila": ativos, "configurado": bool(ativos), "executar_ate_s": antiga.get("executar_ate_s", 120),
            "modelo": provedores.rotulo(ativos[0]) if ativos else None}


# item da fila -> instante até o qual não vale tentar de novo (limite diário, sobrecarga ou sem resposta)
_fora: dict[str, float] = {}
PAUSA_LIMITE = 30 * 60      # 429: limite de uso (o diário só volta no dia seguinte; tenta a cada 30 min)
PAUSA_SOBRECARGA = 3 * 60   # 5xx ou sem resposta


def gerar(a: dict, sistema: str, usuario: str, json_saida: bool, temperatura: float = 0.1, esquema: dict | None = None,
          max_saida: int | None = None, fase: int = 1, info: dict | None = None) -> str:
    """Tenta os modelos da fila na ordem. Modelo indisponível (limite, sobrecarga, sem resposta, retirado) fica
    de fora por alguns minutos, para a próxima pergunta não esperar por ele de novo; o último da fila ainda
    ganha novas tentativas com espera crescente. Modelos marcados como rápidos vão primeiro na fase 1 e por
    último na fase 2 (a nova tentativa depois de uma resposta que não passou na validação)."""
    todos = a.get("fila") or []
    if not todos:
        raise ErroAssistente("nenhum modelo configurado")
    rapidos = [i for i in todos if i.get("rapido")]
    if rapidos:
        outros = [i for i in todos if not i.get("rapido")]
        todos = rapidos + outros if fase == 1 else outros + rapidos
    agora_ = time.time()
    fila = [i for i in todos if _fora.get(i["id"], 0) <= agora_] or todos[-1:]
    ult_erro, erros = None, []
    for n, item in enumerate(fila):
        ultimo = n == len(fila) - 1
        for espera in ((2, 5, 12) if ultimo else ()) + (None,):
            try:
                texto = provedores.chamar(item, sistema, usuario, json_saida, temperatura, 180 if ultimo else 90,
                                          esquema=esquema, max_saida=max_saida)
                _fora.pop(item["id"], None)
                if info is not None:
                    info.setdefault("modelos", []).append(provedores.rotulo(item))
                    info["caracteres_enviados"] = info.get("caracteres_enviados", 0) + len(sistema) + len(usuario)
                    info["caracteres_recebidos"] = info.get("caracteres_recebidos", 0) + len(texto)
                return texto
            except provedores.Indisponivel as e:
                ult_erro = e
                if espera is None or e.codigo == 404:
                    break
                log.info("%s; nova tentativa em %ss", e, espera)
                time.sleep(espera)
            except provedores.ErroProvedor as e:   # chave errada, pedido recusado...: segue para o próximo da fila
                ult_erro = e
                break
        erros.append(str(ult_erro))
        cod = getattr(ult_erro, "codigo", None)
        _fora[item["id"]] = time.time() + (24 * 3600 if cod == 404 else PAUSA_LIMITE if cod == 429 else PAUSA_SOBRECARGA)
        if not ultimo:
            log.info("%s indisponível (%s); usando o seguinte da fila: %s", provedores.rotulo(item), ult_erro,
                     provedores.rotulo(fila[n + 1]))
    if len(erros) == 1:
        raise ErroAssistente(erros[0])
    raise ErroAssistente("nenhum modelo da fila respondeu: " + "; ".join(erros))


# ------------------------------------------------------------------ prompts
# O sistema (SISTEMA_ANALISE) é sempre o mesmo: o início do pedido é reaproveitado pelos provedores (cache de
# prompt) e pelo Ollama (o modelo carregado não relê o que já leu). O que muda vem depois, na mensagem do usuário:
# regras do conjunto escolhido, variáveis, data de hoje e a pergunta.

SISTEMA_ANALISE = """Você monta análises para um tabulador de dados públicos do SUS (Brasil).
Responda SOMENTE com um objeto JSON. Nunca escreva SQL. Use só os apelidos de variáveis (v12) e os ids de métricas
que aparecem no catálogo enviado.

{"explicacao": "<uma frase: como você interpretou a pergunta>",
 "fato": "<id do conjunto>",
 "linhas": [{"var": "<apelido>", "grao": "<opcional>"}], "colunas": [{"var": "<apelido>"}],
 "valores": [{"tipo": "metrica", "id": "<id da métrica pronta>"} | {"tipo": "registros"} |
             {"tipo": "soma"|"media"|"mediana"|"minimo"|"maximo"|"contagem_distinta", "var": "<apelido>"}],
 "filtros": {"op": "e"|"ou", "itens": [{"var": "<apelido>", "op": "<operação>", "valores": [...]}]},
 "recorte": {"de": <ano>, "ate": <ano>, "ufs": ["SP", ...]},
 "ordem": null | {"por": "valor", "indice": 0, "dir": "desc"|"asc"}, "limite": null | <N>,
 "visual": "tabela"|"barras"|"empilhadas"|"linhas"|"areas"|"pizza"|"piramide"|"dispersao"|"mapa"|"fluxos"|"cartoes"}
Todos os campos sempre presentes ([] ou null quando não se aplicam). Cada "por X" da pergunta é uma dimensão em
"linhas" (ou "colunas"); cada restrição (doença, procedimento, sexo) é um item em "filtros". Não acrescente dimensões
que a pergunta não pede: pergunta de total ("quantas internações...") = "linhas": [] e visual "cartoes".
UF e ano citados vão no "recorte" ("em Minas Gerais em 2025" = {"de": 2025, "ate": 2025, "ufs": ["MG"]}), nunca em
filtros de município.

""" + contexto.LEGENDA + """

Regras gerais:
- Prefira as métricas prontas (taxas, médias, valores). "recorte" é obrigatório: sem ano na pergunta, use o último
  ano completo; "ufs": [] = Brasil (UFs do estabelecimento). UF de residência: filtro na variável de residência.
- Variáveis com "códigos:" na lista: filtre com os CÓDIGOS mostrados (o número ou texto antes do "="), escolhendo
  pelo significado. "códigos como vN" = a mesma lista de vN.
- Filtros: em, nao_em (lista de códigos); igual, diferente, maior, maior_igual, menor, menor_igual, entre (números ou
  datas AAAA-MM-DD); contem, comeca, termina, texto_igual (procuram na DESCRIÇÃO: nomes de município, estabelecimento);
  nulo, nao_nulo. Sim/não: "em" com [true] ou [false].
- "Últimos N anos" = os N últimos anos completos. "Maiores", "ranking": ordem por valor desc (e "limite" se pedirem N).
- Evolução no tempo: data com grao "ano" ou "mes" nas linhas e visual "linhas". Por município ou UF: "mapa".
  Comparação entre categorias: "barras". Total simples: "cartoes" sem linhas. Sexo × faixa etária: "piramide".
  Residência × atendimento (municípios ou regiões): visual "fluxos".
- Categorias (sexo, raça/cor, faixa etária, município...) vão em "linhas" ou "colunas", nunca em "valores". Para contar,
  use a métrica pronta de quantidade (ou {"tipo": "registros"} onde for permitido); soma e média só em variáveis N.
- No máximo 3 dimensões. Tipo F só em filtros.
- Se não der para responder com estes dados, responda {"erro": "<explicação curta>"}.
"""

REGRAS = {
    "sih.rd": """- Internações (sih.rd): cada registro é uma AIH (a de continuidade conta de novo; não é número de pessoas: avise
  se perguntarem por pessoas). Métricas "item:..." contam e somam os ITENS da AIH (procedimentos e atos profissionais,
  CBO): use-as só para perguntas sobre itens, atos ou profissionais. Não misture métricas da AIH com "item:..." na
  mesma análise. Com métricas "item:...", as variáveis do item da AIH podem ir para linhas e colunas.""",
    "sia.pa": """- Produção ambulatorial (sia.pa: consultas, exames, procedimentos sem internação; BPA, APAC, RAAS): cada linha
  agrega um procedimento; a medida é a métrica "quantidade_aprovada" (ou "valor_aprovado"), NUNCA {"tipo":"registros"}.
  O ano do recorte é o de processamento; para o ano do atendimento use a variável de ano/mês do atendimento. O boletim
  consolidado (BPA-C) não identifica o paciente: sexo, idade, raça e residência ficam sem informação (avise).""",
    "aps": """- Atenção Primária (aps.*, SIAPS): tabelas JÁ AGREGADAS por município e mês, que não se cruzam entre si. Medida:
  SEMPRE a métrica "quantidade", nunca {"tipo":"registros"}; não há medida de pessoas nem raça/cor. Faixas etárias
  fixas. Diagnóstico: códigos "CID10:<código sem ponto>" ou "CIAP2:<código>" (hipertensão = ["CID10:I10","CIAP2:K86",
  "CIAP2:K87"]; diabetes = ["CIAP2:T89","CIAP2:T90"] e CID10:E10 a E14); um atendimento com vários problemas conta em
  cada código (avise ao somar).""",
    "sih.ocupacao": """- Ocupação de leitos (sih.ocupacao: estabelecimento × modalidade do leito × mês, leitos do CNES do mesmo mês):
  métricas "taxa_ocupacao_sus", "taxa_ocupacao_existentes", "leitos_sus_medio", "pacientes_dia", "media_permanencia";
  modalidade do leito na variável de modalidade. Prefira períodos anuais.""",
    "codigos": """- Doenças: filtre pelos CÓDIGOS da CID-10 sem ponto, nunca pelo texto (câncer de mama = ["C50"]; colo do útero =
  ["C53"]; infarto = ["I21","I22"]; AVC = ["I60","I61","I62","I63","I64"]; diabetes = ["E10","E11","E12","E13","E14"];
  COVID-19 = ["B342"]). 3 caracteres incluem as subcategorias.
- Temas amplos de doença = CAPÍTULO do diagnóstico principal (códigos na lista do capítulo): saúde mental, transtornos
  mentais, psiquiatria, álcool e drogas = capítulo V (F00–F99); câncer/neoplasias = II; doenças do coração e
  circulação = IX; respiratórias = X; gravidez, parto e puerpério = XV; causas externas (acidentes, violências) = XX
  (no diagnóstico principal das internações elas aparecem como lesões, capítulo XIX). "Por X" doença = diagnóstico, nunca
  a especialidade do leito: a especialidade descreve o LEITO e só entra quando a pergunta fala de leito.
- Procedimentos: códigos SIGTAP (10 dígitos, como número) ou grupo/subgrupo/forma, NÚMEROS sem zero à esquerda:
  grupo (3 = clínicos), subgrupo (301 = consultas, 304 = oncologia, 305 = nefrologia), forma (30401 = radioterapia,
  30402 a 30408 = quimioterapia, 30501 = diálise); 301010064 = consulta médica na atenção primária; parto cesariano =
  forma 41101 (411010026, 411010034, 411010042); parto normal = 310010039, 310010047, 310010055. Use "em";
  nunca "comeca" em código.""",
}


def _regras(fatos: list[str]) -> str:
    chaves = []
    for f in fatos:
        k = "aps" if f.startswith("aps.") else f
        if k in REGRAS and k not in chaves:
            chaves.append(k)
    if any(f in ("sih.rd", "sia.pa", "aps.ai_diagnostico", "aps.pr_procedimento") for f in fatos):
        chaves.append("codigos")
    return "\n".join(REGRAS[k] for k in chaves)


def _hoje(cat: Catalogo, fatos: list[str]) -> str:
    hoje = dt.date.today()
    anos = sorted({a for f in fatos for a in ((cat.fatos[f].recorte or {}).get("ano") or {}).get("valores", [])})
    completos = [a for a in anos if a < hoje.year]
    return f"Hoje é {hoje.isoformat()}; último ano completo: {completos[-1] if completos else '-'} (o ano corrente está incompleto)."


def _citado(pergunta: str) -> str:
    """O que o programa já reconheceu na pergunta (UFs e anos), para o modelo não precisar adivinhar."""
    partes = []
    ufs = contexto.ufs_citadas(pergunta)
    if ufs:
        partes.append("UF citada: " + ", ".join(f"{u} ({contexto.UF_NOMES[u].title()}, código IBGE {contexto.UF_IBGE[u]})"
                                                for u in ufs)
                      + " — recorte.ufs, ou filtro na UF de residência se a pergunta falar de residentes")
    anos = contexto.anos_citados(pergunta)
    if anos:
        partes.append(f"anos citados: de {anos[0]} até {anos[1]} (recorte.de e recorte.ate)")
    return ("\nRECONHECIDO NA PERGUNTA: " + "; ".join(partes) + ".") if partes else ""


def montar_pedido(cat: Catalogo, pergunta: str, fatos: list[str], vars_por_fato: dict[str, list[str]] | None,
                  erro: str | None = None, codigos: dict | None = None) -> tuple[str, dict]:
    """(mensagem do usuário, esquema JSON da resposta). vars_por_fato=None: conjuntos inteiros. `codigos`: códigos e
    nomes das categorias pequenas ({id: [(código, nome)]}), fornecidos pelo servidor."""
    blocos, ids = [], []
    for f in fatos:
        sel = None if vars_por_fato is None else vars_por_fato.get(f)
        blocos.append(contexto.bloco_fato(cat, f, sel, codigos))
        ids += sel if sel is not None else [v.id for v in contexto._visiveis(cat, f)]
    texto = ("REGRAS DESTES CONJUNTOS:\n" + _regras(fatos) + "\n\nCATÁLOGO:\n" + "\n\n".join(blocos)
             + "\n\n" + _hoje(cat, fatos) + _citado(pergunta) + f"\nPERGUNTA: {pergunta}")
    if erro:
        texto += f"\n\nUma resposta anterior não passou na validação: {erro}. Corrija."
    return texto, contexto.esquema(cat, fatos, ids)


SISTEMA_RESPOSTA = """Você é um analista de dados de saúde pública. Responda em português do Brasil, de forma clara e humana,
à pergunta do usuário usando SOMENTE os números do resultado fornecido (dados do SIH/SUS e do SIA/SUS, DATASUS).
- Comece pela resposta direta, com os números principais (formato brasileiro: 1.234,5).
- Depois, no máximo 3 observações relevantes (maiores, menores, proporções, tendência).
- Diga o recorte usado (anos, UFs, filtros) em uma linha.
- Cuidados de interpretação quando couberem: quantidade de AIHs ≠ pessoas (uma pessoa pode ter várias AIH, e AIH de
  continuidade conta de novo) — se a pergunta falar em pessoas, diga isso; dados por competência
  de processamento; último ano pode estar incompleto; resultado truncado se indicado.
- Não invente números nem causas. Seja breve (até ~120 palavras). Sem markdown pesado; listas curtas são ok.
"""


# ------------------------------------------------------------------ estado ↔ especificação

def estado_para_spec(e: dict, cat: Catalogo) -> dict:
    fato = e.get("fato")
    if fato not in cat.fatos:
        raise motor.ErroConsulta(f"fato desconhecido: {fato}")
    rec = e.get("recorte") or {}
    recorte = []
    anos = (cat.fatos[fato].recorte or {}).get("ano")
    if anos:
        de = rec.get("de") or anos["valores"][-2 if len(anos["valores"]) > 1 else -1]
        recorte.append({"var": f"{fato}:{anos['col']}", "op": "entre", "valores": [de, rec.get("ate") or de]})
    ufs = [str(u).upper() for u in rec.get("ufs") or []]
    uf = (cat.fatos[fato].recorte or {}).get("uf")
    if ufs and uf:
        recorte.append({"var": f"{fato}:{uf['col']}", "op": "em", "valores": ufs})
    return {"fato": fato, "linhas": e.get("linhas") or [], "colunas": e.get("colunas") or [],
            "valores": e.get("valores") or [{"tipo": "registros"}], "recorte": recorte,
            "filtros": e.get("filtros") or {"op": "e", "itens": []}, "ordem": e.get("ordem"),
            **({"limite": int(e["limite"])} if e.get("limite") else {})}


def normalizar_estado(e: dict, cat: Catalogo) -> dict:
    """Completa o estado vindo do modelo no formato da interface."""
    fato = e.get("fato")
    anos = (cat.fatos[fato].recorte or {}).get("ano", {}).get("valores", [])
    rec = dict(e.get("recorte") or {})
    if not rec.get("de") and anos:
        rec["de"] = anos[-2] if len(anos) > 1 else anos[-1]   # último ano completo
    if not rec.get("ate"):
        rec["ate"] = rec.get("de")
    rec["ufs"] = sorted({str(u).upper() for u in rec.get("ufs") or []})
    filtros = e.get("filtros") or {"op": "e", "itens": []}
    return {"fato": fato, "linhas": e.get("linhas") or [], "colunas": e.get("colunas") or [],
            "valores": e.get("valores") or [{"tipo": "registros"}], "filtros": {"op": filtros.get("op", "e"), "itens": filtros.get("itens", [])},
            "recorte": rec, "ordem": e.get("ordem"), "visual": e.get("visual") or "tabela", "grafico_metrica": 0,
            "limite": int(e["limite"]) if e.get("limite") else None,
            "fluxo_vista": "mapa", "fluxo_n": 300}


def selecionar(cat: Catalogo, pergunta: str, fato_atual: str | None, a: dict | None = None) -> tuple[list[str], None]:
    """Conjuntos da pergunta, com todas as variáveis. A lista parcial (as variáveis "mais ligadas" à pergunta) deixava
    de fora o que a pergunta pedia com outras palavras (saúde mental → capítulo da CID) e o modelo improvisava com o
    que havia; o conjunto inteiro custa cerca de 2.500 tokens."""
    return contexto.escolher_fatos(cat, pergunta, fato_atual), None


def prompt_analise(cat: Catalogo, pergunta: str, fato_atual: str | None = None, codigos: dict | None = None) -> str:
    """Pedido completo para o modo manual (qualquer chat de IA)."""
    fatos, vars_ = selecionar(cat, pergunta, fato_atual)
    return SISTEMA_ANALISE + "\n\n" + montar_pedido(cat, pergunta, fatos, vars_, codigos=codigos)[0]


# ------------------------------------------------------------------ perguntas já respondidas

_trava_cache = threading.Lock()


def _arq_cache():
    from ..config import DADOS
    return DADOS / "assistente_cache.json"


# muda quando o pedido ao modelo muda de forma: as análises guardadas com o pedido antigo deixam de valer
VERSAO_PEDIDO = 2


def _chave(cat: Catalogo, pergunta: str, fato_atual: str | None) -> str:
    return f"v{VERSAO_PEDIDO}|{cat.gerado_em}|{fato_atual or ''}|{' '.join(contexto.dobrar(pergunta).split())}"


def _cache_ler(chave: str) -> dict | None:
    try:
        return json.loads(_arq_cache().read_text(encoding="utf-8")).get(chave, {}).get("estado")
    except (OSError, ValueError, AttributeError):
        return None


def _cache_gravar(chave: str, estado: dict, maximo: int = 300) -> None:
    with _trava_cache:
        arq = _arq_cache()
        try:
            d = json.loads(arq.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
        d[chave] = {"estado": estado, "em": time.time()}
        if len(d) > maximo:
            for k in sorted(d, key=lambda k: d[k].get("em", 0))[:len(d) - maximo]:
                d.pop(k)
        tmp = arq.with_suffix(f".tmp-{os.getpid()}")
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, arq)


def _ler_json(texto: str) -> dict:
    t = texto.strip().removeprefix("```json").removeprefix("```").removesuffix("```")
    ini, fim = t.find("{"), t.rfind("}")
    return json.loads(t[ini:fim + 1] if ini >= 0 and fim > ini else t)


def interpretar(a: dict, cat: Catalogo, pergunta: str, fato_atual: str | None = None,
                reaproveitar: bool = True, resolver=None, codigos: dict | None = None) -> tuple[dict, dict, dict]:
    """Pergunta → (estado da interface, spec validada, informações de uso). Pergunta igual já respondida com o mesmo
    catálogo: reaproveita a análise, sem chamar o modelo. Uma nova tentativa se a
    primeira não passar na validação (com o motivo)."""
    info: dict = {"reaproveitada": False, "tentativas": 0}
    chave = _chave(cat, pergunta, fato_atual)
    if reaproveitar:
        salvo = _cache_ler(chave)
        if salvo:
            try:
                spec = estado_para_spec(salvo, cat)
                motor.compilar(cat, spec)
                info["reaproveitada"] = True
                return salvo, spec, info
            except (motor.ErroConsulta, KeyError, TypeError, ValueError):
                pass
    fatos, vars_ = selecionar(cat, pergunta, fato_atual, a)
    erro = None
    for tentativa in (1, 2):
        info["tentativas"] = tentativa
        usuario, esq = montar_pedido(cat, pergunta, fatos, vars_, erro, codigos)
        texto = gerar(a, SISTEMA_ANALISE, usuario, True, 0.0, esquema=esq, max_saida=900, fase=tentativa, info=info)
        try:
            e = _ler_json(texto)
        except ValueError:
            erro = "não era JSON válido"
            continue
        if e.get("erro"):
            raise ErroAssistente(e["erro"])
        try:
            e = contexto.recorte_citado(contexto.reparar(contexto.expandir(e, cat), cat), pergunta, cat)
            if resolver:   # nomes de categorias nos filtros → códigos (consulta os domínios; fornecido pelo servidor)
                e = resolver(e)
            estado = normalizar_estado(e, cat)
            spec = estado_para_spec(estado, cat)
            motor.compilar(cat, spec)   # valida ids, operações, agregações e valores
            estado["explicacao"] = e.get("explicacao", "")
            _cache_gravar(chave, estado)
            log.info("assistente: %s tentativa(s), %s caracteres enviados (%s)", tentativa,
                     info.get("caracteres_enviados"), ", ".join(info.get("modelos", [])))
            return estado, spec, info
        except (motor.ErroConsulta, KeyError, TypeError, ValueError) as ex:
            erro = str(ex)
    raise ErroAssistente(f"não consegui montar uma análise válida ({erro})")


def tabela_texto(cat: Catalogo, spec: dict, colunas: list[str], linhas: list[list], saidas: list[dict], max_linhas: int = 150) -> str:
    """Resultado como texto tabular (rótulos + valores) para a resposta humana."""
    dims = (spec.get("linhas") or []) + (spec.get("colunas") or [])
    idx = {c: i for i, c in enumerate(colunas)}
    cab = [cat.vars[d["var"]].rotulo + (f" ({d['grao']})" if d.get("grao") else "") for d in dims]
    cab += [s["rotulo"] for s in saidas if s["tipo"] == "valor"]
    out = [" | ".join(["tipo"] + cab)]
    detalhe = [ln for ln in linhas if ln[idx["tipo"]] == "d"]
    resto = [ln for ln in linhas if ln[idx["tipo"]] != "d"]
    for ln in detalhe[:max_linhas] + resto[:60]:
        cels = [{"d": "", "tl": "total da linha", "tc": "total da coluna", "tg": "TOTAL GERAL"}[ln[idx["tipo"]]]]
        for i in range(len(dims)):
            c, r = ln[idx[f"d{i}c"]], ln[idx[f"d{i}r"]] if f"d{i}r" in idx else None
            cels.append("" if c is None and ln[idx["tipo"]] != "d" else (f"{c} {r}" if r else str(c)))
        j = 0
        while f"m{j}" in idx:
            v = ln[idx[f"m{j}"]]
            cels.append("" if v is None else (f"{v:.4f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v)))
            j += 1
        out.append(" | ".join(cels))
    if len(detalhe) > max_linhas:
        out.append(f"(+{len(detalhe) - max_linhas} linhas omitidas)")
    return "\n".join(out)


def prompt_resposta(pergunta: str, estado: dict, tabela: str, notas: list[str]) -> str:
    rec = estado.get("recorte") or {}
    return (f"PERGUNTA: {pergunta}\n\nINTERPRETAÇÃO: {estado.get('explicacao', '')}\n"
            f"RECORTE: anos {rec.get('de')}–{rec.get('ate')}; UFs do estabelecimento: {', '.join(rec.get('ufs') or []) or 'Brasil'}\n"
            + ("NOTAS: " + " ".join(notas) + "\n" if notas else "") + f"\nRESULTADO:\n{tabela}")


# ------------------------------------------------------------------ resumo automático (sem modelo)

def _num(v, rotulo: str) -> str:
    if v is None:
        return "-"
    if "(%)" in rotulo:
        return f"{v:,.1f}%".replace(",", "X").replace(".", ",").replace("X", ".")
    if isinstance(v, float) and (abs(v) < 1000 or "R$" in rotulo or "média" in rotulo.lower()):
        t = f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    else:
        t = f"{round(v):,}".replace(",", ".")
    return ("R$ " + t) if "R$" in rotulo else t


def resumo(cat: Catalogo, estado: dict, res: dict, notas: list[str] | None = None) -> str:
    """Resposta em texto montada pelo programa: total, maiores grupos (ou começo e fim da série) e o recorte."""
    colunas, linhas = res.get("colunas") or [], res.get("linhas") or []
    idx = {c: i for i, c in enumerate(colunas)}
    metricas = [s["rotulo"] for s in res.get("saidas") or [] if s["tipo"] == "valor"]
    if not metricas or "tipo" not in idx or "m0" not in idx:
        return "Análise montada: veja a tabela."
    m0 = metricas[0]
    dims = (estado.get("linhas") or []) + (estado.get("colunas") or [])
    tipo = lambda ln: ln[idx["tipo"]]
    total = next((ln for ln in linhas if tipo(ln) == "tg"), None) or (linhas[0] if linhas and not dims else None)
    partes = []
    if total is not None:
        vals = [f"{r}: {_num(total[idx[f'm{j}']], r)}" for j, r in enumerate(metricas) if f"m{j}" in idx]
        partes.append(("Total — " if dims else "") + "; ".join(vals) + ".")
    so_linhas = estado.get("linhas") and not estado.get("colunas")
    detalhe = [ln for ln in linhas if tipo(ln) == "d"] if so_linhas else [ln for ln in linhas if tipo(ln) == "tl"]
    rot = lambda ln: " ".join(str(x) for x in (ln[idx["d0c"]], ln[idx["d0r"]] if "d0r" in idx else None) if x not in (None, ""))
    if detalhe and len(estado.get("linhas") or []) == 1:
        d0 = estado["linhas"][0]
        temporal = d0.get("grao") in ("ano", "mes", "trimestre") or contexto.tipo_curto(cat.vars[d0["var"]]) == "T"
        if temporal and len(detalhe) > 1:
            a, b = detalhe[0], detalhe[-1]
            va, vb = a[idx["m0"]], b[idx["m0"]]
            var = f" ({(vb / va - 1) * 100:+.1f}%)".replace(".", ",") if va and vb is not None else ""
            partes.append(f"{m0}: {_num(va, m0)} em {rot(a)} e {_num(vb, m0)} em {rot(b)}{var}.")
        else:
            ordem = sorted((ln for ln in detalhe if ln[idx["m0"]] is not None), key=lambda ln: -ln[idx["m0"]])
            tot = total[idx["m0"]] if total is not None else None
            soma = "(%)" not in m0 and "média" not in m0.lower() and "taxa" not in m0.lower()
            itens = []
            for ln in ordem[:5]:
                pct = f" ({ln[idx['m0']] / tot * 100:.1f}%)".replace(".", ",") if soma and tot else ""
                itens.append(f"{rot(ln)}: {_num(ln[idx['m0']], m0)}{pct}")
            if itens:
                partes.append(f"Maiores ({len(detalhe)} grupos): " + "; ".join(itens) + ".")
    rec = estado.get("recorte") or {}
    anos = f"{rec.get('de')}" + (f" a {rec.get('ate')}" if rec.get("ate") and rec.get("ate") != rec.get("de") else "")
    nf = len((estado.get("filtros") or {}).get("itens") or [])
    partes.append(f"Recorte: {anos}; {', '.join(rec.get('ufs') or []) or 'Brasil'}"
                  + (f"; {nf} filtro(s)" if nf else "") + ".")
    partes += notas or []
    return "\n".join(partes)
