# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fichas técnicas dos conjuntos de dados: origem, cobertura, unidade de registro, métricas, variáveis,
tabelas auxiliares e cruzamentos. Montadas a partir do catálogo do painel, do dicionário das auxiliares e do
texto curado em modelo.toml ([fichas."<id>"]). Saem em HTML (janela do painel) e Markdown (docs/fichas)."""
from __future__ import annotations

import html
import re
from pathlib import Path

from .metadados import Catalogo

CONJUNTO = {"sih.rd": "rd", "sih.sp": "sp", "sia.pa": "pa"}
NOMES_AGREG = {"soma": "soma", "media": "média", "registros": "contagem de registros", "contagem": "contagem",
               "distintos": "contagem de valores distintos", "razao": "razão"}


def _origem_ftp(fid: str, cfg) -> str | None:
    if fid not in CONJUNTO or cfg is None:
        return None
    c = cfg.conjunto(CONJUNTO[fid])
    ftp, prefixo, defi = c.get("ftp", {}), c["carga"]["prefixo"], c["carga"]["arquivo_def"]
    return (f"FTP do DATASUS, ftp://{ftp.get('host', 'ftp.datasus.gov.br')}{ftp.get('dados', '')}, arquivos "
            f"{prefixo}UFAAMM.dbc (um por UF e mês de processamento; layout {defi}).")


def _formula(m: dict, cat: Catalogo, fato) -> str:
    t = m["tipo"]
    rot = lambda vid: (cat.vars[vid].rotulo + f" ({cat.vars[vid].origem})") if vid in cat.vars else vid   # noqa: E731
    if t == "registros":
        return "contagem de registros"
    if t == "distintos":
        return "contagem de combinações distintas de " + ", ".join(m["colunas"])
    if t in ("soma", "media"):
        s = f"{NOMES_AGREG[t]} de {rot(m['var'])}"
    elif t == "razao":
        ms = {x["id"]: x["rotulo"] for x in fato.metricas}
        s = f"{ms.get(m['numerador'], m['numerador'])} ÷ {ms.get(m['denominador'], m['denominador'])}"
        if m.get("fator", 1) != 1:
            s += f" × {m['fator']}"
    else:
        s = NOMES_AGREG.get(t, t)
    if m.get("condicao"):
        cd = m["condicao"]
        vals = cd.get("valores", [cd.get("valor")])
        s += f", só onde {rot(cd['var'])} {cd.get('op', 'igual')} {', '.join(map(str, vals))}"
    if m.get("grao"):
        s += " — calculada nos itens da AIH (SP)"
    return s


def montar(cat: Catalogo, fid: str, dicionario: dict | None = None, atualizacao: dict | None = None,
           cfg=None, modelo: dict | None = None) -> dict:
    """Estrutura da ficha (independente do formato)."""
    f = cat.fatos[fid]
    extra = (modelo or {}).get("fichas", {}).get(fid, {})
    rels = (dicionario or {}).get("relacoes", {})
    vs = sorted([v for v in cat.vars.values() if v.fato == fid and not v.oculta], key=lambda v: v.ordem)
    filhos: dict[str | None, list] = {}
    for v in vs:
        filhos.setdefault(v.pai, []).append(v)

    pastas: dict[str, list] = {}
    for v in filhos.get(None, []):
        sub = [(c.rotulo, c.origem) for c in filhos.get(v.id, [])]
        pastas.setdefault(" › ".join(v.pasta), []).append({
            "rotulo": v.rotulo, "origem": v.origem, "descricao": v.descricao, "somente_filtro": v.somente_filtro,
            "auxiliar": (v.dominio or {}).get("tabela"), "subitens": sub})

    usadas = sorted({v.dominio["tabela"] for v in vs if v.dominio and v.dominio.get("tabela")})
    auxiliares = []
    for t in usadas:
        r = rels.get(t, {})
        auxiliares.append({"tabela": t, "descricao": r.get("comentario") or "", "linhas": int(r.get("linhas") or 0),
                           "colunas": [(c, (i or {}).get("comentario") or "") for c, i in (r.get("colunas") or {}).items()]})

    cruzamentos = []
    for lg in cat.ligacoes.values():
        chave = ", ".join(lg["colunas"])
        if lg["de"] == fid and lg["para"] in cat.fatos:
            cruzamentos.append(f"Cada registro pertence a um registro de {cat.fatos[lg['para']].rotulo} (chave: {chave}); "
                               f"as variáveis de lá podem ser usadas como dimensões e filtros.")
        if lg["para"] == fid and lg["de"] in cat.fatos:
            txt = (f"{cat.fatos[lg['de']].rotulo}: com métricas deste conjunto, as variáveis dos itens são só filtros "
                   f"(registros com algum item que atenda, sem multiplicar a contagem; chave: {chave}).")
            if lg.get("unificar"):
                txt += (" As métricas dos itens também aparecem aqui; com elas, a consulta é feita item a item e as "
                        "variáveis dos itens podem ser linhas ou colunas. Métricas dos dois grupos não se combinam "
                        "na mesma tabela.")
            cruzamentos.append(txt)
    juncoes = sorted({(v.passos[0]["col"], v.passos[0]["tabela"]) for v in cat.vars.values()
                      if v.fato == fid and v.passos and v.passos[0].get("t") == "rel"})
    if juncoes:
        cruzamentos.append("Junções com tabelas auxiliares (código do registro = chave da auxiliar): "
                           + "; ".join(f"{c} → {t}" for c, t in juncoes) + ".")

    anos = [int(a) for a in ((f.recorte or {}).get("ano") or {}).get("valores", []) if str(a).isdigit()]
    ufs = ((f.recorte or {}).get("uf") or {}).get("valores", [])
    return {
        "id": fid, "titulo": f.rotulo, "curto": f.rotulo_curto or f.rotulo, "sistema": f.sistema,
        "fonte": f.fonte or f"DATASUS — {f.sistema}/SUS",
        "origem": extra.get("origem") or _origem_ftp(fid, cfg) or "",
        "registro": f.descricao_registro or f.registro,
        "cobertura": {"anos": (min(anos), max(anos)) if anos else None, "ufs": len(ufs), "linhas": f.linhas,
                      "atualizado_em": (atualizacao or {}).get("em"), "dados_ate": (atualizacao or {}).get("ate")},
        "notas": list(extra.get("notas", [])),
        "metricas": [{"rotulo": m["rotulo"], "formula": _formula(m, cat, f), "descricao": m.get("descricao") or ""}
                     for m in f.metricas if not (f.ocultar_registros and m["id"] == "registros")],
        "pastas": pastas, "auxiliares": auxiliares, "cruzamentos": cruzamentos,
    }


def _n(x) -> str:
    return f"{x:,}".replace(",", ".")


def markdown(fi: dict) -> str:
    c = fi["cobertura"]
    out = [f"# Ficha técnica — {fi['curto']}", "", f"**Conjunto:** {fi['titulo']}  ", f"**Fonte:** {fi['fonte']}  "]
    if fi["origem"]:
        out.append(f"**Origem dos arquivos:** {fi['origem']}  ")
    out.append(f"**Unidade de registro:** {fi['registro']}  ")
    cob = []
    if c["anos"]:
        cob.append(f"anos {c['anos'][0]} a {c['anos'][1]}")
    if c["ufs"]:
        cob.append(f"{c['ufs']} UFs")
    if c["linhas"]:
        cob.append(f"{_n(c['linhas'])} registros neste computador")
    if cob:
        out.append(f"**Cobertura:** {', '.join(cob)}  ")
    if c["dados_ate"]:
        out.append(f"**Dados até:** {c['dados_ate'][5:7]}/{c['dados_ate'][:4]}  ")
    if fi["notas"]:
        out += ["", "## Observações", ""] + [f"- {n}" for n in fi["notas"]]
    out += ["", "## Métricas prontas", "", "| Métrica | Cálculo | Descrição |", "|---|---|---|"]
    out += [f"| {m['rotulo']} | {m['formula']} | {m['descricao']} |" for m in fi["metricas"]]
    out += ["", "## Variáveis", ""]
    for p, vs in fi["pastas"].items():
        out += [f"### {p}", "", "| Variável | Origem | Descrição | Subitens |", "|---|---|---|---|"]
        for v in vs:
            nome = v["rotulo"] + (" (só filtro)" if v["somente_filtro"] else "")
            sub = "; ".join(s for s, _ in v["subitens"])
            out.append(f"| {nome} | `{v['origem']}` | {v['descricao'] or ''} | {sub} |")
        out.append("")
    if fi["cruzamentos"]:
        out += ["## Cruzamentos", ""] + [f"- {x}" for x in fi["cruzamentos"]] + [""]
    if fi["auxiliares"]:
        out += ["## Tabelas auxiliares", ""]
        for a in fi["auxiliares"]:
            out += [f"### `{a['tabela']}`", "", (a["descricao"] or "") + (f" ({_n(a['linhas'])} linhas)" if a["linhas"] else ""), ""]
            if a["colunas"]:
                out += ["| Coluna | Descrição |", "|---|---|"] + [f"| `{c}` | {d} |" for c, d in a["colunas"]] + [""]
    return "\n".join(x.replace("\n", " ") if x.startswith("|") else x for x in out).rstrip() + "\n"


def html_ficha(fi: dict) -> str:
    """HTML simples (escapado) para a janela do painel."""
    e = html.escape
    c = fi["cobertura"]
    h = [f"<p><b>Conjunto:</b> {e(fi['titulo'])}<br><b>Fonte:</b> {e(fi['fonte'])}"]
    if fi["origem"]:
        h.append(f"<br><b>Origem dos arquivos:</b> {e(fi['origem'])}")
    h.append(f"<br><b>Unidade de registro:</b> {e(fi['registro'])}")
    if c["anos"]:
        h.append(f"<br><b>Cobertura:</b> anos {c['anos'][0]} a {c['anos'][1]}, {c['ufs']} UFs"
                 + (f", {_n(c['linhas'])} registros neste computador" if c["linhas"] else ""))
    if c["dados_ate"]:
        h.append(f"<br><b>Dados até:</b> {c['dados_ate'][5:7]}/{c['dados_ate'][:4]}")
    h.append("</p>")
    if fi["notas"]:
        h.append("<h4>Observações</h4><ul>" + "".join(f"<li>{e(n)}</li>" for n in fi["notas"]) + "</ul>")
    h.append("<h4>Métricas prontas</h4><table class='diag'><tr><th>Métrica</th><th>Cálculo</th><th>Descrição</th></tr>"
             + "".join(f"<tr><td>{e(m['rotulo'])}</td><td>{e(m['formula'])}</td><td>{e(m['descricao'])}</td></tr>"
                       for m in fi["metricas"]) + "</table>")
    h.append("<h4>Variáveis</h4>")
    for p, vs in fi["pastas"].items():
        h.append(f"<details><summary>{e(p)} ({len(vs)})</summary><table class='diag'>"
                 "<tr><th>Variável</th><th>Origem</th><th>Descrição</th><th>Subitens</th></tr>")
        for v in vs:
            h.append(f"<tr><td>{e(v['rotulo'])}{' <i>(só filtro)</i>' if v['somente_filtro'] else ''}</td>"
                     f"<td><code>{e(v['origem'])}</code></td><td>{e(v['descricao'] or '')}</td>"
                     f"<td>{e('; '.join(s for s, _ in v['subitens']))}</td></tr>")
        h.append("</table></details>")
    if fi["cruzamentos"]:
        h.append("<h4>Cruzamentos</h4><ul>" + "".join(f"<li>{e(x)}</li>" for x in fi["cruzamentos"]) + "</ul>")
    if fi["auxiliares"]:
        h.append("<h4>Tabelas auxiliares</h4>")
        for a in fi["auxiliares"]:
            h.append(f"<details><summary><code>{e(a['tabela'])}</code> — {e(a['descricao'])}"
                     + (f" ({_n(a['linhas'])} linhas)" if a["linhas"] else "") + "</summary><table class='diag'>"
                     + "".join(f"<tr><td><code>{e(c)}</code></td><td>{e(d)}</td></tr>" for c, d in a["colunas"])
                     + "</table></details>")
    return "".join(h)


def _arquivo(fid: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", fid.lower()).strip("_") + ".md"


def gravar_todas(cat: Catalogo, pasta: Path, dicionario: dict, atualizacoes: dict, cfg, modelo: dict) -> list[Path]:
    """docs/fichas/<conjunto>.md e um índice."""
    pasta.mkdir(parents=True, exist_ok=True)
    feitos, idx = [], ["# Fichas técnicas dos conjuntos", "",
                       "Geradas por `tabsus web fichas` a partir do catálogo do painel e do dicionário das tabelas "
                       "auxiliares. No painel, a mesma ficha abre no menu ⋯ › Ficha técnica.", ""]
    for fid in cat.fatos:
        fi = montar(cat, fid, dicionario, None, cfg, modelo)   # sem datas de carga: o arquivo não muda a cada dia
        fi["cobertura"]["linhas"] = None
        p = pasta / _arquivo(fid)
        p.write_text(markdown(fi), encoding="utf-8")
        feitos.append(p)
        idx.append(f"- [{fi['curto']}]({p.name}) — {fi['titulo']}")
    (pasta / "README.md").write_text("\n".join(idx) + "\n", encoding="utf-8")
    return feitos
