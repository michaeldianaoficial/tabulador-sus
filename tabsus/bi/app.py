# SPDX-License-Identifier: AGPL-3.0-or-later
"""API HTTP (FastAPI) e interface web do Tabulador SUS."""
from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import json
import re
import logging
import secrets
import socket
import threading
import time
from collections import OrderedDict
from decimal import Decimal
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.background import BackgroundTask
from fastapi.staticfiles import StaticFiles

from . import assistente, contexto, exportacao, metadados, motor, provedores, sql
from .armazenamento import Armazenamento
from .conexao import (ARQ_CATALOGO, ArmazemIndisponivel, Erro, Execucoes, Interrompida, banco, carregar_config,
                      carregar_modelo)
from .exportacao import FORMATOS_XLSX
from ..config import DADOS, RAIZ
from .. import __version__

log = logging.getLogger("tabsus.bi")
ESTATICO = Path(__file__).with_name("static")
ARQ_GEO = DADOS / "geo"
DIR_EXPORTACAO = DADOS / "tmp" / "exportacao"   # arquivos à espera do download


def _json(o):
    if isinstance(o, Decimal):
        return float(o)
    if isinstance(o, (dt.date, dt.datetime)):
        return o.isoformat()
    raise TypeError(type(o))


def resposta(dados, status: int = 200) -> Response:
    return Response(json.dumps(dados, default=_json, ensure_ascii=False), status_code=status, media_type="application/json")


