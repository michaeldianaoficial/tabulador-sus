# SPDX-License-Identifier: AGPL-3.0-or-later
"""Conjuntos de dados que a pessoa escolhe baixar: catálogo, situação no armazém e estimativas.

A escolha (ativo, período e UFs de cada conjunto) fica em preferencias.json, seção "selecao", gravada pelo painel
("Gerenciar dados"). A sincronização (`tabsus sync` e o timer diário) segue essa escolha: baixa o que falta e
remove o que ficou fora do período ou das UFs.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import shutil
import time
from pathlib import Path

from .config import DADOS, Config, preferencias, salvar_preferencias

log = logging.getLogger("tabsus")

INICIO = 2008   # layout atual do SIH e do SIA no FTP do DATASUS (pastas 200801_)
UFS = ["AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS", "MT", "PA", "PB", "PE", "PI", "PR",
       "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO"]

CONJUNTOS = [
    {"id": "rd", "rotulo": "Internações: AIH reduzida (RD)", "sistema": "SIH/SUS", "tipo": "ftp", "inicio": INICIO,
     "fonte": "DATASUS, FTP público do SIH/SUS (arquivos RDUFAAMM)", "fato": "sih.rd", "proporcao": 0.28,
     "descricao": "Uma linha por AIH aprovada: paciente, diagnóstico, procedimento, estabelecimento, valores e "
                  "permanência."},
    {"id": "sp", "rotulo": "Internações: itens da AIH (SP)", "sistema": "SIH/SUS", "tipo": "ftp", "inicio": INICIO,
     "fonte": "DATASUS, FTP público do SIH/SUS (arquivos SPUFAAMM)", "fato": "sih.sp", "proporcao": 0.21,
     "acompanha": "rd", "depende": ["rd"],
     "descricao": "Uma linha por ato profissional da AIH (procedimento, profissional, valor). Segue o período e as "
                  "UFs das internações (RD), às quais se liga."},
    {"id": "pa", "rotulo": "Produção ambulatorial (PA)", "sistema": "SIA/SUS", "tipo": "ftp", "inicio": INICIO,
     "fonte": "DATASUS, FTP público do SIA/SUS (arquivos PAUFAAMM)", "fato": "sia.pa", "proporcao": 0.24,
     "descricao": "Produção ambulatorial aprovada (BPA, APAC, RAAS). É o maior conjunto: cerca de 4 GB por ano em "
                  "todo o Brasil."},
    {"id": "ocupacao", "rotulo": "Ocupação de leitos SUS (SIH × CNES)", "sistema": "SIH/SUS e CNES", "tipo": "derivado",
     "inicio": INICIO, "fonte": "Calculada a partir do RD, do SP e dos leitos mensais do CNES (arquivos LTUFAAMM)",
     "fato": "sih.ocupacao", "acompanha": "rd", "depende": ["rd", "sp"],
     "descricao": "Pacientes-dia × leitos-dia por estabelecimento, mês e modalidade de leito. Segue o período e as "
                  "UFs das internações."},
    {"id": "aps", "rotulo": "Atenção Primária (SIAPS)", "sistema": "SIAPS", "tipo": "pacote", "inicio": 2013,
     "sem_ufs": True,
     "fonte": "Ministério da Saúde, SIAPS: baixados do acesso público (painel público Práticas assistenciais), sem "
              "login, e publicados prontos no repositório de dados do Tabulador SUS no GitHub "
              "(github.com/michaeldianaoficial/tabulador-sus-dados)", "fato": "aps",
     "descricao": "Atendimentos individuais (diagnóstico), atendimentos odontológicos, procedimentos, visitas "
                  "domiciliares e atividades coletivas, agregados por município e competência, com faixa etária e "
                  "sexo. Todo o Brasil, desde abril de 2013; competências fechadas (6 meses depois do mês)."},
]
POR_ID = {c["id"]: c for c in CONJUNTOS}
PREFIXO = {"rd": "RD", "sp": "SP", "pa": "PA"}
VALIDADE_LISTAGEM_H = 12


# ------------------------------------------------------------------ escolha

def selecao_atual() -> dict:
    return preferencias().get("selecao") or {}


def normalizar(sel: dict) -> dict:
    """Escolha válida: anos dentro do disponível, UFs conhecidas, dependências e conjuntos que acompanham o RD."""
    ano_atual = dt.date.today().year
    out = {}
    for c in CONJUNTOS:
        s = dict(sel.get(c["id"]) or {})
        ini = int(s.get("ano_inicial") or max(c["inicio"], ano_atual - 1))
        fim = s.get("ano_final")
        fim = int(fim) if fim else None
        ini = min(max(ini, c["inicio"]), ano_atual)
        if fim is not None:
            fim = min(max(fim, ini), ano_atual)
        ufs = sorted({u.upper() for u in s.get("ufs") or [] if u.upper() in UFS})
        out[c["id"]] = {"ativo": bool(s.get("ativo")) and c.get("disponivel", True), "ano_inicial": ini,
                        "ano_final": fim, "ufs": [] if c.get("sem_ufs") or len(ufs) == len(UFS) else ufs}
    for c in CONJUNTOS:
        s = out[c["id"]]
        if c.get("acompanha") and s["ativo"]:
            mae = out[c["acompanha"]]
            s.update(ano_inicial=mae["ano_inicial"], ano_final=mae["ano_final"], ufs=list(mae["ufs"]))
        for d in c.get("depende", []):
            if s["ativo"] and not out[d]["ativo"]:
                out[d]["ativo"] = True   # quem depende puxa a dependência
    return out


def garantir() -> dict:
    """Primeira execução: grava uma escolha. Se já há dados no armazém (instalação anterior), a escolha reflete o
    que está carregado; senão, nada marcado (a pessoa escolhe no painel)."""
    prefs = preferencias()
    if "selecao" in prefs:
        return prefs["selecao"]
    sel = {}
    try:
        import sqlite3
        from .armazem import Armazem
        from .config import carregar
        arm = Armazem(carregar())
        if arm.arquivo_controle.exists():
            con = sqlite3.connect(f"file:{arm.arquivo_controle}?mode=ro", uri=True)
            for pre, ini in con.execute("""SELECT prefixo, min(substr(competencia, 1, 4)) FROM arquivo
                                           WHERE situacao = 'carregado' GROUP BY 1"""):
                cid = {v: k for k, v in PREFIXO.items()}.get(pre)
                if cid:
                    sel[cid] = {"ativo": True, "ano_inicial": int(ini), "ano_final": None, "ufs": []}
            con.close()
            if (arm.dir_fato("ocupacao")).is_dir():
                sel["ocupacao"] = {"ativo": True}
    except Exception as e:  # noqa: BLE001 - sem controle legível: começa sem escolha
        log.warning("seleção inicial: %s", e)
    prefs["selecao"] = normalizar(sel)
    salvar_preferencias(prefs)
    return prefs["selecao"]


def gravar(sel: dict) -> dict:
    prefs = preferencias()
    prefs["selecao"] = normalizar(sel)
    salvar_preferencias(prefs)
    return prefs["selecao"]


# ------------------------------------------------------------------ situação e estimativas

def _tamanho_pasta(p: Path) -> int:
    return sum(f.stat().st_size for f in p.rglob("*.parquet")) if p.is_dir() else 0


def situacao(cfg: Config) -> dict:
    """O que está no armazém, por conjunto: arquivos, período, UFs, linhas e espaço em disco."""
    import sqlite3
    from .armazem import Armazem
    arm = Armazem(cfg)
    out = {c["id"]: {"arquivos": 0, "linhas": 0, "bytes": 0, "de": None, "ate": None, "ufs": 0} for c in CONJUNTOS}
    if arm.arquivo_controle.exists():
        con = sqlite3.connect(f"file:{arm.arquivo_controle}?mode=ro", uri=True)
        for pre, n, linhas, de, ate, ufs in con.execute(
                """SELECT prefixo, count(*), sum(linhas), min(competencia), max(competencia), count(DISTINCT uf)
                   FROM arquivo WHERE situacao = 'carregado' GROUP BY 1"""):
            cid = {v: k for k, v in PREFIXO.items()}.get(pre)
            if cid:
                out[cid].update(arquivos=n, linhas=int(linhas or 0), de=de[:7], ate=ate[:7], ufs=ufs)
        con.close()
    for cid, pasta in (("rd", "rd"), ("sp", "sp"), ("pa", "pa"), ("ocupacao", "ocupacao")):
        out[cid]["bytes"] = _tamanho_pasta(arm.dir_fato(pasta))
    aps = [p for p in arm.dir_fato("rd").parent.glob("aps_*") if p.is_dir()]
    out["aps"]["bytes"] = sum(_tamanho_pasta(p) for p in aps)
    out["aps"]["tabelas"] = len(aps)
    for cid in ("ocupacao", "aps"):
        anos = sorted({q.name.split("=", 1)[1] for p in ([arm.dir_fato("ocupacao")] if cid == "ocupacao" else aps)
                       for q in p.glob("ano_arquivo=*")}) if out[cid]["bytes"] else []
        if anos:
            out[cid].update(de=anos[0], ate=anos[-1])
    return out


def _listagem(cfg: Config, cid: str) -> list[dict]:
    """Arquivos do conjunto na origem (FTP), guardados por algumas horas em dados/cache."""
    arq = DADOS / "cache" / f"listagem_{cid}.json"
    try:
        d = json.loads(arq.read_text(encoding="utf-8"))
        if time.time() - d["em"] < VALIDADE_LISTAGEM_H * 3600:
            return d["arquivos"]
    except (OSError, ValueError, KeyError):
        pass
    from .fonte import criar_origem
    lista = [{"nome": a.nome, "uf": a.uf, "ano": a.ano, "tamanho": a.tamanho}
             for a in criar_origem(cfg.conjunto(cid)).listar()]
    arq.parent.mkdir(parents=True, exist_ok=True)
    arq.write_text(json.dumps({"em": time.time(), "arquivos": lista}), encoding="utf-8")
    return lista


def estimar(cfg: Config, sel: dict) -> dict:
    """Para cada conjunto marcado: quanto falta baixar, o espaço final estimado e o que seria removido."""
    import sqlite3
    from . import aps_pacote
    from .armazem import Armazem
    sel = normalizar(sel)
    arm = Armazem(cfg)
    carregados: dict[str, dict] = {}
    if arm.arquivo_controle.exists():
        con = sqlite3.connect(f"file:{arm.arquivo_controle}?mode=ro", uri=True)
        for nome, pre, uf, comp, tam in con.execute(
                "SELECT nome, prefixo, uf, competencia, origem_tamanho FROM arquivo WHERE situacao = 'carregado'"):
            carregados.setdefault(pre, {})[nome.upper()] = (uf, int(comp[:4]), int(tam or 0))
        con.close()
    ano_atual = dt.date.today().year
    out, total_novo, total_remover = {}, 0, 0
    for cid, pre in PREFIXO.items():
        s, c = sel[cid], POR_ID[cid]
        ja = carregados.get(pre, {})

        def dentro(uf, ano):
            return s["ativo"] and s["ano_inicial"] <= ano <= (s["ano_final"] or ano_atual) and \
                (not s["ufs"] or uf in s["ufs"])
        # proporção Parquet/DBC medida nesta máquina (senão, a de referência)
        tam_dbc = sum(t for _, _, t in ja.values())
        disco = _tamanho_pasta(arm.dir_fato(cid))
        prop = disco / tam_dbc if tam_dbc > 10**8 and disco else c["proporcao"]
        r = {"arquivos_novos": 0, "baixar_bytes": 0, "novo_bytes": 0, "remover_arquivos": 0, "remover_bytes": 0,
             "proporcao": round(prop, 3)}
        if s["ativo"]:
            try:
                lista = _listagem(cfg, cid)
            except Exception as e:  # noqa: BLE001 - FTP fora do ar: estimativa indisponível
                r["erro"] = f"listagem do FTP indisponível: {e}"
                lista = []
            for a in lista:
                if dentro(a["uf"], a["ano"]) and a["nome"].upper() not in ja:
                    r["arquivos_novos"] += 1
                    r["baixar_bytes"] += a["tamanho"]
            r["novo_bytes"] = int(r["baixar_bytes"] * prop)
        for (uf, ano, tam) in ja.values():
            if not dentro(uf, ano):
                r["remover_arquivos"] += 1
                r["remover_bytes"] += int(tam * prop)
        out[cid] = r
        total_novo += r["novo_bytes"]
        total_remover += r["remover_bytes"]
    # Atenção Primária: pelo índice do repositório de dados (GitHub)
    if sel["aps"]["ativo"] or aps_pacote.registro(arm)["arquivos"]:
        r = aps_pacote.estimar(arm, cfg, sel["aps"])
        out["aps"] = r
        total_novo += r["novo_bytes"]
        total_remover += r["remover_bytes"]
    livre = shutil.disk_usage(DADOS if DADOS.exists() else DADOS.parent).free
    return {"conjuntos": out, "novo_bytes": total_novo, "remover_bytes": total_remover, "livre_bytes": livre,
            "cabe": total_novo - total_remover < livre * 0.9}
