# SPDX-License-Identifier: AGPL-3.0-or-later
"""Exportação completa (CSV e Excel) de resultados maiores que o limite da tela.

O painel mostra no máximo `limite_grupos` grupos e exporta sozinho o que coube inteiro. Quando o resultado foi
cortado, a consulta é refeita aqui sem o limite, numa tabela temporária do DuckDB (que usa o disco se faltar
memória), e o arquivo é gravado linha a linha: nem o servidor nem o navegador guardam a tabela inteira.

O conteúdo é o mesmo da exportação do painel (static/app.js: textoDim, modeloResultado, matriz e linhasPlanas).
Mudou lá, mude aqui; tests/validar_exportacao.py compara os dois com o Node.
"""
from __future__ import annotations

import datetime as dt
import re
from decimal import ROUND_HALF_UP, Decimal
from itertools import groupby
from pathlib import Path

from . import motor
from .conexao import Interrompida
from .metadados import Catalogo, Var

# limites de uma planilha do Excel (formato .xlsx)
EXCEL_LINHAS, EXCEL_COLUNAS = 1_048_576, 16_384
FORMATOS_XLSX = {"inteiro": "#,##0", "moeda": "#,##0.00", "decimal": "#,##0.00", "pct": "0.0", "data": "dd/mm/yyyy"}
MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
DIAS = ["", "segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
LOTE = 10_000


class GrandeDemais(ValueError):
    """O resultado não cabe numa planilha do Excel (mensagem mostrada ao usuário)."""


# ------------------------------------------------------------------ textos (iguais aos da tela)


def _simples(v):
    """Valor do DuckDB como chega ao navegador (JSON): decimal vira número e data vira texto AAAA-MM-DD."""
    if isinstance(v, Decimal):
        v = float(v)
    if isinstance(v, float) and v.is_integer() and abs(v) < 1e21:
        return int(v)
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat()
    return v


def _milhar(n, minimo: int = 0, maximo: int = 0) -> str:
    """Número em português: ponto nos milhares, vírgula nos decimais (de `minimo` a `maximo` casas)."""
    s = f"{Decimal(str(n)).quantize(Decimal(1).scaleb(-maximo), ROUND_HALF_UP):,f}"
    inteiro, _, dec = s.partition(".")
    dec = dec.rstrip("0").ljust(minimo, "0")
    return inteiro.replace(",", ".") + ("," + dec if dec else "")


def _data(s: str) -> str:
    a, m, d = s[:10].split("-")
    return f"{d}/{m}/{a}"


def _romano(n: int) -> str:
    out = ""
    for v, r in ((10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while n >= v:
            out += r
            n -= v
    return out or "0"


def _codigo(v: Var, cod) -> str:
    s, f = str(cod), v.formato_codigo or ""
    if f == "cid":
        return f"{s[:3]}.{s[3:]}" if len(s) == 4 and re.match(r"[A-Z]\d", s) else s
    if f.startswith("zeros"):
        return s.rjust(int(f[5:]), "0")
    if f == "romano":
        return re.sub(r"\d+$", lambda m: _romano(int(m[0])), s)
    return s


def texto_dim(v: Var, grao: str | None, cod, rot) -> str:
    """Texto de uma categoria, como na tela (textoDim)."""
    grao = grao or (v.derivada or {}).get("grao")
    if cod is None:
        return rot if rot is not None else "Ignorado / vazio"
    if v.tipo == "boolean":
        return "Sim" if cod is True else "Não"
    s = str(cod)
    if grao == "mes":
        return f"{MESES[int(s[5:7]) - 1]}/{s[:4]}"
    if grao == "trimestre":
        return f"{(int(s[5:7]) - 1) // 3 + 1}º tri/{s[:4]}"
    if grao == "mes_do_ano":
        return MESES[cod - 1]
    if grao == "dia_semana":
        return DIAS[cod]
    if grao == "dia":
        return _data(s)
    if grao == "inteiro":
        return _milhar(cod)
    if grao == "exato":
        return _milhar(cod, 0, 4)
    if grao:
        return s
    if v.tipo == "date":
        return _data(s)
    if v.rot or v.faixa or (v.derivada or {}).get("tipo") == "idade_unidade":
        if rot is None:
            return f"{cod} (sem descrição)"
        return f"{_codigo(v, cod)} - {rot}" if v.mostrar_codigo else rot
    if v.escala:
        return _milhar(cod, 2, 2)
    if isinstance(cod, float):
        return _milhar(cod, 0, 4)
    if isinstance(cod, int) and not re.match(r"ano|mes", v.origem.split(".")[-1]) and v.classe != "identificador":
        return _milhar(cod)
    return s


# ------------------------------------------------------------------ tabela montada (fluxo de linhas)


class Tabela:
    """Resultado completo de uma consulta: cabeçalho, linhas e totais prontos para gravar. As células de valor são
    pares (valor, formato); as demais, texto."""

    def __init__(self, cat: Catalogo, spec: dict, rotulos_dims: list[str], rotulos_valores: list[str], cur, cancelada=lambda: False):
        self.comp = motor.compilar(cat, spec, completo=True)
        # a consulta pode ir para outro fato (métricas dos itens da AIH): as variáveis são as da especificação do painel
        self.dims = [(cat.vars[d["var"]], d.get("grao")) for d in (spec.get("linhas") or []) + (spec.get("colunas") or [])]
        self.rot_dims, self.rot_vals = [str(x) for x in rotulos_dims], [str(x) for x in rotulos_valores]
        self.nl, self.nc = self.comp.dims_linhas, self.comp.dims_colunas
        self.mets = [s for s in self.comp.saidas if s.tipo == "valor"]
        self.nm = len(self.mets)
        if len(self.rot_dims) != len(self.dims) or len(self.rot_vals) != self.nm:
            raise motor.ErroConsulta("rótulos da exportação não correspondem à análise")
        self.mostrar = [m.get("mostrar") or "valor" for m in spec.get("valores") or [{}]]
        self.cur, self.cancelada = cur, cancelada
        self._textos: list[dict] = [{} for _ in self.dims]
        cur.execute(f"CREATE OR REPLACE TEMP TABLE exportacao AS {self.comp.consulta.as_string()}", self.comp.params or None)
        self.idx = {d[0]: i for i, d in enumerate(cur.execute("SELECT * FROM exportacao LIMIT 0").description)}
        self.tg = next(self._ler("SELECT * FROM exportacao WHERE tipo = 'tg'"), None)
        # colunas na ordem da tela: a dos totais de coluna ou, sem dimensão de linha, a do detalhe
        self.cols: dict[tuple, tuple] = {}
        if self.nc:
            for ln in self._ler(f"SELECT * FROM exportacao WHERE tipo = '{'tc' if self.nl else 'd'}' ORDER BY _rn"):
                self.cols.setdefault(self._chave(ln, self.nl, self.nl + self.nc), ln)
        self.fixas = max(1, self.nl)

    def fechar(self) -> None:
        self.cur.execute("DROP TABLE IF EXISTS exportacao")

    def _ler(self, q: str):
        # só as colunas que o DuckDB devolve como decimal, fração ou data precisam de conversão
        trocar = [i for i, c in enumerate(self.cur.execute(q).description)
                  if str(c[1]).upper().startswith(("DECIMAL", "DOUBLE", "FLOAT", "DATE", "TIMESTAMP"))]
        while lote := self.cur.fetchmany(LOTE):
            if self.cancelada():
                raise Interrompida("exportação cancelada")
            for ln in lote:
                ln = list(ln)
                for i in trocar:
                    ln[i] = _simples(ln[i])
                yield ln

    def _chave(self, ln, de: int, ate: int) -> tuple:
        return tuple(ln[self.idx[f"d{i}c"]] for i in range(de, ate))

    def _texto(self, ln, i: int) -> str:
        cod = ln[self.idx[f"d{i}c"]]
        r = self.idx.get(f"d{i}r")
        chave = (cod, ln[r] if r is not None else None)
        guardados = self._textos[i]
        t = guardados.get(chave)
        if t is None:
            if len(guardados) > 200_000:   # dimensão com milhões de valores: não guarda todos
                guardados.clear()
            t = guardados[chave] = texto_dim(*self.dims[i], *chave)
        return t

    def _valor(self, j: int, ln, rt=None, ct=None, ant=None) -> tuple:
        """(valor, formato) conforme "mostrar como"; rt, ct e ant: total da linha, total da coluna e célula anterior."""
        bruto = lambda x: None if x is None else x[self.idx[f"m{j}"]]  # noqa: E731
        v, modo, fmt = bruto(ln), self.mostrar[j], self.mets[j].formato
        if modo == "valor" or v is None:
            return v, "taxa" if re.search(r"\(%\)\s*$", self.mets[j].rotulo or "") else fmt
        if modo in ("var_ant", "dif_ant"):
            a = bruto(ant)
            if a is None:
                return None, "pct"
            if modo == "dif_ant":
                return _simples(v - a), "inteiro" if fmt == "inteiro" else "decimal"
            return (_simples(100 * (v - a) / abs(a)) if a else None), "pct"
        base = bruto(self.tg if modo == "pct_total" else rt if modo == "pct_linha" else ct)
        return (_simples(100 * v / base) if base else None), "pct"

    def _valores(self, ln, **ctx) -> list[tuple]:
        return [self._valor(j, ln, **ctx) for j in range(self.nm)]

    # -------------------------------------------------- partes
    @property
    def n_linhas(self) -> int:
        """Linhas do corpo (sem cabeçalho e totais)."""
        if self.nc and not self.nl:
            return 1
        tipo = "tl" if self.nc else "d"
        return self.cur.execute("SELECT count(*) FROM exportacao WHERE tipo = ?", [tipo]).fetchone()[0]

    @property
    def n_colunas(self) -> int:
        return self.fixas + self.nm * (len(self.cols) + 1 if self.nc else 1)

    def cabecalho(self) -> list[list[tuple[str, int, bool]]]:
        """Linhas do cabeçalho: (texto, colunas que ocupa, é de valor?)."""
        if not self.nc:
            return [[(t, 1, False) for t in self.rot_dims] + [(t, 1, True) for t in self.rot_vals]]
        cab = []
        refs = list(self.cols.values())
        prefixos = [tuple(self._texto(ln, self.nl + q) for q in range(self.nc)) for ln in refs]
        for c in range(self.nc):
            linha = [(" / ".join(self.rot_dims[:self.nl]) if c == self.nc - 1 else "", self.fixas, False)]
            for p, grupo in groupby(prefixos, key=lambda p: p[:c + 1]):
                linha.append((p[c], sum(1 for _ in grupo) * self.nm, True))
            cab.append(linha + [("Total" if c == 0 else "", self.nm, True)])
        if self.nm > 1:
            cab.append([("", self.fixas, False)] + [(t, 1, True) for _ in range(len(refs) + 1) for t in self.rot_vals])
        return cab

    def corpo(self):
        nl, tg = self.nl, self.tg
        if not self.nc:
            ant = None
            for ln in self._ler("SELECT * FROM exportacao WHERE tipo = 'd' ORDER BY _rn"):
                yield [self._texto(ln, i) for i in range(nl)] + self._valores(ln, rt=ln, ct=tg, ant=ant)
                ant = ln
            return
        # linhas na ordem em que aparecem no detalhe, cada uma com o seu total (tl) e as suas células (d) juntos
        if nl:
            tc = {k: ln for k, ln in self.cols.items()}
            por = ", ".join(f"d{i}c" for i in range(nl))
            q = (f"SELECT * EXCLUDE (_ordem) FROM (SELECT *, min(_rn) FILTER (WHERE tipo = 'd') OVER (PARTITION BY {por}) AS _ordem "
                 "FROM exportacao WHERE tipo IN ('d', 'tl')) ORDER BY _ordem, tipo DESC, _rn")
        else:
            tc, q = {}, "SELECT * FROM exportacao WHERE tipo = 'd' ORDER BY _rn"
        for _k, grupo in groupby(self._ler(q), key=lambda ln: self._chave(ln, 0, nl)):
            rt, cel, ref = None, {}, None
            for ln in grupo:
                if ln[self.idx["tipo"]] == "tl":
                    rt = ln
                else:
                    cel[self._chave(ln, nl, nl + self.nc)] = ln
                ref = ref or ln
            linha, ant = [self._texto(ref, i) for i in range(nl)] or [""], None
            for kc in self.cols:
                ln = cel.get(kc)
                linha += self._valores(ln, rt=rt, ct=tc.get(kc), ant=ant)
                ant = ln
            yield linha + self._valores(rt, rt=rt, ct=tg)

    def rodape(self) -> list[list]:
        tg = self.tg
        if tg is None:
            return []
        linha, ant = ["Total"] + [""] * (self.fixas - 1), None
        for ct in self.cols.values() if self.nc else []:
            ct = ct if self.nl else None   # sem dimensão de linha não há totais de coluna
            linha += self._valores(ct, rt=tg, ct=ct, ant=ant)
            ant = ct
        return [linha + self._valores(tg, rt=tg, ct=tg)]


# ------------------------------------------------------------------ gravação


def _num_csv(v, fmt: str) -> str:
    if v is None:
        return ""
    if fmt == "data":
        return _data(str(v))
    s = str(v)
    if isinstance(v, float) and "e" in s:
        s = format(Decimal(s), "f")
    return s.replace(".", ",")


def _esc(s: str) -> str:
    return '"' + s.replace('"', '""') + '"' if any(c in s for c in ';"\n') else s


def gravar_csv(tab: Tabela, destino: Path, titulo: str, notas: list[str]) -> int:
    """CSV com ; e vírgula decimal (Excel em português), UTF-8 com BOM. Devolve as linhas do corpo."""
    n = 0
    plana = lambda ln: ";".join(_esc(c) if isinstance(c, str) else _esc(_num_csv(*c)) for c in ln)  # noqa: E731
    with open(destino, "w", encoding="utf-8-sig", newline="") as f:
        f.write("\r\n".join([_esc(t) for t in [titulo, *notas]] + [""]))
        for cab in tab.cabecalho():
            f.write("\r\n" + ";".join(_esc(t) + ";" * (span - 1) for t, span, _num in cab))
        for ln in tab.corpo():
            f.write("\r\n" + plana(ln))
            n += 1
        for ln in tab.rodape():
            f.write("\r\n" + plana(ln))
    return n


def conferir_excel(tab: Tabela, notas: list[str]) -> None:
    """Recusa, antes de gravar, o que não cabe numa planilha do Excel."""
    extras = 2 + len(notas) + (tab.nc + (tab.nm > 1) if tab.nc else 1) + 1   # título, notas, linha vazia, cabeçalho, total
    n, c = tab.n_linhas, tab.n_colunas
    if n + extras > EXCEL_LINHAS:
        raise GrandeDemais(f"O resultado tem {_milhar(n)} linhas, e uma planilha do Excel aceita no máximo "
                           f"{_milhar(EXCEL_LINHAS)} (contando título, cabeçalho e total). Exporte em CSV ou refine os filtros.")
    if c > EXCEL_COLUNAS:
        raise GrandeDemais(f"O resultado tem {_milhar(c)} colunas, e uma planilha do Excel aceita no máximo "
                           f"{_milhar(EXCEL_COLUNAS)}. Exporte em CSV ou leve uma das variáveis de Colunas para Linhas.")


def gravar_xlsx(tab: Tabela, destino: Path, titulo: str, notas: list[str]) -> int:
    """Planilha no mesmo padrão da exportação do painel (app._xlsx), em modo de gravação contínua."""
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    conferir_excel(tab, notas)
    wb = Workbook(write_only=True)
    ws = wb.create_sheet("Análise")

    def celula(valor, fonte=None, fundo=None, alinhar=None):
        x = WriteOnlyCell(ws, ILLEGAL_CHARACTERS_RE.sub("", valor) if isinstance(valor, str) else valor)
        if fonte:
            x.font = fonte
        if fundo:
            x.fill = fundo
        if alinhar:
            x.alignment = Alignment(horizontal=alinhar)
        return x

    cab, rodape = tab.cabecalho(), tab.rodape()
    corpo = tab.corpo()
    amostra = [ln for _, ln in zip(range(500), corpo)]   # as larguras precisam vir antes das linhas
    largs = [8] * tab.n_colunas
    for linha in cab:
        c = 0
        for t, span, _num in linha:
            largs[c] = max(largs[c], len(t) + 2)
            c += span
    for ln in amostra:
        for c, x in enumerate(ln):
            largs[c] = max(largs[c], len(x if isinstance(x, str) else str(x[0] or "")) + 2)
    for c, larg in enumerate(largs, start=1):
        ws.column_dimensions[get_column_letter(c)].width = min(60, larg)

    topo = [titulo, *notas]
    ini = len(topo) + 2
    ws.freeze_panes = f"{get_column_letter(tab.fixas + 1)}{ini + len(cab)}"
    for i, t in enumerate(topo):
        ws.append([celula(t, Font(bold=i == 0, size=9 if i else 13, color="161616"))])
    ws.append([])
    fundo_cab, fonte_cab = PatternFill("solid", fgColor="E0E0E0"), Font(bold=True, color="161616")
    for r, linha in enumerate(cab, start=ini):
        cels, c = [], 1
        for t, span, num in linha:
            cels.append(celula(t, fonte_cab, fundo_cab, "right" if num else "left"))
            cels += [None] * (span - 1)
            if span > 1:
                ws.merged_cells.add(f"{get_column_letter(c)}{r}:{get_column_letter(c + span - 1)}{r}")
            c += span
        ws.append(cels)

    def gravador(fonte=None, fundo=None):
        """Grava linhas reutilizando uma célula formatada por coluna (a linha é escrita na hora)."""
        modelos: dict = {}

        def gravar(ln):
            saida = []
            for c, x in enumerate(ln):
                v, fmt = (ILLEGAL_CHARACTERS_RE.sub("", x), None) if isinstance(x, str) else x
                if v is None and not fundo:
                    saida.append(None)
                    continue
                m = modelos.get((c, fmt))
                if m is None:
                    m = modelos[(c, fmt)] = celula(None, fonte, fundo)
                    m.number_format = FORMATOS_XLSX.get(fmt, "General")
                if fmt == "data" and isinstance(v, str):
                    m.value = dt.date.fromisoformat(v[:10])
                    m.number_format = FORMATOS_XLSX["data"]
                else:
                    m.value = v
                    if isinstance(v, str):
                        m.data_type = "s"   # texto que começa com "=" não é fórmula
                saida.append(m)
            ws.append(saida)
        return gravar

    gravar, n = gravador(), 0
    for parte in (amostra, corpo):
        for ln in parte:
            gravar(ln)
            n += 1
    gravar = gravador(Font(bold=True), PatternFill("solid", fgColor="F4F4F4"))
    for ln in rodape:
        gravar(ln)
    wb.save(destino)
    return n