class Estado:
    def __init__(self):
        self.cfg = carregar_config()
        self.modelo = carregar_modelo()
        self.arm = Armazenamento()
        self.execucoes = Execucoes()
        self.cat: metadados.Catalogo | None = None
        self._mtime_cat = 0.0
        self._cache: OrderedDict[str, dict] = OrderedDict()
        self._lock = threading.Lock()
        self._versao = (0.0, None)
        self._atualizacoes = (0.0, {})
        self._valores: dict[str, list] = {}
        self._codigos: tuple = (None, {})
        self.construindo = False
        self._recarregar_se_mudou()

    @property
    def bd(self):
        try:
            return banco(self.cfg)
        except ArmazemIndisponivel as e:
            raise HTTPException(503, f"armazém de dados indisponível: {e}")

    def disponivel(self) -> bool:
        try:
            return banco(self.cfg).disponivel()
        except ArmazemIndisponivel:
            return False

    @property
    def geral(self) -> dict:
        return self.modelo.get("geral", {})

    def _recarregar_se_mudou(self) -> None:
        """O catálogo é regerado pela sincronização diária (outro processo): relê o arquivo se mudou."""
        try:
            m = ARQ_CATALOGO.stat().st_mtime
        except OSError:
            return
        if m != self._mtime_cat and not self.construindo:
            cat = metadados.Catalogo.carregar()
            if cat:
                cat.aplicar_classes(self.arm.classes())
                self.cat, self._mtime_cat = cat, m
                self.modelo = carregar_modelo()
                self._cache.clear()
                self._valores.clear()
                try:
                    banco(self.cfg).atualizar_se_mudou()   # auxiliares novas (reexportadas)
                except ArmazemIndisponivel:
                    pass

    def catalogo(self) -> metadados.Catalogo:
        self._recarregar_se_mudou()
        if self.cat is None:
            if not self.disponivel():
                raise HTTPException(503, "armazém de dados indisponível: não foi possível descobrir as variáveis")
            self.atualizar_catalogo()
        return self.cat

    def atualizar_catalogo(self) -> metadados.Catalogo:
        with self._lock:
            self.construindo = True
            try:
                self.modelo = carregar_modelo()
                self.cat = metadados.construir(self.cfg, self.arm.classes())
                self._mtime_cat = ARQ_CATALOGO.stat().st_mtime
                self._cache.clear()
                self._valores.clear()
            finally:
                self.construindo = False
        return self.cat

    def versao_dados(self) -> str:
        """Muda a cada sincronização concluída, a cada competência da APS carregada e a cada nova cópia das
        auxiliares (invalida o cache)."""
        t, v = self._versao
        if time.time() - t > 60:
            bd = self.bd
            aps = max((em for em, _ in self.atualizacoes().values() if em), default="")
            v = f"{bd.arm.ultima_sincronizacao() or ''}|{aps}|{bd.versao_auxiliares()}"
            self._versao = (time.time(), v)
        return v or ""

    def atualizacoes(self) -> dict[str, dict]:
        """Por fato: {"em": data/hora da última carga de dados, "ate": última competência carregada}."""
        t, v = self._atualizacoes
        if time.time() - t <= 60:
            return v
        bd = self.bd
        out = {}
        with bd.arm.conectar() as c:
            for tab, (em, ate) in bd.arm.atualizacoes(c).items():
                out[f"{bd.esquema(tab)}.{tab}"] = {"em": em, "ate": ate}
        from .. import aps
        for q, (em, ate) in aps.atualizacoes(bd.arm).items():
            out[q] = {"em": em, "ate": ate}
        from .. import ocupacao
        if (oc := ocupacao.atualizacao(bd.arm)):
            out[f"{ocupacao.ESQUEMA}.{ocupacao.NOME}"] = {"em": oc[0], "ate": oc[1]}
        self._atualizacoes = (time.time(), out)
        return out

    def valores_frequentes(self, cat, v) -> list:
        """Valores mais comuns de uma coluna sem domínio, no último ano carregado do fato (cache por variável)."""
        if v.id in self._valores:
            return self._valores[v.id]
        esq, tab, col = v.origem.split(".")
        fato = f"{esq}.{tab}"
        if fato in cat.fatos:
            anos = cat.fatos[fato].recorte.get("ano", {}).get("valores", [])
            w = sql.SQL("WHERE ano_arquivo = {a} AND").format(a=sql.Literal(max(anos))) if anos else sql.SQL("WHERE")
            q = sql.SQL("SELECT {c} FROM {t} {w} {c} IS NOT NULL GROUP BY 1 ORDER BY count(*) DESC LIMIT 100")
        else:
            w = sql.SQL("WHERE")
            q = sql.SQL("SELECT DISTINCT {c} FROM {t} {w} {c} IS NOT NULL LIMIT 100")
        _, linhas = self.bd.consultar(q.format(c=sql.Identifier(col), t=sql.Identifier(esq, tab), w=w))
        self._valores[v.id] = [str(r[0]) for r in linhas]
        return self._valores[v.id]

    def codigos(self, cat, fatos: list[str], maximo: int = 50) -> dict:
        """Códigos e nomes das categorias pequenas (até `maximo` códigos) dos conjuntos, para o assistente escolher o
        código pelo significado (especialidade do leito, capítulo da CID, caráter...). Cache por catálogo e versão
        das auxiliares."""
        versao = (cat.gerado_em, self.bd.versao_auxiliares())
        if self._codigos[0] != versao:
            self._codigos = (versao, {})
        guardado = self._codigos[1]
        out = {}
        for f in fatos:
            if f not in guardado:
                guardado[f] = self._codigos_fato(cat, f, maximo)
            out.update(guardado[f])
        return out

    def _codigos_fato(self, cat, fato: str, maximo: int) -> dict:
        out, por_tabela = {}, {}
        for v in cat.vars.values():
            if v.fato != fato or v.oculta or v.tipo == "boolean" or (v.derivada or {}).get("grao"):
                continue
            if v.faixa:
                linhas = [(ln[0], ln[1]) for ln in v.faixa["linhas"]]
            elif v.dominio and v.dominio.get("rotulo"):
                d = v.dominio
                chave = (d["tabela"], d["codigo"], d["rotulo"], d.get("validos"))
                if chave not in por_tabela:
                    cond = (sql.SQL(" WHERE {c} IS NOT NULL").format(c=sql.Identifier(d["validos"]))
                            if d.get("validos") else sql.SQL(""))
                    try:
                        _, por_tabela[chave] = self.bd.consultar(sql.SQL(
                            "SELECT DISTINCT {c}, {r} FROM {t}{w} ORDER BY 1 LIMIT {n}").format(
                            c=sql.Identifier(d["codigo"]), r=sql.Identifier(d["rotulo"]),
                            t=sql.Identifier(*d["tabela"].split(".")), w=cond, n=sql.Literal(maximo + 1)))
                    except Exception:   # domínio indisponível: a variável vai sem a lista
                        por_tabela[chave] = []
                linhas = por_tabela[chave]
            else:
                continue
            if len(linhas) > maximo:   # lista cortada no limite: não vai (o modelo acharia que está completa)
                continue
            # códigos como aparecem na tela (capítulo da CID em romanos); o resolver converte de volta
            linhas = [(metadados.codigo_exibido(v, c), r) for c, r in linhas if c is not None and r]
            if linhas:
                out[v.id] = linhas
        return out

    def resolver_rotulos(self, cat, e: dict) -> dict:
        """Filtros do assistente com o NOME da categoria no lugar do código ("Feminino", "Hospital universitário"):
        troca pelo código cuja descrição é igual (sem acento e sem maiúsculas) ou, se só houver poucas, que contém o
        texto. Valores que já são códigos válidos ficam como estão."""
        from .contexto import dobrar
        for it in (e.get("filtros") or {}).get("itens") or []:
            v = cat.vars.get(it.get("var") or "") if isinstance(it, dict) else None
            if v is None or it.get("op") not in ("em", "nao_em", "igual", "diferente"):
                continue
            novos = []
            for x in it.get("valores") or []:
                if not isinstance(x, str) or not x.strip():
                    novos.append(x)
                    continue
                if v.tipo == "boolean":
                    novos.append(True if dobrar(x) in (dobrar(v.rotulo), "sim", "true") else False if dobrar(x) in ("nao", "false") else x)
                    continue
                pares = []
                if v.faixa:
                    pares = [(ln[0], ln[1]) for ln in v.faixa["linhas"]]
                elif v.dominio and v.dominio.get("rotulo"):
                    d = v.dominio
                    try:
                        _, pares = self.bd.consultar(sql.SQL(
                            "SELECT DISTINCT {c}, {r} FROM {t} WHERE {c}::VARCHAR = $x OR {r} ILIKE $b ESCAPE '\\' LIMIT 50").format(
                            c=sql.Identifier(d["codigo"]), r=sql.Identifier(d["rotulo"]), t=sql.Identifier(*d["tabela"].split("."))),
                            {"x": x.strip(), "b": f"%{motor._escape_like(x.strip())}%"})
                    except Exception:   # domínio indisponível: deixa a validação acusar
                        pares = []
                if any(str(c) == x.strip() for c, _ in pares):
                    novos.append(x)
                    continue
                if v.formato_codigo == "romano" and v.dominio:   # capítulo escrito como na tela ("V" = 5)
                    d = v.dominio
                    try:
                        _, todos = self.bd.consultar(sql.SQL("SELECT DISTINCT {c} FROM {t} LIMIT 200").format(
                            c=sql.Identifier(d["codigo"]), t=sql.Identifier(*d["tabela"].split("."))))
                    except Exception:   # domínio indisponível: deixa a validação acusar
                        todos = []
                    c = metadados.codigo_digitado(v, x, [t[0] for t in todos if t[0] is not None])
                    if c is not None:
                        novos.append(c)
                        continue
                q = dobrar(x.strip())
                if q == dobrar(v.rotulo) and v.dominio and v.dominio.get("rotulo"):
                    # o nome da própria variável como valor ("Hospital universitário ou federal" = sim): todas as
                    # categorias, menos as de "demais", "não" e "ignorado" (só em domínios pequenos)
                    d = v.dominio
                    try:
                        _, todos = self.bd.consultar(sql.SQL("SELECT DISTINCT {c}, {r} FROM {t} LIMIT 51").format(
                            c=sql.Identifier(d["codigo"]), r=sql.Identifier(d["rotulo"]), t=sql.Identifier(*d["tabela"].split("."))))
                    except Exception:
                        todos = []
                    sim = [c for c, r in todos if r and not re.match(r"(demais|nao|ignorad|sem |-)", dobrar(str(r)))]
                    if 0 < len(sim) < len(todos) <= 50:
                        novos += sim
                        continue
                iguais = [c for c, r in pares if r and dobrar(str(r)) == q]
                contem = [c for c, r in pares if r and q in dobrar(str(r))]
                novos += iguais or (contem if 0 < len(contem) <= 20 else [x])
            it["valores"] = novos
            if it["op"] in ("igual", "diferente") and len(novos) > 1:
                it["op"] = "em" if it["op"] == "igual" else "nao_em"
        return e

    def cache_get(self, chave: str):
        with self._lock:
            r = self._cache.get(chave)
            if r is not None:
                self._cache.move_to_end(chave)
            return r

    def cache_put(self, chave: str, valor: dict) -> None:
        with self._lock:
            self._cache[chave] = valor
            while len(self._cache) > 64:
                self._cache.popitem(last=False)


