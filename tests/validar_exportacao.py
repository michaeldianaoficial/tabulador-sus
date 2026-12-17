# SPDX-License-Identifier: AGPL-3.0-or-later
"""Validação da exportação completa (tabsus/bi/exportacao.py).

1. Resultados que cabem na tela: o CSV e o Excel do servidor têm de ser iguais, célula a célula, aos da interface
   (o código de static/app.js roda no Node).
2. Resultado maior que o limite da tela: todas as linhas vão para o arquivo e a soma confere com SQL à mão.
3. Resultado maior que uma planilha: o Excel é recusado antes de gravar.

Uso: python tests/validar_exportacao.py   (precisa do Node e dos dados de internações de AC e RR, 2024 e 2025)
"""
from __future__ import annotations

import csv
import io
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from openpyxl import load_workbook  # noqa: E402

from tabsus.bi import app, conexao, exportacao, metadados, motor  # noqa: E402

R = "sih.rd:"
RECORTE = [{"var": R + "ano_arquivo", "op": "entre", "valores": [2024, 2025]}, {"var": R + "uf_arquivo", "op": "em", "valores": ["AC", "RR"]}]
REG = {"tipo": "registros"}


def d(nome: str, grao: str | None = None) -> dict:
    return {"var": R + nome, **({"grao": grao} if grao else {})}


def casos(cat) -> list[tuple[str, dict]]:
    mostrar = [dict(REG, mostrar=m) for m in ("valor", "pct_total", "pct_linha", "pct_coluna", "var_ant", "dif_ant")]
    obitos = {"tipo": "metrica", "id": "taxa_mortalidade"}
    taxa = [obitos] if any(m["id"] == obitos["id"] for m in cat.fatos["sih.rd"].metricas) else []
    val = [{"tipo": t, "var": R + "val_tot"} for t in ("soma", "media", "mediana")]
    out = [
        ("uma dimensão, todos os modos de mostrar", [d("sexo")], [], mostrar),
        ("sem colunas, valores e datas", [d("munic_res")], [], [REG, *val, {"tipo": "minimo", "var": R + "dt_inter"}, *taxa]),
        ("tabela dinâmica, todos os modos de mostrar", [d("car_int")], [d("dt_inter", "ano")], mostrar),
        ("duas linhas × duas colunas", [d("diag_princ"), d("sexo")], [d("raca_cor"), d("car_int")], [REG, val[0]]),
        ("ordenada por valor", [d("diag_princ")], [d("sexo")], [REG], {"por": "valor", "indice": 0, "dir": "desc"}),
    ]
    out += [(f"data por {g}", [d("dt_inter", g)], [d("sexo")], [REG]) for g in ("mes", "trimestre", "mes_do_ano", "dia", "dia_semana")]
    specs = [(c[0], {"fato": "sih.rd", "linhas": c[1], "colunas": c[2], "valores": c[3], "recorte": RECORTE,
                     **({"ordem": c[4]} if len(c) > 4 else {})}) for c in out]
    # cada variável que pode ser dimensão, sozinha: confere o texto das categorias
    for v in cat.vars.values():
        if v.fato == "sih.rd" and not v.somente_filtro and not v.oculta and "!" not in v.id and v.id != R + "n_aih":
            specs.append((f"variável {v.id}", {"fato": "sih.rd", "linhas": [{"var": v.id}], "colunas": [], "valores": [REG],
                                               "recorte": [{"var": R + "ano_arquivo", "op": "entre", "valores": [2025, 2025]},
                                                           {"var": R + "uf_arquivo", "op": "em", "valores": ["RR"]}]}))
    return specs


NODE = r"""
const fs = require('fs');
const js = fs.readFileSync(process.argv[2], 'utf8'), casos = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const secao = (nome) => { const m = js.split(/^\/\/ -{20,} /m).find(s => s.startsWith(nome + '\n')); if (!m) throw new Error('seção ausente: ' + nome); return m.slice(nome.length); };
const funcao = (nome) => js.match(new RegExp(`^function ${nome}\\([^]*?^}`, 'm'))[0];
const codigo = [secao('formatação'), secao('renderização do resultado').replace(/^const VISUAIS[^]*/m, ''), secao('modelo do resultado'),
  funcao('csvDe'), funcao('linhasPlanas')].join('\n');
const rodar = new Function('VARS', 'casos', `let st; const descricaoValor = () => '', valoresPadrao = () => [];
  ${codigo}
  return casos.map(({spec, res}) => {
    st = {linhas: spec.linhas, colunas: spec.colunas, valores: spec.valores};
    const M = modeloResultado(res), mat = matriz(M, 16000);
    const limpa = (l) => l.map(c => ('v' in c && c.num) ? {v: c.v, f: c.f, total: !!c.total} : {t: c.t ?? '', span: c.span || 1, num: !!c.num, total: !!c.total});
    return {csv: csvDe([['T'], ['n1'], [], ...linhasPlanas(mat)]), dims: M.dims.map(rotuloDim), vals: M.mets.map((_m, j) => rotuloMet(M, j)),
            xlsx: {titulo: 'T', notas: ['n1'], cabecalho: mat.cab.map(limpa), linhas: mat.corpo.map(limpa), rodape: mat.rodape.map(limpa), fixas: mat.fixas}};
  });`);
const vars = new Map(JSON.parse(fs.readFileSync(process.argv[4], 'utf8')).map(v => [v.id, v]));
fs.writeFileSync(process.argv[5], JSON.stringify(rodar(vars, casos)));
"""