_versao_cache: dict = {}


def versao_codigo(servidor: bool = False) -> dict:
    """Impressão digital do código (.py, painel e modelo): igual nas duas máquinas quando o código é o mesmo,
    qualquer que seja a pasta. {"numero": versão publicada, "codigo": 7 caracteres, "data": última alteração (ISO)
    ou None, quando o instalador não guarda a data dos arquivos (o Flatpak grava todos em 1970)}.
    servidor=True: só o que o processo carrega ao iniciar (.py e modelo), para saber se falta reiniciar."""
    base = RAIZ / "tabsus"
    estaticos = [] if servidor else [*(base / "bi" / "static").glob("*.[jch]*")]
    arqs = sorted([*base.rglob("*.py"), *estaticos, base / "bi" / "modelo.toml"])
    arqs = [a for a in arqs if a.is_file() and "__pycache__" not in a.parts]
    chave = (servidor, *((str(a), a.stat().st_mtime_ns, a.stat().st_size) for a in arqs))
    if _versao_cache.get(servidor, {}).get("chave") != chave:
        h = hashlib.sha256()
        for a in arqs:
            h.update(a.relative_to(RAIZ).as_posix().encode() + b"\0" + a.read_bytes() + b"\0")
        alterado = max(a.stat().st_mtime for a in arqs)
        data = dt.datetime.fromtimestamp(alterado).isoformat(timespec="minutes") if alterado > 86400 else None
        _versao_cache[servidor] = {"chave": chave, "valor": {"numero": __version__, "codigo": h.hexdigest()[:7], "data": data}}
    return _versao_cache[servidor]["valor"]