def resultado(bd, cat, spec) -> dict:
    """A resposta de /api/consulta que a interface usa."""
    comp = motor.compilar(cat, spec)
    cols, linhas = bd.consultar(comp.consulta, comp.params)
    usar = [i for i, c in enumerate(cols) if c not in ("_rn", "_n")]
    return json.loads(json.dumps({"colunas": [cols[i] for i in usar], "linhas": [[ln[i] for i in usar] for ln in linhas],
                                  "saidas": [s.__dict__ for s in comp.saidas], "dims_linhas": comp.dims_linhas,
                                  "dims_colunas": comp.dims_colunas}, default=app._json))


def planilha(arq) -> list[list]:
    ws = load_workbook(arq).active
    linhas = [[(c.value, c.number_format if c.value is not None else None, c.font.b) for c in ln] for ln in ws.iter_rows()]
    return linhas, sorted(str(m) for m in ws.merged_cells.ranges), ws.freeze_panes


def main() -> int:
    cat = metadados.Catalogo.carregar()
    bd = conexao.banco(conexao.carregar_config())
    falhas = total = 0

    def conferir(nome: str, ok: bool, detalhe: str = "") -> None:
        nonlocal falhas, total
        total += 1
        falhas += not ok
        if not ok or not nome.startswith("variável"):
            print(f"{'OK   ' if ok else 'FALHA'} {nome}{': ' + detalhe if detalhe else ''}")

    lista = casos(cat)
    dados = [{"spec": s, "res": resultado(bd, cat, s)} for _n, s in lista]
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        vs = [v for f in cat.para_interface()["fatos"] for v in f["vars"]]
        for nome, x in (("c.json", dados), ("v.json", vs)):
            (tmp / nome).write_text(json.dumps(x, ensure_ascii=False), encoding="utf-8")
        (tmp / "t.js").write_text(NODE, encoding="utf-8")
        subprocess.run(["node", str(tmp / "t.js"), str(app.ESTATICO / "app.js"), *(str(tmp / x) for x in ("c.json", "v.json", "s.json"))], check=True)
        tela = json.loads((tmp / "s.json").read_text(encoding="utf-8"))

        for (nome, spec), t in zip(lista, tela):
            cur = bd.cursor()
            try:
                tab = exportacao.Tabela(cat, spec, t["dims"], t["vals"], cur)
                exportacao.gravar_csv(tab, tmp / "a.csv", "T", ["n1"])
                a, b = (tmp / "a.csv").read_bytes().decode("utf-8").split("\r\n"), t["csv"].split("\r\n")
                dif = next((f"servidor {x!r} × tela {y!r}" for x, y in zip(a, b) if x != y), "" if len(a) == len(b) else f"{len(a)} × {len(b)} linhas")
                conferir(nome + " (CSV)", not dif, dif)
                if not nome.startswith("variável"):
                    exportacao.gravar_xlsx(tab, tmp / "a.xlsx", "T", ["n1"])
                    (la, ma, fa), (lb, mb, fb) = planilha(tmp / "a.xlsx"), planilha(io.BytesIO(app._xlsx(t["xlsx"])))
                    dif = next((f"servidor {x} × tela {y}" for p, q in zip(la, lb) for x, y in zip(p, q) if x[:2] != y[:2]), "")
                    conferir(nome + " (Excel)", not dif and len(la) == len(lb) and ma == mb and fa == fb, dif)
            finally:
                cur.close()

        # maior que a tela: município × diagnóstico × mês, com e sem colunas
        onde = "FROM sih.rd WHERE ano_arquivo BETWEEN 2024 AND 2025 AND uf_arquivo IN ('AC','RR')"
        regs = bd.consultar(f"SELECT count(*) {onde}")[1][0][0]
        for cols, chave in (([], "munic_res, diag_princ, date_trunc('month', dt_inter), sexo"), ([d("sexo")], "munic_res, diag_princ, date_trunc('month', dt_inter)")):
            linhas = [d("munic_res"), d("diag_princ"), d("dt_inter", "mes")] + ([] if cols else [d("sexo")])
            n = bd.consultar(f"SELECT count(*) FROM (SELECT DISTINCT {chave} {onde})")[1][0][0]
            cur = bd.cursor()
            tab = exportacao.Tabela(cat, {"fato": "sih.rd", "linhas": linhas, "colunas": cols, "valores": [REG], "recorte": RECORTE},
                                    ["x"] * (len(linhas) + len(cols)), ["Registros"], cur)
            exportacao.gravar_csv(tab, tmp / "g.csv", "T", [])
            with open(tmp / "g.csv", encoding="utf-8-sig", newline="") as f:
                corpo = list(csv.reader(f, delimiter=";"))[3:-1]
            exportacao.gravar_xlsx(tab, tmp / "g.xlsx", "T", [])
            ws = load_workbook(tmp / "g.xlsx", read_only=True).active
            soma_x = sum(ln[-1] for ln in list(ws.iter_rows(values_only=True))[3:-1])
            ok = n > 20000 and len(corpo) == n and sum(int(ln[-1]) for ln in corpo) == soma_x == regs
            conferir(f"maior que a tela{', com colunas' if cols else ''}", ok, f"{len(corpo)} linhas (SQL: {n}), {regs} internações")
            if not cols:
                limite, exportacao.EXCEL_LINHAS = exportacao.EXCEL_LINHAS, n
                try:
                    exportacao.gravar_xlsx(tab, tmp / "nao.xlsx", "T", [])
                    conferir("Excel recusado acima do limite de linhas", False)
                except exportacao.GrandeDemais as e:
                    conferir("Excel recusado acima do limite de linhas", not (tmp / "nao.xlsx").exists() and bool(re.search("linhas", str(e))), str(e))
                exportacao.EXCEL_LINHAS = limite
            cur.close()
    print(f"\n{total - falhas}/{total} conferências certas.")
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