def criar_app() -> FastAPI:
    est = Estado()
    app = FastAPI(title="Tabulador SUS", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.est = est

    @app.middleware("http")
    async def cabecalhos(request: Request, chamar):
        r = await chamar(request)
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "no-referrer"
        r.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/static/") and "/vendor/" not in request.url.path:
            r.headers["Cache-Control"] = "no-cache"   # revalida (ETag) a cada carga: atualizações aparecem sem Ctrl+F5
        return r

    # -------------------------------------------------- páginas
    @app.get("/")
    def inicio():
        # impressão digital do código no endereço do JS/CSS: o navegador nunca usa um módulo desatualizado (a data
        # do arquivo não serve: no Flatpak é sempre a mesma)
        html = (ESTATICO / "index.html").read_text(encoding="utf-8")
        for arq in ("app.js", "app.css"):
            html = html.replace(f"/static/{arq}", f"/static/{arq}?v={versao_codigo()['codigo']}")
        return Response(html, media_type="text/html", headers={"Cache-Control": "no-cache"})

    app.mount("/static", StaticFiles(directory=ESTATICO), name="static")

    # -------------------------------------------------- sistema
    servidor_inicio = versao_codigo(servidor=True)   # .py e modelo carregados por este processo (mudam só ao reiniciar)

    @app.get("/api/sistema")
    def sistema():
        reiniciar = versao_codigo(servidor=True)["codigo"] != servidor_inicio["codigo"]
        return resposta({"dados": est.disponivel(), "catalogo": est.cat.gerado_em if est.cat else None,
                         "construindo": est.construindo, "auto_ate_s": est.geral.get("execucao_automatica_ate_s", 8),
                         "atualizacoes": _seguro(est.atualizacoes, {}),
                         "versao": {**versao_codigo(), "reiniciar": reiniciar},
                         "maquina": {"nome": socket.gethostname()}})

    # -------------------------------------------------- dados (conjuntos, períodos, carga) e máquina
    from .. import recursos, selecao, tarefas
    from ..config import carregar as carregar_cfg, preferencias, salvar_preferencias
    selecao.garantir()

    @app.get("/api/dados")
    def dados():
        cfg = carregar_cfg()
        return resposta({"conjuntos": selecao.CONJUNTOS, "ufs": selecao.UFS, "ano_atual": dt.date.today().year,
                         "selecao": selecao.normalizar(selecao.selecao_atual()), "situacao": selecao.situacao(cfg),
                         "tarefa": tarefas.estado()})

    @app.post("/api/dados/estimar")
    def dados_estimar(corpo: dict):
        return resposta(selecao.estimar(carregar_cfg(), corpo.get("selecao") or {}))

    @app.post("/api/dados/aplicar")
    def dados_aplicar(corpo: dict):
        """Grava a escolha e, com executar=true, começa a carga (baixa o que falta e remove o que saiu)."""
        sel = selecao.gravar(corpo.get("selecao") or {})
        tarefa = tarefas.estado()
        if corpo.get("executar"):
            try:
                tarefa = tarefas.iniciar()
            except RuntimeError as e:
                raise HTTPException(409, str(e)) from None
        return resposta({"selecao": sel, "tarefa": tarefa})

    @app.get("/api/dados/tarefa")
    def dados_tarefa():
        return resposta(tarefas.estado())

    @app.post("/api/dados/cancelar")
    def dados_cancelar():
        return resposta(tarefas.cancelar())

    @app.get("/api/recursos")
    def recursos_get():
        m = recursos.maquina()
        return resposta({"maquina": m, "perfis": recursos.PERFIS, "sugerido": recursos.sugerido(m),
                         "escolha": preferencias().get("recursos") or {}, "efetivo": recursos.efetivo()})

    @app.post("/api/recursos")
    def recursos_post(corpo: dict):
        perfil = corpo.get("perfil")
        if perfil not in recursos.POR_ID and perfil != "personalizado":
            raise HTTPException(400, "perfil desconhecido")
        r = {"perfil": perfil}
        if perfil == "personalizado":
            for k, lim in (("threads", 256), ("memoria_gb", 1024), ("workers", 32)):
                try:
                    r[k] = max(1, min(lim, int(corpo.get(k) or 0)))
                except (TypeError, ValueError):
                    raise HTTPException(400, f"valor inválido para {k}") from None
        prefs = preferencias()
        prefs["recursos"] = r
        salvar_preferencias(prefs)
        # consultas: a conexão do painel usa os novos limites ao ser reaberta (reinício do painel)
        return resposta({"escolha": r, "efetivo": recursos.efetivo(prefs), "reiniciar": True})

    def _seguro(f, padrao):
        try:
            return f()
        except Exception:  # noqa: BLE001 - armazém indisponível: o status já informa
            return padrao

    # -------------------------------------------------- catálogo
    @app.get("/api/catalogo")
    def catalogo():
        return resposta(est.catalogo().para_interface())

    @app.get("/api/avisos")
    def avisos_lista():
        from .. import avisos
        return resposta(avisos.listar())

    @app.post("/api/avisos/lidos")
    def avisos_lidos():
        from .. import avisos
        avisos.marcar_lidos()
        return resposta(avisos.listar())

    @app.get("/api/ficha/{fid}")
    def ficha(fid: str):
        from . import fichas
        from ..config import carregar as carregar_cfg
        cat = est.catalogo()
        if fid not in cat.fatos:
            raise HTTPException(404, "conjunto desconhecido")
        fi = fichas.montar(cat, fid, est.bd.dicionario, _seguro(est.atualizacoes, {}).get(fid), carregar_cfg(),
                           carregar_modelo())
        return resposta({"titulo": f"Ficha técnica — {fi['curto']}", "html": fichas.html_ficha(fi),
                         "markdown": fichas.markdown(fi)})

    @app.post("/api/metadados/atualizar")
    def atualizar_metadados():
        if not est.disponivel():
            raise HTTPException(503, "armazém de dados indisponível")
        cat = est.atualizar_catalogo()
        return resposta({"gerado_em": cat.gerado_em, "duracao_s": cat.duracao_s, "variaveis": len(cat.vars),
                         "diagnostico": cat.diagnostico})

    @app.post("/api/classificacao")
    async def classificar(request: Request):
        corpo = await request.json()
        vid, classe = corpo.get("var"), corpo.get("classe") or None
        cat = est.catalogo()
        if vid not in cat.vars or (classe and classe not in metadados.CLASSES):
            raise HTTPException(400, "variável ou classe inválida")
        if classe == cat.vars[vid].classe_auto:
            classe = None
        est.arm.classificar(vid, classe)
        cat.aplicar_classes(est.arm.classes())
        return resposta(cat.para_interface())

    @app.get("/api/valores")
    def valores(var: str, busca: str = "", limite: int = 300):
        cat = est.catalogo()
        v = cat.vars.get(var)
        if v is None:
            raise HTTPException(404, "variável desconhecida")
        limite = max(1, min(limite, 1000))
        if v.faixa:
            return resposta({"valores": [{"c": ln[0], "r": ln[1]} for ln in v.faixa["linhas"]], "completo": True})
        if v.tipo == "boolean":
            return resposta({"valores": [{"c": True, "r": "Sim"}, {"c": False, "r": "Não"}], "completo": True})
        dv = v.derivada or {}
        if dv.get("grao"):
            anos = cat.fatos[v.fato].recorte.get("ano", {}).get("valores", [])
            if dv["grao"] == "ano":
                anos = list(range(min(anos) - 1, max(anos) + 1)) if anos else []   # internação pode ser do ano anterior
                return resposta({"valores": [{"c": a, "r": None} for a in reversed(anos)], "completo": True})
            hoje = dt.date.today()
            meses = [f"{a}-{m:02d}-01" for a in reversed(anos) for m in range(12, 0, -1) if (a, m) <= (hoje.year, hoje.month)]
            return resposta({"valores": [{"c": x, "r": None} for x in meses], "completo": True})
        if dv.get("tipo") == "idade_unidade":
            un = {1: ("hora", "horas", range(0, 24)), 2: ("dia", "dias", range(0, 31)), 3: ("mês", "meses", range(1, 12)),
                  4: ("ano", "anos", range(1, 131))}
            if not dv.get("unidade"):
                un = {4: ("ano", "anos", range(0, 131))}
            vals = [{"c": u * 100000 + i, "r": f"{i} {s1 if i == 1 else sn}"} for u, (s1, sn, r) in un.items() for i in r]
            if busca.strip():
                vals = [x for x in vals if x["r"].startswith(busca.strip())]
            return resposta({"valores": vals, "completo": True})
        bd = est.bd
        try:
            if v.dominio:
                d = v.dominio
                cod = sql.Identifier(d["codigo"])
                rot = sql.Identifier(d["rotulo"]) if d.get("rotulo") else sql.SQL("NULL::VARCHAR")
                conds, params = [], {}
                if d.get("validos"):   # só códigos válidos (ex.: CID-10 com capítulo)
                    conds.append(sql.SQL("{c} IS NOT NULL").format(c=sql.Identifier(d["validos"])))
                if busca.strip():
                    conds.append(sql.SQL("({r} ILIKE $b ESCAPE '\\' OR {c}::VARCHAR ILIKE $p ESCAPE '\\')").format(r=rot, c=cod))
                    params = {"b": f"%{motor._escape_like(busca.strip())}%", "p": f"{motor._escape_like(busca.strip())}%"}
                _, linhas = bd.consultar(sql.SQL("SELECT DISTINCT {c}, {r} FROM {t} {w} ORDER BY 1 LIMIT {n}").format(
                    c=cod, r=rot, t=sql.Identifier(*d["tabela"].split(".")),
                    w=sql.SQL("WHERE ") + sql.SQL(" AND ").join(conds) if conds else sql.SQL(""),
                    n=sql.Literal(limite + 1)), params)
                vals = [{"c": c, "r": r} for c, r in linhas[:limite]]
                if dv.get("tipo") == "condicional" and (not busca.strip() or busca.strip().lower() in dv["senao_rotulo"].lower()):
                    vals.insert(0, {"c": dv["senao_codigo"], "r": dv["senao_rotulo"]})
                return resposta({"valores": vals, "completo": len(linhas) <= limite})
            brutos = est.valores_frequentes(cat, v)
        except Erro as e:
            raise HTTPException(500, f"erro ao listar valores: {e}")
        vals = []
        for b in brutos:
            try:
                vals.append(motor.converter(v, b, escalar=False))
            except motor.ErroConsulta:
                continue
        if busca.strip():
            vals = [x for x in vals if str(x).lower().startswith(busca.strip().lower())]
        vals.sort(key=lambda x: (x is None, x))
        if v.escala:
            vals = [x * Decimal(str(v.escala)) for x in vals]
        return resposta({"valores": [{"c": x, "r": None} for x in vals[:limite]], "completo": False,
                         "nota": "valores mais frequentes no último ano carregado; digite outros se precisar"})

    # -------------------------------------------------- consultas
    def _resumo(cat, spec) -> str:
        f = cat.fatos.get(spec.get("fato"))
        nomes = [cat.vars[d["var"]].rotulo for d in (spec.get("linhas") or []) + (spec.get("colunas") or []) if d.get("var") in cat.vars]
        return f"{f.rotulo if f else '?'}: " + (" × ".join(nomes) or "total")

    @app.post("/api/consulta")
    async def consulta(request: Request):
        corpo = await request.json()
        spec, vaga = corpo.get("spec") or {}, str(corpo.get("vaga") or "padrao")[:64]
        executar = bool(corpo.get("executar"))
        cat = est.catalogo()
        try:
            comp = motor.compilar(cat, spec, est.geral.get("limite_grupos", 20000))
        except motor.ErroConsulta as e:
            raise HTTPException(400, str(e))
        return await asyncio.to_thread(_executar, cat, spec, comp, vaga, executar)

    def _executar(cat, spec, comp, vaga, executar):
        texto = comp.consulta.as_string()
        chave = hashlib.sha256(json.dumps([texto, comp.params, est.versao_dados()], default=_json).encode()).hexdigest()
        guardado = est.cache_get(chave)
        if guardado:
            est.arm.registrar(spec, _resumo(cat, spec), texto, len(guardado["linhas"]), 0, cache=True)
            return resposta({**guardado, "cache": True})
        estimativa = motor.estimar(comp, cat, est.geral.get("fator_ligacao", 8.0))
        if not executar and estimativa["segundos"] > est.geral.get("execucao_automatica_ate_s", 8):
            return resposta({"pendente": True, "estimativa": estimativa})
        cur = est.bd.cursor()
        est.execucoes.registrar(vaga, cur)
        try:
            t0 = time.time()
            cur.execute(texto, comp.params or None)
            cols = [d[0] for d in cur.description]
            linhas = cur.fetchall()
            ms = int((time.time() - t0) * 1000)
            idx = {c: i for i, c in enumerate(cols)}
            truncado = {}
            for ln in linhas:
                t = ln[idx["tipo"]]
                if ln[idx["_n"]] > comp.limite:
                    truncado[t] = ln[idx["_n"]]
            usar = [c for c in cols if c not in ("_rn", "_n")]
            res = {
                "colunas": usar,
                "saidas": [s.__dict__ for s in comp.saidas],
                "linhas": [[ln[idx[c]] for c in usar] for ln in linhas],
                "dims_linhas": comp.dims_linhas, "dims_colunas": comp.dims_colunas,
                "truncado": truncado, "ms": ms, "estimativa": estimativa,
                "sql": texto, "params": comp.params, "avisos": comp.avisos,
                "executado_em": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            }
            res = json.loads(json.dumps(res, default=_json))
            est.cache_put(chave, res)
            est.arm.registrar(spec, _resumo(cat, spec), texto, len(linhas), ms)
            return resposta(res)
        except Interrompida:
            return resposta({"cancelada": True, "erro": "consulta cancelada"}, 409)
        except Erro as e:
            log.exception("erro na consulta")
            est.arm.registrar(spec, _resumo(cat, spec), None, None, None, erro=str(e))
            return resposta({"erro": f"erro no DuckDB: {e}"}, 500)
        finally:
            est.execucoes.liberar(vaga, cur)
            cur.close()

    @app.post("/api/cancelar")
    async def cancelar(request: Request):
        corpo = await request.json()
        return resposta({"canceladas": est.execucoes.cancelar(str(corpo.get("vaga") or "padrao"))})

    # -------------------------------------------------- registros, mapas e exportação
    @app.post("/api/registros")
    async def registros(request: Request):
        corpo = await request.json()
        cat = est.catalogo()
        try:
            q, params, cols = motor.Compilador(cat, corpo.get("spec") or {}).registros(corpo.get("celula") or [],
                                                                                    int(corpo.get("limite") or 500))
        except (motor.ErroConsulta, ValueError) as e:
            raise HTTPException(400, str(e))

        def rodar():
            t0 = time.time()
            _, linhas = est.bd.consultar(q, params)
            return {"colunas": cols, "linhas": linhas, "ms": int((time.time() - t0) * 1000)}
        return resposta(await asyncio.to_thread(rodar))

    grupos_cache: dict[str, list] = {}

    @app.get("/api/geo/grupos")
    def geo_grupos(var: str):
        """Município → grupo (ex.: região de saúde) para variáveis geo = grupo_municipio."""
        cat = est.catalogo()
        v = cat.vars.get(var)
        if v is None or v.geo != "grupo_municipio" or not v.dominio:
            raise HTTPException(400, "variável não é um agrupamento de municípios")
        d = v.dominio
        chave_cache = f"{d['tabela']}.{d['codigo']}"
        if chave_cache not in grupos_cache:
            _, grupos_cache[chave_cache] = est.bd.consultar(sql.SQL("SELECT codigo, {c} FROM {t} WHERE {c} IS NOT NULL").format(
                c=sql.Identifier(d["codigo"]), t=sql.Identifier(*d["tabela"].split("."))))
        return resposta({"pares": grupos_cache[chave_cache]})

    @app.get("/api/geo/{nivel}")
    def geo(nivel: str):
        """Malhas do IBGE (qualidade mínima), baixadas uma vez para dados/geo."""
        if nivel not in ("municipio", "UF"):
            raise HTTPException(404, "nível desconhecido")
        arq = ARQ_GEO / f"br_{nivel}.json"
        if not arq.exists():
            import urllib.request
            url = ("https://servicodados.ibge.gov.br/api/v3/malhas/paises/BR?formato=application/vnd.geo%2Bjson"
                   f"&qualidade=minima&intrarregiao={nivel}")
            try:
                ARQ_GEO.mkdir(parents=True, exist_ok=True)
                with urllib.request.urlopen(url, timeout=120) as r:
                    dados = r.read()
                json.loads(dados)
                arq.write_bytes(dados)
            except Exception as e:  # noqa: BLE001
                raise HTTPException(502, f"não foi possível obter a malha do IBGE: {e}")
        return Response(arq.read_bytes(), media_type="application/geo+json",
                        headers={"Cache-Control": "max-age=604800"})

    @app.post("/api/exportar/xlsx")
    async def exportar_xlsx(request: Request):
        """Recebe a tabela já montada pela interface (cabeçalhos, linhas tipadas) e devolve um .xlsx."""
        c = await request.json()
        return Response(await asyncio.to_thread(_xlsx, c),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": 'attachment; filename="analise.xlsx"'})

    @app.post("/api/exportar/completo")
    async def exportar_completo(request: Request):
        """Refaz a consulta sem o limite da tela e grava o CSV ou o Excel; devolve o endereço para baixar."""
        c = await request.json()
        cat = est.catalogo()
        formato = c.get("formato")
        if formato not in ("csv", "xlsx"):
            raise HTTPException(400, "formato desconhecido")
        return await asyncio.to_thread(_exportar_completo, cat, c, formato, str(c.get("vaga") or "exportacao")[:64])

    def _exportar_completo(cat, c: dict, formato: str, vaga: str) -> Response:
        _limpar_exportacoes()
        DIR_EXPORTACAO.mkdir(parents=True, exist_ok=True)
        nome = re.sub(r"[^\w.-]+", "_", str(c.get("nome") or "analise"))[:60]
        arq = DIR_EXPORTACAO / f"{secrets.token_hex(16)}.{formato}"
        titulo, notas = str(c.get("titulo") or "Análise"), [str(n) for n in c.get("notas") or []]
        cur = est.bd.cursor()
        est.execucoes.registrar(vaga, cur)
        pronto = False
        try:
            t0 = time.time()
            tab = exportacao.Tabela(cat, c.get("spec") or {}, c.get("rotulos_dims") or [], c.get("rotulos_valores") or [],
                                    cur, lambda: est.execucoes.cancelada(cur))
            gravar = exportacao.gravar_csv if formato == "csv" else exportacao.gravar_xlsx
            n = gravar(tab, arq, titulo, notas)
            pronto = True
            log.info("exportação %s: %d linhas, %.1f MB em %.1fs", formato, n, arq.stat().st_size / 1e6, time.time() - t0)
            return resposta({"url": f"/api/exportar/arquivo/{arq.name}?nome={nome}", "linhas": n, "bytes": arq.stat().st_size})
        except (exportacao.GrandeDemais, motor.ErroConsulta) as e:
            return resposta({"erro": str(e), "grande_demais": isinstance(e, exportacao.GrandeDemais)},
                            413 if isinstance(e, exportacao.GrandeDemais) else 400)
        except Interrompida:
            return resposta({"cancelada": True, "erro": "exportação cancelada"}, 409)
        except (Erro, OSError) as e:
            log.exception("erro na exportação")
            return resposta({"erro": f"não foi possível exportar: {e}"}, 500)
        finally:
            est.execucoes.liberar(vaga, cur)
            cur.close()   # leva junto a tabela temporária
            if not pronto:
                arq.unlink(missing_ok=True)

    @app.get("/api/exportar/arquivo/{arquivo}")
    def baixar_exportacao(arquivo: str, nome: str = "analise"):
        arq = DIR_EXPORTACAO / arquivo
        if not re.fullmatch(r"[0-9a-f]{32}\.(csv|xlsx)", arquivo) or not arq.is_file():
            raise HTTPException(404, "arquivo não encontrado: exporte de novo")
        tipo = "text/csv; charset=utf-8" if arq.suffix == ".csv" else \
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        return FileResponse(arq, media_type=tipo, filename=re.sub(r"[^\w.-]+", "_", nome)[:60] + arq.suffix,
                            background=BackgroundTask(arq.unlink, missing_ok=True))

    # -------------------------------------------------- análises e histórico
    @app.get("/api/analises")
    def analises():
        return resposta(est.arm.listar())

    @app.get("/api/analises/{aid}")
    def analise(aid: int):
        a = est.arm.abrir(aid)
        if not a:
            raise HTTPException(404, "análise não encontrada")
        return resposta(a)

    @app.post("/api/analises")
    async def salvar_analise(request: Request):
        c = await request.json()
        try:
            aid = est.arm.salvar(str(c.get("nome", "")), str(c.get("pasta", "")), c.get("spec") or {}, c.get("id"))
        except ValueError as e:
            raise HTTPException(400, str(e))
        return resposta({"id": aid})

    @app.delete("/api/analises/{aid}")
    def excluir_analise(aid: int):
        est.arm.excluir(aid)
        return resposta({"ok": True})

    @app.get("/api/historico")
    def historico(n: int = 100):
        return resposta(est.arm.historico(max(1, min(n, 500))))

    # -------------------------------------------------- assistente (qualquer modelo de linguagem)
    def _rodar_para_resposta(cat, estado: dict, vaga: str, limite_s: float) -> tuple[dict | None, dict | None]:
        """Executa a análise do assistente (mesmo caminho e cache da interface). (resultado, estimativa se grande)."""
        spec = assistente.estado_para_spec(estado, cat)
        comp = motor.compilar(cat, spec, est.geral.get("limite_grupos", 20000))
        estimativa = motor.estimar(comp, cat, est.geral.get("fator_ligacao", 8.0))
        if estimativa["segundos"] > limite_s:
            return None, estimativa
        r = _executar(cat, spec, comp, vaga, True)
        dados = json.loads(r.body)
        if r.status_code != 200:
            raise assistente.ErroAssistente(dados.get("erro", "falha ao executar"))
        return dados, None

    def _notas(res: dict) -> list[str]:
        notas = []
        for t, n in (res.get("truncado") or {}).items():
            notas.append(f"Resultado truncado: {n} grupos, mostrados os primeiros.")
        return notas

    @app.get("/api/assistente")
    def assistente_status():
        a = assistente.configuracao(est.cfg)
        return resposta({"configurado": a["configurado"], "modelo": a.get("modelo"), "quantos": len(a["fila"])})

    # configuração da fila de modelos: lida por qualquer um (sem chaves), alterada só neste computador
    def _so_local(request: Request):
        if not request.client or request.client.host not in ("127.0.0.1", "::1", "localhost"):
            raise HTTPException(403, "por segurança, os modelos de IA só podem ser configurados no próprio computador "
                                     "onde o Tabulador SUS está instalado")

    def _item_com_chave(c: dict) -> dict:
        item = dict(c.get("item") or {})
        if item.get("provedor") not in provedores.PROVEDORES:
            raise HTTPException(400, "provedor desconhecido")
        return (provedores.mesclar([{**item, "modelo": item.get("modelo") or "-"}], provedores.ler_fila()) or [item])[0]

    @app.get("/api/assistente/fila")
    def assistente_fila(request: Request):
        fila = provedores.ler_fila()
        antiga = fila is None and bool(provedores.da_configuracao_antiga(dict(est.cfg.get("assistente") or {})))
        prov = {k: {kk: vv for kk, vv in v.items()} | {"endereco": provedores.COMPATIVEIS.get(k, {}).get("endereco", "")}
                for k, v in provedores.PROVEDORES.items()}
        local = bool(request.client and request.client.host in ("127.0.0.1", "::1"))
        return resposta({"fila": provedores.para_interface(fila or []), "configuracao_antiga": antiga, "provedores": prov,
                         "pode_editar": local})

    @app.post("/api/assistente/fila")
    async def assistente_fila_gravar(request: Request):
        _so_local(request)
        c = await request.json()
        atual = provedores.ler_fila()
        if atual is None and c.get("importar_antiga"):
            atual = provedores.da_configuracao_antiga(dict(est.cfg.get("assistente") or {}))
            provedores.gravar_fila(atual)
            return resposta({"fila": provedores.para_interface(atual)})
        fila = provedores.mesclar(list(c.get("fila") or []), atual)
        provedores.gravar_fila(fila)
        assistente._fora.clear()   # chave ou modelo corrigidos valem na próxima pergunta
        return resposta({"fila": provedores.para_interface(fila)})

    @app.post("/api/assistente/modelos")
    async def assistente_modelos(request: Request):
        _so_local(request)
        item = _item_com_chave(await request.json())
        try:
            return resposta({"modelos": await asyncio.to_thread(provedores.listar_modelos, item)})
        except provedores.ErroProvedor as e:
            raise HTTPException(422, str(e))

    @app.post("/api/assistente/testar")
    async def assistente_testar(request: Request):
        _so_local(request)
        item = _item_com_chave(await request.json())
        t0 = time.time()
        try:
            r = await asyncio.to_thread(provedores.chamar, item, "Responda só com a palavra OK.", "Teste de conexão.",
                                        False, 0.0, 60)
            return resposta({"ok": True, "resposta": r.strip()[:80], "segundos": round(time.time() - t0, 1)})
        except provedores.ErroProvedor as e:
            return resposta({"ok": False, "erro": str(e)})

    @app.get("/api/assistente/locais")
    async def assistente_locais():
        return resposta({"locais": await asyncio.to_thread(provedores.locais)})

    @app.post("/api/assistente/perguntar")
    async def assistente_perguntar(request: Request):
        c = await request.json()
        pergunta = str(c.get("pergunta") or "").strip()[:2000]
        if not pergunta:
            raise HTTPException(400, "escreva uma pergunta")
        a = assistente.configuracao(est.cfg)
        if not a["configurado"]:
            raise HTTPException(400, "assistente sem modelos: use o modo manual ou configure em ⋯ → Assistente de IA")
        cat = est.catalogo()
        vaga = str(c.get("vaga") or "assistente")[:64]
        fato_atual = str(c.get("fato") or "") or None

        def fluxo():
            estado, _spec, info = assistente.interpretar(a, cat, pergunta, fato_atual, reaproveitar=not c.get("sem_reaproveitar"),
                                                         resolver=lambda e: est.resolver_rotulos(cat, e),
                                                         codigos=est.codigos(cat, list(cat.fatos)))
            res, grande = _rodar_para_resposta(cat, estado, vaga, float(a.get("executar_ate_s", 120)))
            if grande:
                return {"estado": estado, "pendente": True, "uso": info,
                        "resposta": f"Montei a análise ({estado.get('explicacao', '')}), mas ela vai ler cerca de "
                                    f"{grande['linhas_lidas']:,} linhas (≈ {grande['segundos']:.0f} s). Clique em Executar para rodar, "
                                    "ou restrinja anos/UFs.".replace(",", ".")}
            # resposta montada pelo programa (sem nova chamada ao modelo); o comentário da IA é opcional
            return {"estado": estado, "resposta": assistente.resumo(cat, estado, res, _notas(res)), "uso": info}
        try:
            return resposta(await asyncio.to_thread(fluxo))
        except assistente.ErroAssistente as e:
            raise HTTPException(422, str(e))
        except ArmazemIndisponivel:
            raise HTTPException(503, "armazém de dados indisponível")

    @app.post("/api/assistente/comentar")
    async def assistente_comentar(request: Request):
        """Comentário do modelo sobre o resultado já calculado (opcional): só as primeiras linhas e os totais."""
        c = await request.json()
        a = assistente.configuracao(est.cfg)
        if not a["configurado"]:
            raise HTTPException(400, "assistente sem modelos")
        cat = est.catalogo()
        estado, pergunta = c.get("estado") or {}, str(c.get("pergunta") or "").strip()[:2000]

        def comentar():
            res, _ = _rodar_para_resposta(cat, estado, str(c.get("vaga") or "assistente")[:64], 1e9)
            tabela = assistente.tabela_texto(cat, assistente.estado_para_spec(estado, cat), res["colunas"], res["linhas"],
                                             res["saidas"], max_linhas=20)
            return assistente.gerar(a, assistente.SISTEMA_RESPOSTA, assistente.prompt_resposta(pergunta, estado, tabela, _notas(res)),
                                    False, 0.3, max_saida=700).strip()
        try:
            return resposta({"resposta": await asyncio.to_thread(comentar)})
        except (motor.ErroConsulta, assistente.ErroAssistente) as e:
            raise HTTPException(422, str(e))

    # modo manual: a interface copia o pedido para qualquer chat de IA e o usuário cola a resposta de volta
    @app.post("/api/assistente/prompt")
    async def assistente_prompt(request: Request):
        c = await request.json()
        pergunta = str(c.get("pergunta") or "").strip()[:2000]
        if not pergunta:
            raise HTTPException(400, "escreva uma pergunta")
        cat = est.catalogo()
        return resposta({"prompt": await asyncio.to_thread(
            lambda: assistente.prompt_analise(cat, pergunta, str(c.get("fato") or "") or None,
                                              codigos=est.codigos(cat, list(cat.fatos))))})

    @app.post("/api/assistente/aplicar")
    async def assistente_aplicar(request: Request):
        c = await request.json()
        texto = str(c.get("texto") or "")
        ini, fim = texto.find("{"), texto.rfind("}")
        if ini < 0 or fim <= ini:
            raise HTTPException(400, "não encontrei o JSON na resposta colada")
        try:
            e = json.loads(texto[ini:fim + 1])
        except ValueError as ex:
            raise HTTPException(400, f"JSON inválido: {ex}")
        if e.get("erro"):
            raise HTTPException(422, f"a IA respondeu que não é possível: {e['erro']}")
        cat = est.catalogo()
        try:
            e = contexto.reparar(contexto.expandir(e, cat), cat)
            if c.get("pergunta"):
                e = contexto.recorte_citado(e, str(c["pergunta"])[:2000], cat)
            estado = assistente.normalizar_estado(est.resolver_rotulos(cat, e), cat)
            motor.compilar(cat, assistente.estado_para_spec(estado, cat))
        except (motor.ErroConsulta, KeyError, TypeError, ValueError) as ex:
            raise HTTPException(422, f"a análise sugerida não é válida: {ex}")
        estado["explicacao"] = e.get("explicacao", "")
        return resposta({"estado": estado})

    @app.post("/api/assistente/prompt_resposta")
    async def assistente_prompt_resposta(request: Request):
        c = await request.json()
        cat = est.catalogo()
        estado, pergunta = c.get("estado") or {}, str(c.get("pergunta") or "").strip()[:2000]

        def montar():
            res, grande = _rodar_para_resposta(cat, estado, str(c.get("vaga") or "assistente"), 1e9)
            tabela = assistente.tabela_texto(cat, assistente.estado_para_spec(estado, cat), res["colunas"], res["linhas"],
                                             res["saidas"], max_linhas=20)
            return assistente.SISTEMA_RESPOSTA + "\n\n" + assistente.prompt_resposta(pergunta, estado, tabela, _notas(res))
        try:
            return resposta({"prompt": await asyncio.to_thread(montar)})
        except (motor.ErroConsulta, assistente.ErroAssistente) as e:
            raise HTTPException(422, str(e))

    @app.exception_handler(HTTPException)
    async def erro_http(_request, exc: HTTPException):
        return JSONResponse({"erro": exc.detail}, exc.status_code)

    return app


def _limpar_exportacoes(horas: float = 1) -> None:
    """Apaga as exportações que ninguém baixou (o arquivo baixado sai logo depois do download)."""
    for a in DIR_EXPORTACAO.glob("*.*"):
        try:
            if time.time() - a.stat().st_mtime > horas * 3600:
                a.unlink()
        except OSError:   # já apagado ou em uso (Windows)
            pass


def _xlsx(c: dict) -> bytes:
    import io

    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "Análise"
    linha = 1
    # padrão neutro (cinzas do Carbon): título em negrito, cabeçalho e totais em cinza
    negrito = Font(bold=True)
    for t in [c.get("titulo") or "Análise"] + list(c.get("notas") or []):
        ws.cell(linha, 1, str(t)).font = Font(bold=(linha == 1), size=13 if linha == 1 else 9, color="161616")
        linha += 1
    linha += 1
    fundo = PatternFill("solid", fgColor="F4F4F4")
    fundo_cab, fonte_cab = PatternFill("solid", fgColor="E0E0E0"), Font(bold=True, color="161616")
    inicio_tab = linha
    for cab in c.get("cabecalho") or []:
        col = 1
        for cel in cab:
            span = int(cel.get("span") or 1)
            x = ws.cell(linha, col, cel.get("t"))
            x.font, x.fill = fonte_cab, fundo_cab
            x.alignment = Alignment(horizontal="right" if cel.get("num") else "left")
            if span > 1:
                ws.merge_cells(start_row=linha, start_column=col, end_row=linha, end_column=col + span - 1)
            col += span
        linha += 1
    ws.freeze_panes = ws.cell(linha, int(c.get("fixas") or 1) + 1)
    for grupo, rows in (("corpo", c.get("linhas") or []), ("rodape", c.get("rodape") or [])):
        for row in rows:
            col = 1
            for cel in row:
                if "v" in cel:
                    x = ws.cell(linha, col, cel["v"])
                    fmt = cel.get("f")
                    if fmt == "data" and isinstance(cel["v"], str):
                        x.value = dt.date.fromisoformat(cel["v"][:10])
                    x.number_format = FORMATOS_XLSX.get(fmt, "General")
                else:
                    x = ws.cell(linha, col, cel.get("t"))
                for k in range(int(cel.get("span") or 1)):   # "Total" ocupa todas as colunas de dimensão
                    if grupo == "rodape" or cel.get("total"):
                        x = ws.cell(linha, col)
                        x.font, x.fill = negrito, fundo
                    col += 1
            linha += 1
    for i in range(1, ws.max_column + 1):
        larg = max((len(str(ws.cell(r, i).value or "")) for r in range(inicio_tab, min(linha, inicio_tab + 500))), default=8)
        ws.column_dimensions[get_column_letter(i)].width = max(8, min(60, larg + 2))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def servir(host: str = "0.0.0.0", porta: int = 8050) -> None:
    import uvicorn
    uvicorn.run(criar_app(), host=host, port=porta, log_level="info", access_log=False, proxy_headers=False)
