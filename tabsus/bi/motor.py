# SPDX-License-Identifier: AGPL-3.0-or-later
"""Motor de consultas: especificação visual (JSON) → SQL parametrizado para o DuckDB (views sobre os Parquet).

Garantias:
- identificadores (tabelas, colunas) só vêm do catálogo; o cliente envia ids de variáveis, nunca nomes;
- valores de filtro vão sempre como parâmetros vinculados, convertidos para o tipo da coluna;
- dimensões só por caminhos muitos-para-um a partir do fato (nunca multiplicam registros);
  somas/médias/medianas só sobre colunas do próprio fato; o caminho um-para-muitos (RD → itens
  do SP) só existe como filtro EXISTS ("internações com algum item que...");
- totais por GROUPING SETS, corretos inclusive para contagem distinta e mediana;
- filtros de ano/UF (diretos ou por equivalência) chegam às colunas do caminho dos Parquet
  (ano_arquivo=/uf_arquivo=), e o DuckDB só abre os arquivos das partições pedidas.

Especificação:
{
  "fato": "sih.rd",
  "linhas":  [{"var": id, "grao": "mes"}],            # grao só para datas
  "colunas": [{"var": id}],
  "valores": [{"tipo": "registros"} | {"tipo": "metrica", "id": "obitos"} |
              {"tipo": "soma"|"media"|"mediana"|"minimo"|"maximo"|"contagem_distinta", "var": id}],
  "recorte": [filtro, ...],                            # filtros globais (sempre E)
  "filtros": {"op": "e"|"ou", "itens": [filtro | grupo, ...]},
  "ordem":   {"por": "valor"|"dim", "indice": 0, "dir": "desc"},
  "limite":  20000
}
filtro = {"var": id, "op": "em"|"nao_em"|"igual"|"diferente"|"maior"|"maior_igual"|"menor"|"menor_igual"|
          "entre"|"contem"|"comeca"|"termina"|"texto_igual"|"nulo"|"nao_nulo", "valores": [...]}
"""
from __future__ import annotations

import re
import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from . import sql
from .metadados import INTEIROS, NUMERICOS, Catalogo, Var, agregacoes, graos

GRAOS = {
    "ano": "(extract(year FROM {x}))::int",
    "trimestre": "date_trunc('quarter', {x})::date",
    "mes": "date_trunc('month', {x})::date",
    "mes_do_ano": "(extract(month FROM {x}))::int",
    "dia": "{x}",
    "dia_semana": "(extract(isodow FROM {x}))::int",
    "inteiro": "(floor({x}))::int",     # parte inteira (ex.: anos completos de idade)
    "exato": "{x}",
}
OPS_COMPARACAO = {"igual": "=", "diferente": "<>", "maior": ">", "maior_igual": ">=", "menor": "<", "menor_igual": "<="}
OPS_TEXTO = {"contem", "comeca", "termina", "texto_igual"}
OPS_PODA = {"em", "igual", "entre", "maior", "maior_igual", "menor", "menor_igual"}
AGREG_ADITIVAS = {"registros", "contagem", "soma", "media", "minimo", "maximo"}


class ErroConsulta(ValueError):
    """Especificação inválida (mensagem mostrada ao usuário)."""


@dataclass
class Saida:
    nome: str
    tipo: str            # "dim_cod" | "dim_rot" | "valor"
    indice: int
    formato: str = ""
    rotulo: str = ""


@dataclass
class Compilada:
    consulta: sql.Composed
    params: dict
    saidas: list[Saida]
    fato: str
    dims_linhas: int
    dims_colunas: int
    limite: int | None
    avisos: list[str] = field(default_factory=list)
    leituras: list[tuple[str, list]] = field(default_factory=list)   # [(fato lido, [(coluna, op, valores) que podam])]
    passadas: int = 1     # leituras completas dos dados (valores não aditivos: uma por conjunto de totais)


# ------------------------------------------------------------------ conversão de valores


def converter(v: Var, valor, escalar: bool = True):
    """Converte um valor vindo do JSON para o tipo da coluna (e desfaz a escala de exibição)."""
    if valor is None:
        return None
    tipo = "smallint" if v.faixa else v.tipo
    try:
        if tipo in INTEIROS:
            if v.escala and escalar:
                return int((Decimal(str(valor)) / Decimal(str(v.escala))).to_integral_value())
            return int(valor)
        if tipo in NUMERICOS:
            return Decimal(str(valor))
        if tipo == "date":
            return dt.date.fromisoformat(str(valor)[:10])
        if tipo == "boolean":
            if isinstance(valor, bool):
                return valor
            return str(valor).lower() in ("true", "1", "sim", "s", "t")
        return str(valor)
    except (ValueError, InvalidOperation, ArithmeticError):
        raise ErroConsulta(f"valor inválido para {v.rotulo}: {valor!r}")


def _escape_like(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# ------------------------------------------------------------------ compilador


def _trocar_vars(x, troca):
    if isinstance(x, dict):
        return {k: (troca(v) if k == "var" and isinstance(v, str) else _trocar_vars(v, troca)) for k, v in x.items()}
    if isinstance(x, list):
        return [_trocar_vars(v, troca) for v in x]
    return x


def traduzir_grao(cat: Catalogo, spec: dict) -> dict:
    """Conjunto unificado (RD com as métricas do SP): se só métricas dos itens foram pedidas, a consulta vai para a
    tabela de itens. Dimensões e filtros da AIH viram os do RD pela ligação (@id/...); os filtros do item
    (!id/...) passam a valer item a item. Misturar métricas da AIH e dos itens não é possível numa só consulta."""
    fato = cat.fatos.get(spec.get("fato"))
    if fato is None:
        return spec
    vals = spec.get("valores") or []
    graos = {next((m.get("grao") for m in fato.metricas if m["id"] == it.get("id")), None) if it.get("tipo") == "metrica" else None
             for it in vals} or {None}
    if graos == {None}:
        return spec
    if len(graos) > 1:
        raise ErroConsulta("métricas da AIH e dos itens da AIH não podem ser combinadas na mesma tabela: "
                           "faça uma tabela para cada grupo")
    lg = cat.ligacoes[graos.pop()]
    itens = lg["de"]
    pref_inv, pref_princ = f"{fato.id}:!{lg['id']}/", f"{fato.id}:"

    def troca(vid: str) -> str:
        if vid.startswith(pref_inv):
            return f"{itens}:" + vid[len(pref_inv):]
        if vid.startswith(pref_princ):
            return f"{itens}:@{lg['id']}/" + vid[len(pref_princ):]
        return vid

    novo = _trocar_vars({k: v for k, v in spec.items() if k != "valores"}, troca)
    novo["fato"] = itens
    novo["valores"] = [dict(it, id=it["id"].removeprefix("item:")) for it in vals]
    # ano e UF do arquivo: o SP tem os próprios (mesma partição do RD), mais rápidos que pela ligação
    for k in ("recorte",):
        novo[k] = [dict(f, var=f["var"].replace(f"@{lg['id']}/", "")) if f.get("var", "").split("/")[-1] in lg["colunas"]
                   and f["var"].replace(f"@{lg['id']}/", "") in cat.vars else f for f in novo.get(k) or []]
    return novo


class Compilador:
    def __init__(self, cat: Catalogo, spec: dict, limite_padrao: int = 20000, completo: bool = False):
        self.cat = cat
        spec = traduzir_grao(cat, spec)
        self.spec = spec
        fid = spec.get("fato")
        if fid not in cat.fatos:
            raise ErroConsulta("escolha uma tabela de dados (fato)")
        self.fato = cat.fatos[fid]
        self.params: dict = {}
        self.joins: list[sql.Composable] = []
        self.aliases: dict[tuple, str] = {(): "t0"}
        self.alias_tabela: dict[str, str] = {"t0": fid}
        # completo: todas as linhas, para a exportação (exportacao.py)
        self.limite = None if completo else max(1, min(int(spec.get("limite") or limite_padrao), 200_000))
        self.avisos: list[str] = []
        self.poda: list[tuple[str, str, list]] = []   # (coluna raiz, op, valores) usados para podar ligações
        self.leituras: list[tuple[str, list]] = []    # fatos lidos por ligações (para a estimativa)

    # -------------------------------------------------- variáveis
    def var(self, vid: str, papel: str) -> Var:
        v = self.cat.vars.get(vid)
        if v is None or v.fato != self.fato.id:
            raise ErroConsulta(f"variável desconhecida para {self.fato.rotulo}: {vid}")
        if v.somente_filtro and papel != "filtro":
            raise ErroConsulta(f"“{v.rotulo}” só pode ser usada como filtro (um item por AIH multiplicaria as internações)")
        return v

    # -------------------------------------------------- junções
    def alias(self, passos: list[dict], base: tuple = (), joins: list | None = None, aliases: dict | None = None) -> str:
        """Alias da tabela ao fim de `passos`, criando as junções (LEFT JOIN) que faltarem."""
        joins = self.joins if joins is None else joins
        aliases = self.aliases if aliases is None else aliases
        chave = base
        atual = aliases[base]
        for p in passos:
            chave = chave + ((p["t"], p.get("col") or p.get("id")),)
            if chave in aliases:
                atual = aliases[chave]
                continue
            novo = f"j{len(self.alias_tabela)}"
            if p["t"] == "rel":
                joins.append(sql.SQL("LEFT JOIN {t} {a} ON {a}.{k} = {b}.{c}").format(
                    t=sql.Identifier(*p["tabela"].split(".")), a=sql.Identifier(novo), k=sql.Identifier(p["chave"]),
                    b=sql.Identifier(atual), c=sql.Identifier(p["col"])))
                self.alias_tabela[novo] = p["tabela"]
            elif p["t"] == "edge":
                lg = self.cat.ligacoes[p["id"]]
                conds = [sql.SQL("{a}.{c} = {b}.{c}").format(a=sql.Identifier(novo), b=sql.Identifier(atual), c=sql.Identifier(c))
                         for c in lg["colunas"]]
                # repete no destino os filtros da raiz sobre colunas da ligação (poda de partições do destino)
                if atual == "t0":
                    for col, op, vals in self.poda:
                        if col in lg["colunas"]:
                            conds.append(self._cond_simples(sql.SQL("{a}.{c}").format(a=sql.Identifier(novo), c=sql.Identifier(col)), op, vals))
                joins.append(sql.SQL("LEFT JOIN {t} {a} ON {conds}").format(
                    t=sql.Identifier(*lg["para"].split(".")), a=sql.Identifier(novo), conds=sql.SQL(" AND ").join(conds)))
                self.leituras.append((lg["para"], [x for x in self.poda if x[0] in lg["colunas"]] if atual == "t0" else []))
                self.alias_tabela[novo] = lg["para"]
            else:
                raise ErroConsulta("caminho inválido")
            aliases[chave] = novo
            atual = novo
        return atual

    def _col(self, v: Var, col: str, base, joins, aliases) -> sql.Composable:
        return sql.SQL("{a}.{c}").format(a=sql.Identifier(self.alias(v.passos, base, joins, aliases)), c=sql.Identifier(col))

    def _idade_unidade(self, v: Var, pos: int, base, joins, aliases) -> sql.Composable:
        """Idade com a unidade de medida (horas, dias, meses, anos), para todas as idades. Código ordenável:
        unidade × 100000 + idade (1 = horas, 2 = dias, 3 = meses, 4 = anos; no SIH, cod_idade 5 = 100 anos ou mais
        vira anos + 100). Sem coluna de unidade (PA), a idade já está em anos."""
        dv = v.derivada
        if dv.get("unidade"):
            i, u = (self._col(v, dv[c], base, joins, aliases) for c in ("idade", "unidade"))
            un = sql.SQL("(CASE WHEN {u} = 5 THEN 4 WHEN {u} IN (1, 2, 3, 4) THEN {u} END)").format(u=u)
            n = sql.SQL("(CASE WHEN {u} = 5 THEN {i} + 100 WHEN {u} IN (1, 2, 3, 4) THEN {i} END)").format(u=u, i=i)
        else:
            a = self._col(v, dv["anos"], base, joins, aliases)
            un = sql.SQL("(CASE WHEN {a} IS NOT NULL THEN 4 END)").format(a=a)
            n = sql.SQL("floor({a})::integer").format(a=a)
        if pos == 0:
            return sql.SQL("({u} * 100000 + {n})::integer").format(u=un, n=n)
        return sql.SQL("({n}::text || ' ' || CASE {u} WHEN 1 THEN CASE WHEN {n} = 1 THEN 'hora' ELSE 'horas' END "
                       "WHEN 2 THEN CASE WHEN {n} = 1 THEN 'dia' ELSE 'dias' END "
                       "WHEN 3 THEN CASE WHEN {n} = 1 THEN 'mês' ELSE 'meses' END "
                       "ELSE CASE WHEN {n} = 1 THEN 'ano' ELSE 'anos' END END)").format(u=un, n=n)

    def _condicional(self, v: Var, e: sql.Composable, pos: int, base, joins, aliases) -> sql.Composable:
        """Valor só quando outra coluna atende (ex.: etnia só para raça/cor indígena); senão, um código fixo."""
        dv = v.derivada
        se = self._col(v, dv["se_col"], base, joins, aliases)
        alt = sql.Literal(dv["senao_codigo"] if pos == 0 else dv["senao_rotulo"])
        return sql.SQL("(CASE WHEN {s} = ANY({p}) THEN {e} ELSE {a} END)").format(
            s=se, p=sql.Literal(dv["se_valores"]), e=e, a=alt)

    def expr_codigo(self, v: Var, grao: str | None = None, base: tuple = (), joins=None, aliases=None) -> sql.Composable:
        dv = v.derivada or {}
        if dv.get("tipo") == "idade_unidade":
            return self._idade_unidade(v, 0, base, joins, aliases)
        if dv.get("tipo") == "condicional":
            e = sql.SQL("{a}.{c}").format(a=sql.Identifier(self.alias(v.passos, base, joins, aliases)), c=sql.Identifier(v.col))
            return self._condicional(v, e, 0, base, joins, aliases)
        if dv.get("tipo") == "qualquer":
            raise ErroConsulta(f"“{v.rotulo}” só pode ser usada como filtro")
        if dv.get("grao"):
            return sql.SQL(GRAOS[dv["grao"]]).format(x=self._col(v, v.col, base, joins, aliases))
        if v.faixa:
            x = sql.SQL("{a}.{c}").format(a=sql.Identifier(self.alias(v.passos, base, joins, aliases)), c=sql.Identifier(v.faixa["col"]))
            return self._case_faixa(x, v.faixa["linhas"], 0)
        e = sql.SQL("{a}.{c}").format(a=sql.Identifier(self.alias(v.passos, base, joins, aliases)), c=sql.Identifier(v.col))
        if grao:
            if grao not in GRAOS or grao not in graos(v):
                raise ErroConsulta(f"agrupamento “{grao}” não se aplica a {v.rotulo}")
            e = sql.SQL(GRAOS[grao]).format(x=e)
        return e

    def expr_rotulo(self, v: Var, base: tuple = (), joins=None, aliases=None) -> sql.Composable | None:
        dv = v.derivada or {}
        if dv.get("tipo") == "idade_unidade":
            return self._idade_unidade(v, 1, base, joins, aliases)
        if dv.get("tipo") == "condicional" and v.rot:
            r = sql.SQL("{a}.{c}").format(a=sql.Identifier(self.alias(v.rot["passos"], base, joins, aliases)), c=sql.Identifier(v.rot["col"]))
            return self._condicional(v, r, 1, base, joins, aliases)
        if v.faixa:
            x = sql.SQL("{a}.{c}").format(a=sql.Identifier(self.alias(v.passos, base, joins, aliases)), c=sql.Identifier(v.faixa["col"]))
            return self._case_faixa(x, v.faixa["linhas"], 1)
        if v.rot:
            return sql.SQL("{a}.{c}").format(a=sql.Identifier(self.alias(v.rot["passos"], base, joins, aliases)), c=sql.Identifier(v.rot["col"]))
        return None

    @staticmethod
    def _case_faixa(x: sql.Composable, linhas: list, pos: int) -> sql.Composable:
        partes = []
        for ln in linhas:
            _ordem, _rot, mi, ma = ln
            if mi is None:
                cond = sql.SQL("{x} IS NULL").format(x=x)
            elif ma is None:
                cond = sql.SQL("{x} >= {mi}").format(x=x, mi=sql.Literal(Decimal(str(mi))))
            else:
                cond = sql.SQL("{x} >= {mi} AND {x} < {ma}").format(x=x, mi=sql.Literal(Decimal(str(mi))), ma=sql.Literal(Decimal(str(ma))))
            val = sql.Literal(ln[0]) if pos == 0 else sql.Literal(ln[1])
            partes.append(sql.SQL("WHEN {c} THEN {v}").format(c=cond, v=val))
        tipo = sql.SQL("smallint") if pos == 0 else sql.SQL("text")
        return sql.SQL("(CASE {p} END)::{t}").format(p=sql.SQL(" ").join(partes), t=tipo)

    # -------------------------------------------------- filtros
    def _param(self, valor) -> sql.Composable:
        nome = f"p{len(self.params)}"
        self.params[nome] = valor
        return sql.Placeholder(nome)

    def _cond_simples(self, e: sql.Composable, op: str, vals: list) -> sql.Composable:
        if op == "em":
            return sql.SQL("{e} = ANY({p})").format(e=e, p=self._param(vals))
        if op == "entre":
            lo, hi = (vals + [None, None])[:2]
            partes = []
            if lo is not None:
                partes.append(sql.SQL("{e} >= {p}").format(e=e, p=self._param(lo)))
            if hi is not None:
                partes.append(sql.SQL("{e} <= {p}").format(e=e, p=self._param(hi)))
            return sql.SQL(" AND ").join(partes) if partes else sql.SQL("TRUE")
        return sql.SQL("{e} {o} {p}").format(e=e, o=sql.SQL(OPS_COMPARACAO[op]), p=self._param(vals[0]))

    def _valores(self, v: Var, f: dict) -> tuple[str, list, bool]:
        op = f.get("op") or "em"
        brutos = f.get("valores")
        brutos = [] if brutos is None else (brutos if isinstance(brutos, list) else [brutos])
        com_nulo = op in ("em", "nao_em") and any(b is None for b in brutos)
        if op in OPS_TEXTO or op in ("nulo", "nao_nulo"):
            return op, brutos, False
        if op != "entre":
            brutos = [b for b in brutos if b is not None]
        return op, [None if b is None else converter(v, b) for b in brutos], com_nulo

    def preparar_poda(self, filtros: list[dict]) -> None:
        """Filtros E de nível superior sobre colunas da raiz: viram restrições repetidas nas ligações
        (ON do LEFT JOIN, EXISTS) e nas colunas equivalentes, para o DuckDB podar partições (arquivos)."""
        for f in filtros:
            if not f:
                continue
            if "itens" in f:
                if (f.get("op") or "e") == "e":
                    self.preparar_poda(f["itens"])
                continue
            v = self.cat.vars.get(f.get("var"))
            if v is None or v.fato != self.fato.id or v.passos or v.faixa:
                continue
            op, vals, com_nulo = self._valores(v, f)
            if op not in OPS_PODA or com_nulo or not [x for x in vals if x is not None]:
                continue
            eq = self.fato.equivalencias.get(v.col) if v.col else None
            if eq:
                col, op, vals = self._equivalente(eq, op, vals)
            elif v.derivada or not v.col:
                continue
            else:
                col = v.col
            self.poda.append((col, op, vals))

    @staticmethod
    def _equivalente(eq: dict, op: str, vals: list) -> tuple[str, str, list]:
        if eq["conversao"] != "ano":
            return eq["alvo"], op, vals
        anos = [None if x is None else x.year for x in vals]
        if op == "em":
            anos = sorted(set(anos))
        elif op in ("maior", "menor"):
            op = {"maior": "maior_igual", "menor": "menor_igual"}[op]   # o ano do limite ainda pode ter linhas
        return eq["alvo"], op, anos

    def filtro(self, f: dict, base: tuple = (), joins=None, aliases=None) -> sql.Composable | None:
        if "itens" in f:
            op = (f.get("op") or "e").lower()
            if op not in ("e", "ou"):
                raise ErroConsulta("grupo de filtros deve ser E ou OU")
            partes = [self.filtro(i, base, joins, aliases) for i in f["itens"] if i]
            partes = [p for p in partes if p is not None]
            if not partes:
                return None
            return sql.SQL("(") + sql.SQL(" AND " if op == "e" else " OR ").join(partes) + sql.SQL(")")
        v = self.var(f.get("var"), "filtro")
        if v.passos and v.passos[0]["t"] == "inv":
            return self._filtro_existe(v, f)
        return self.folha(v, f, base, joins, aliases)

    def _em(self, v: Var, e: sql.Composable, reais: list) -> sql.Composable:
        """e = ANY(valores); na CID-10, a categoria (3 caracteres) inclui as subcategorias (C50 → C500..C509)."""
        cond = sql.SQL("{e} = ANY({p})").format(e=e, p=self._param(reais))
        cats = [x for x in reais if v.formato_codigo == "cid" and isinstance(x, str) and len(x) == 3]
        if cats:
            cond = sql.SQL("({c} OR left({e}, 3) = ANY({p}))").format(c=cond, e=e, p=self._param(cats))
        # Atenção Primária: "CID10:E11" (categoria) inclui CID10:E110..E119
        cats_aps = [x for x in reais if isinstance(x, str) and re.fullmatch(r"CID10:[A-Z]\d\d", x)]
        if cats_aps:
            cond = sql.SQL("({c} OR left({e}, 9) = ANY({p}))").format(c=cond, e=e, p=self._param(cats_aps))
        return cond

    def _folha_qualquer(self, v: Var, f: dict, base, joins, aliases) -> sql.Composable | None:
        """Filtro em várias colunas de uma vez (ex.: diagnósticos secundários 1 a 9): alguma delas atende."""
        op, vals, _ = self._valores(v, f)
        cols = [self._col(v, c, base, joins, aliases) for c in v.derivada["colunas"]]
        if v.derivada.get("atributo"):
            return self._qualquer_atributo(v, op, vals, cols)
        if op == "nulo":
            return sql.SQL("(") + sql.SQL(" AND ").join(sql.SQL("{c} IS NULL").format(c=c) for c in cols) + sql.SQL(")")
        if op == "nao_nulo":
            return sql.SQL("(") + sql.SQL(" OR ").join(sql.SQL("{c} IS NOT NULL").format(c=c) for c in cols) + sql.SQL(")")
        reais = [x for x in vals if x is not None]
        if not reais:
            return None
        if op in OPS_TEXTO:
            t = _escape_like(str(reais[0]))
            padrao = {"contem": f"%{t}%", "comeca": f"{t}%", "termina": f"%{t}", "texto_igual": t}[op]
            p = self._param(padrao)
            return sql.SQL("(") + sql.SQL(" OR ").join(sql.SQL("{c} ILIKE {p} ESCAPE '\\'").format(c=c, p=p) for c in cols) + sql.SQL(")")
        if op not in ("em", "nao_em", "igual"):
            raise ErroConsulta(f"“{v.rotulo}” aceita só lista de valores ou busca por texto")
        cond = sql.SQL("(") + sql.SQL(" OR ").join(sql.SQL("coalesce({c}, FALSE)").format(c=self._em(v, c, reais)) for c in cols) + sql.SQL(")")
        return sql.SQL("NOT {c}").format(c=cond) if op == "nao_em" else cond

    def _qualquer_atributo(self, v: Var, op: str, vals: list, cols: list) -> sql.Composable | None:
        """Alguma das colunas tem um código cujo atributo no domínio atende (semijunção por coluna)."""
        d = v.dominio
        attr = sql.SQL("d.{c}").format(c=sql.Identifier(v.derivada["atributo"]))
        reais = [x for x in vals if x is not None]
        if op in ("nulo", "nao_nulo"):
            cond = sql.SQL("{a} IS NOT NULL").format(a=attr)
        elif op in OPS_TEXTO:
            if not reais:
                return None
            t = _escape_like(str(reais[0]))
            padrao = {"contem": f"%{t}%", "comeca": f"{t}%", "termina": f"%{t}", "texto_igual": t}[op]
            alvo = sql.SQL("d.{c}").format(c=sql.Identifier(d["rotulo"])) if d.get("rotulo") else sql.SQL("{a}::text").format(a=attr)
            cond = sql.SQL("{a} ILIKE {p} ESCAPE '\\'").format(a=alvo, p=self._param(padrao))
        elif op in ("em", "nao_em", "igual"):
            if not reais:
                return None
            cond = sql.SQL("{a} = ANY({p})").format(a=attr, p=self._param(reais))
        else:
            raise ErroConsulta(f"“{v.rotulo}” aceita só lista de valores ou busca por texto")
        sub = sql.SQL("(SELECT d.{k} FROM {t} d WHERE {c})").format(
            k=sql.Identifier(v.derivada["chave"]), t=sql.Identifier(*d["tabela"].split(".")), c=cond)
        algum = sql.SQL("(") + sql.SQL(" OR ").join(sql.SQL("coalesce({c} IN {s}, FALSE)").format(c=c, s=sub) for c in cols) + sql.SQL(")")
        return sql.SQL("NOT {c}").format(c=algum) if op in ("nao_em", "nulo") else algum

    def folha(self, v: Var, f: dict, base: tuple = (), joins=None, aliases=None) -> sql.Composable | None:
        if (v.derivada or {}).get("tipo") == "qualquer":
            return self._folha_qualquer(v, f, base, joins, aliases)
        op, vals, com_nulo = self._valores(v, f)
        if op in ("nulo", "nao_nulo"):
            e = self.expr_codigo(v, None, base, joins, aliases)
            return sql.SQL("{e} IS {n}NULL").format(e=e, n=sql.SQL("NOT " if op == "nao_nulo" else ""))
        if op in OPS_TEXTO:
            if not vals or str(vals[0]) == "":
                return None
            alvo = self.expr_rotulo(v, base, joins, aliases)
            if alvo is None:
                alvo = sql.SQL("({e})::text").format(e=self.expr_codigo(v, None, base, joins, aliases))
            t = _escape_like(str(vals[0]))
            padrao = {"contem": f"%{t}%", "comeca": f"{t}%", "termina": f"%{t}", "texto_igual": t}[op]
            return sql.SQL("{a} ILIKE {p} ESCAPE '\\'").format(a=alvo, p=self._param(padrao))
        if op not in ("em", "nao_em", "entre") and op not in OPS_COMPARACAO:
            raise ErroConsulta(f"operação de filtro desconhecida: {op}")
        reais = [x for x in vals if x is not None]
        if not reais and not com_nulo:
            return None
        e = self.expr_codigo(v, None, base, joins, aliases)
        if op == "nao_em":
            partes = []
            if reais:
                partes.append(sql.SQL("({e} IS NULL OR NOT {c})").format(e=e, c=self._em(v, e, reais)))
            if com_nulo:
                partes.append(sql.SQL("{e} IS NOT NULL").format(e=e))
            return sql.SQL("(") + sql.SQL(" AND ").join(partes) + sql.SQL(")")
        cond = (self._em(v, e, reais) if op == "em" else self._cond_simples(e, op, vals if op == "entre" else reais)) if reais else None
        if com_nulo:
            nulo = sql.SQL("{e} IS NULL").format(e=e)
            cond = nulo if cond is None else sql.SQL("({c} OR {n})").format(c=cond, n=nulo)
        # equivalência de partição (ex.: competencia → ano_arquivo): mesma condição na chave de partição
        eq = self.fato.equivalencias.get(v.col) if v.col and not v.passos and not v.faixa and base == () else None
        if eq and op in OPS_PODA and reais and not com_nulo:
            col, op2, vals2 = self._equivalente(eq, op, vals if op == "entre" else reais)
            cond = sql.SQL("{c} AND {x}").format(c=cond, x=self._cond_simples(
                sql.SQL("t0.{c}").format(c=sql.Identifier(col)), op2, vals2))
        return cond

    def _filtro_existe(self, v: Var, f: dict) -> sql.Composable | None:
        """Filtro sobre a tabela do lado 'muitos' (ex.: itens do SP a partir do RD): EXISTS correlacionado."""
        lg = self.cat.ligacoes[v.passos[0]["id"]]
        joins: list = []
        aliases = {("inv",): "e0"}
        sub = Var(**{**v.__dict__, "passos": v.passos[1:], "somente_filtro": False,
                     "rot": {**v.rot, "passos": v.rot["passos"][1:]} if v.rot else None})
        cond = self.folha(sub, f, ("inv",), joins, aliases)
        if cond is None:
            return None
        corr = [sql.SQL("e0.{c} = t0.{c}").format(c=sql.Identifier(c)) for c in lg["colunas"]]
        self.leituras.append((lg["de"], [x for x in self.poda if x[0] in lg["colunas"]]))
        for col, op, vals in self.poda:
            if col in lg["colunas"]:
                corr.append(self._cond_simples(sql.SQL("e0.{c}").format(c=sql.Identifier(col)), op, vals))
        return sql.SQL("EXISTS (SELECT 1 FROM {t} e0 {j} WHERE {corr} AND {c})").format(
            t=sql.Identifier(*lg["de"].split(".")), j=sql.SQL(" ").join(joins), corr=sql.SQL(" AND ").join(corr), c=cond)

    # -------------------------------------------------- métricas
    def metrica(self, item: dict) -> tuple[list[tuple[sql.Composable, str]], callable, bool, str, str]:
        """→ (componentes [(expr agregada, reagregação)], final(nomes_componentes) → expr, aditiva, formato, rótulo)."""
        tipo = item.get("tipo")
        if tipo == "metrica":
            m = next((m for m in self.fato.metricas if m["id"] == item.get("id")), None)
            if m is None:
                raise ErroConsulta(f"métrica desconhecida: {item.get('id')}")
            return self._metrica_pronta(m)
        if tipo == "registros":
            return self._metrica_pronta(self.fato.metricas[0])
        v = self.var(item.get("var"), "valor")
        if tipo not in agregacoes(v):
            raise ErroConsulta(f"“{v.rotulo}” não admite a operação {tipo}")
        e = self.expr_codigo(v)
        esc = sql.SQL(" * {s}").format(s=sql.Literal(Decimal(str(v.escala)))) if v.escala else sql.SQL("")
        moeda = (v.escala is not None) or (v.col or "").startswith("val_")
        rot = item.get("rotulo") or f"{NOMES_AGREG[tipo]} de {v.rotulo}"
        if tipo == "contagem_distinta":
            return [(sql.SQL("count(DISTINCT {e})").format(e=e), "")], lambda c: sql.Identifier(c[0]), False, "inteiro", rot
        if tipo == "mediana":
            return ([(sql.SQL("(percentile_cont(0.5) WITHIN GROUP (ORDER BY ({e})::DOUBLE)){s}").format(e=e, s=esc), "")],
                    lambda c: sql.Identifier(c[0]), False, "moeda" if moeda else "decimal", rot)
        if tipo == "soma":
            return ([(sql.SQL("sum({e})").format(e=e), "sum")],
                    lambda c: sql.SQL("{c}{s}").format(c=sql.Identifier(c[0]), s=esc), True, "moeda" if moeda else "decimal", rot)
        if tipo == "media":
            return ([(sql.SQL("sum({e})").format(e=e), "sum"), (sql.SQL("count({e})").format(e=e), "sum")],
                    lambda c: sql.SQL("({a}::DOUBLE / NULLIF({b}, 0)){s}").format(a=sql.Identifier(c[0]), b=sql.Identifier(c[1]), s=esc),
                    True, "moeda" if moeda else "decimal", rot)
        if tipo in ("minimo", "maximo"):
            f = "min" if tipo == "minimo" else "max"
            fmt = "data" if v.tipo == "date" else ("moeda" if moeda else "decimal")
            return ([(sql.SQL(f + "({e})").format(e=e), f)],
                    lambda c: sql.SQL("{c}{s}").format(c=sql.Identifier(c[0]), s=esc), True, fmt, rot)
        raise ErroConsulta(f"operação desconhecida: {tipo}")

    def _metrica_pronta(self, m: dict):
        t = m["tipo"]
        filtro = sql.SQL("")
        if m.get("condicao"):
            cd = m["condicao"]
            c = self.filtro({"var": cd["var"], "op": cd.get("op", "igual"),
                             "valores": cd["valores"] if "valores" in cd else [cd.get("valor")]})
            filtro = sql.SQL(" FILTER (WHERE {c})").format(c=c)
        if t == "registros":
            return [(sql.SQL("count(*)"), "sum")], lambda c: sql.Identifier(c[0]), True, "inteiro", m["rotulo"]
        if t == "contagem":
            return [(sql.SQL("count(*){f}").format(f=filtro), "sum")], lambda c: sql.Identifier(c[0]), True, "inteiro", m["rotulo"]
        if t == "distintos":
            cols = sql.SQL(", ").join(sql.SQL("t0.{c}").format(c=sql.Identifier(c)) for c in m["colunas"])
            return [(sql.SQL("count(DISTINCT ({c}))").format(c=cols), "")], lambda c: sql.Identifier(c[0]), False, "inteiro", m["rotulo"]
        if t in ("media", "soma"):
            comps, final, adit, fmt, _ = self.metrica({"tipo": t, "var": m["var"]})
            if m.get("condicao"):   # soma só das linhas da condição (ex.: ocupação sem o hospital-dia)
                comps = [(sql.SQL("{e}{f}").format(e=e, f=filtro), r) for e, r in comps]
            return comps, final, adit, m.get("formato", fmt), m["rotulo"]
        if t == "razao":
            num = next(x for x in self.fato.metricas if x["id"] == m["numerador"])
            den = next(x for x in self.fato.metricas if x["id"] == m["denominador"])
            cn, fn, an, _, _ = self._metrica_pronta(num)
            cd, fd, ad, _, _ = self._metrica_pronta(den)
            k = len(cn)
            fator = sql.Literal(Decimal(str(m.get("fator", 1))))
            return (cn + cd, lambda c: sql.SQL("({n})::DOUBLE * {f} / NULLIF({d}, 0)").format(n=fn(c[:k]), d=fd(c[k:]), f=fator),
                    an and ad, "decimal", m["rotulo"])
        raise ErroConsulta(f"tipo de métrica desconhecido: {t}")

    # -------------------------------------------------- montagem
    def compilar(self) -> Compilada:
        s = self.spec
        linhas = s.get("linhas") or []
        colunas = s.get("colunas") or []
        valores = s.get("valores") or [{"tipo": "registros"}]
        if len(linhas) + len(colunas) > 8:
            raise ErroConsulta("use no máximo 8 dimensões")
        if len(valores) > 12:
            raise ErroConsulta("use no máximo 12 valores")

        topo = list(s.get("recorte") or []) + ([s["filtros"]] if s.get("filtros") else [])
        self.preparar_poda(topo)
        conds = [c for c in (self.filtro(f) for f in topo if f) if c is not None]

        dims = []   # (expr código, expr rótulo | None, var, grao)
        for d in linhas + colunas:
            v = self.var(d.get("var"), "dimensao")
            dims.append((self.expr_codigo(v, d.get("grao")), self.expr_rotulo(v), v, d.get("grao")))
        mets = [self.metrica(m) for m in valores]
        aditiva = all(m[2] for m in mets)

        saidas: list[Saida] = []
        sel_dims, nomes_dims, grupos_r, grupos_c = [], [], [], []
        for i, (ec, er, v, _g) in enumerate(dims):
            sel_dims.append(sql.SQL("{e} AS {n}").format(e=ec, n=sql.Identifier(f"d{i}c")))
            nomes = [f"d{i}c"]
            saidas.append(Saida(f"d{i}c", "dim_cod", i))
            if er is not None:
                sel_dims.append(sql.SQL("{e} AS {n}").format(e=er, n=sql.Identifier(f"d{i}r")))
                nomes.append(f"d{i}r")
                saidas.append(Saida(f"d{i}r", "dim_rot", i))
            nomes_dims += nomes
            (grupos_r if i < len(linhas) else grupos_c).extend(nomes)

        comp_sel, comp_nomes = [], []
        for j, (comps, _f, _a, _fmt, _r) in enumerate(mets):
            nomes = []
            for k, (expr, _re) in enumerate(comps):
                n = f"k{j}_{k}"
                comp_sel.append(sql.SQL("{e} AS {n}").format(e=expr, n=sql.Identifier(n)))
                nomes.append(n)
            comp_nomes.append(nomes)
        for j, (_c, _f, _a, fmt, rot) in enumerate(mets):
            saidas.append(Saida(f"m{j}", "valor", j, fmt, rot))

        origem = sql.SQL("FROM {t} t0 {j}").format(t=sql.Identifier(*self.fato.id.split(".")), j=sql.SQL(" ").join(self.joins))
        where = sql.SQL("WHERE {c}").format(c=sql.SQL(" AND ").join(conds)) if conds else sql.SQL("")
        ids = lambda ns: sql.SQL(", ").join(sql.Identifier(n) for n in ns)  # noqa: E731

        # conjuntos de agrupamento: detalhe, totais de linha, de coluna e geral
        conjuntos = [("d", grupos_r + grupos_c)]
        if grupos_r and grupos_c:
            conjuntos += [("tl", grupos_r), ("tc", grupos_c)]
        if grupos_r or grupos_c:
            conjuntos.append(("tg", []))
        else:
            conjuntos = [("tg", [])]

        if aditiva and nomes_dims:
            # 1º estágio paralelo no grão mais fino; totais reagregando o resultado (barato)
            base = sql.SQL("SELECT {d}, {k} {o} {w} GROUP BY {g}").format(
                d=sql.SQL(", ").join(sel_dims), k=sql.SQL(", ").join(comp_sel), o=origem, w=where,
                g=sql.SQL(", ").join(sql.Literal(i + 1) for i in range(len(nomes_dims))))
            reag = []
            for j, (comps, _f, _a, _fmt, _r) in enumerate(mets):
                for k, (_e, re_) in enumerate(comps):
                    reag.append(sql.SQL("{f}({n}) AS {n}").format(f=sql.SQL(re_), n=sql.Identifier(comp_nomes[j][k])))
            tipo_expr = self._tipo_grouping(grupos_r, grupos_c)
            sets = sql.SQL(", ").join(sql.SQL("({c})").format(c=ids(c)) for _t, c in conjuntos)
            agreg = sql.SQL("SELECT {d}, {t} AS tipo, {r} FROM ({b}) b GROUP BY GROUPING SETS ({s})").format(
                d=ids(nomes_dims), t=tipo_expr, r=sql.SQL(", ").join(reag), b=base, s=sets)
        else:
            partes = []
            for t, cs in conjuntos:
                sel = []
                for i, (ec, er, _v, _g) in enumerate(dims):
                    inclui = f"d{i}c" in cs
                    sel.append(sql.SQL("{e} AS {n}").format(e=ec if inclui else sql.SQL("NULL"), n=sql.Identifier(f"d{i}c")))
                    if er is not None:
                        sel.append(sql.SQL("{e} AS {n}").format(e=er if inclui else sql.SQL("NULL"), n=sql.Identifier(f"d{i}r")))
                grp = [str(n + 1) for n in range(len(sel)) if [x for x in nomes_dims][n] in cs] if sel else []
                partes.append(sql.SQL("SELECT {s}{sep}{t} AS tipo, {k} {o} {w} {g}").format(
                    s=sql.SQL(", ").join(sel), sep=sql.SQL(", ") if sel else sql.SQL(""), t=sql.Literal(t),
                    k=sql.SQL(", ").join(comp_sel), o=origem, w=where,
                    g=sql.SQL("GROUP BY " + ", ".join(grp)) if grp else sql.SQL("")))
            agreg = sql.SQL(" UNION ALL ").join(partes)   # parâmetros nomeados: repetidos em cada ramo

        finais = [sql.SQL("({e}){t} AS {n}").format(e=f(comp_nomes[j]), n=sql.Identifier(f"m{j}"),
                                                     t=sql.SQL("::bigint" if fmt == "inteiro" else ""))
                  for j, (_c, f, _a, fmt, _r) in enumerate(mets)]
        ordem = self._ordem(dims, len(mets))
        dims_sel = ids(nomes_dims) + sql.SQL(", ") if nomes_dims else sql.SQL("")
        # as métricas finais (m0, m1...) ficam numa subconsulta própria: a janela que ordena por valor
        # não pode referenciar um apelido definido no mesmo SELECT
        q = sql.SQL("SELECT * FROM (SELECT f.*, count(*) OVER (PARTITION BY tipo) AS _n, "
                    "row_number() OVER (PARTITION BY tipo ORDER BY {o}) AS _rn FROM (SELECT {d}tipo, {m} FROM ({a}) g) f) z "
                    "{lim}").format(
            d=dims_sel, m=sql.SQL(", ").join(finais), o=ordem, a=agreg,
            lim=sql.SQL("") if self.limite is None else sql.SQL("WHERE _rn <= {n} ORDER BY tipo, _rn").format(n=sql.Literal(self.limite)))
        return Compilada(q, self.params, saidas, self.fato.id, len(linhas), len(colunas), self.limite, self.avisos,
                         [(self.fato.id, list(self.poda))] + self.leituras, 1 if aditiva and nomes_dims else len(conjuntos))

    @staticmethod
    def _tipo_grouping(r: list[str], c: list[str]) -> sql.Composable:
        if r and c:
            return sql.SQL("CASE WHEN GROUPING({r}) = 0 AND GROUPING({c}) = 0 THEN 'd' WHEN GROUPING({r}) = 0 THEN 'tl' "
                           "WHEN GROUPING({c}) = 0 THEN 'tc' ELSE 'tg' END").format(r=sql.Identifier(r[0]), c=sql.Identifier(c[0]))
        x = (r or c)[0]
        return sql.SQL("CASE WHEN GROUPING({x}) = 0 THEN 'd' ELSE 'tg' END").format(x=sql.Identifier(x))

    def _ordem(self, dims, n_mets: int) -> sql.Composable:
        o = self.spec.get("ordem") or {}
        partes = []
        if o.get("por") == "valor" and 0 <= int(o.get("indice", 0)) < n_mets:
            partes.append(sql.SQL("{m} {d} NULLS LAST").format(m=sql.Identifier(f"m{int(o.get('indice', 0))}"),
                                                              d=sql.SQL("ASC" if o.get("dir") == "asc" else "DESC")))
        for i in range(len(dims)):
            partes.append(sql.SQL("{c} NULLS LAST").format(c=sql.Identifier(f"d{i}c")))
        return sql.SQL(", ").join(partes) if partes else sql.SQL("1")

    # -------------------------------------------------- registros (drill-through)
    def registros(self, celula: list[dict], limite: int = 500) -> tuple[sql.Composed, dict, list[dict]]:
        """Registros individuais que compõem uma célula: filtros da análise + valor de cada dimensão
        da célula. Devolve as colunas do próprio fato (com a descrição dos códigos)."""
        topo = list(self.spec.get("recorte") or []) + ([self.spec["filtros"]] if self.spec.get("filtros") else [])
        self.preparar_poda(topo)
        conds = [c for c in (self.filtro(f) for f in topo if f) if c is not None]
        for d in celula:
            v = self.var(d.get("var"), "dimensao")
            grao = d.get("grao")
            e = self.expr_codigo(v, grao)
            valor = d.get("valor")
            if valor is None:
                conds.append(sql.SQL("{e} IS NULL").format(e=e))
                continue
            if grao in ("mes", "trimestre", "dia"):
                valor = dt.date.fromisoformat(str(valor)[:10])
            elif grao in ("ano", "mes_do_ano", "dia_semana", "inteiro") or v.faixa:
                valor = int(valor)
            elif grao == "exato":
                valor = Decimal(str(valor))
            else:
                valor = converter(v, valor, escalar=False)
            conds.append(sql.SQL("{e} = {p}").format(e=e, p=self._param(valor)))
        cols, sel = [], []
        proprias = sorted((v for v in self.cat.vars.values() if v.fato == self.fato.id and not v.passos and v.col
                           and not v.faixa and not v.derivada and v.passos == []), key=lambda v: v.ordem)
        for i, v in enumerate(proprias):
            ex = sql.SQL("t0.{c}").format(c=sql.Identifier(v.col))
            if v.escala:
                ex = sql.SQL("{e} * {s}").format(e=ex, s=sql.Literal(Decimal(str(v.escala))))
            sel.append(sql.SQL("{e} AS {n}").format(e=ex, n=sql.Identifier(f"c{i}")))
            info = {"nome": f"c{i}", "rotulo": v.rotulo, "tipo": v.tipo, "origem": v.origem, "rotulo_de": None}
            cols.append(info)
            r = self.expr_rotulo(v)
            if r is not None:
                sel.append(sql.SQL("{e} AS {n}").format(e=r, n=sql.Identifier(f"r{i}")))
                cols.append({"nome": f"r{i}", "rotulo": f"{v.rotulo} (descrição)", "tipo": "text", "origem": "", "rotulo_de": f"c{i}"})
        origem = sql.SQL("FROM {t} t0 {j}").format(t=sql.Identifier(*self.fato.id.split(".")), j=sql.SQL(" ").join(self.joins))
        where = sql.SQL("WHERE {c}").format(c=sql.SQL(" AND ").join(conds)) if conds else sql.SQL("")
        q = sql.SQL("SELECT {s} {o} {w} LIMIT {n}").format(s=sql.SQL(", ").join(sel), o=origem, w=where,
                                                         n=sql.Literal(max(1, min(int(limite), 5000))))
        return q, self.params, cols


NOMES_AGREG = {"soma": "Soma", "media": "Média", "mediana": "Mediana", "minimo": "Mínimo", "maximo": "Máximo",
               "contagem_distinta": "Contagem distinta"}


def compilar(cat: Catalogo, spec: dict, limite_padrao: int = 20000, completo: bool = False) -> Compilada:
    return Compilador(cat, spec, limite_padrao, completo).compilar()


# ------------------------------------------------------------------ estimativa


def estimar(comp: Compilada, cat: Catalogo, fator_ligacao: float = 8.0) -> dict:
    """Linhas que a consulta vai ler (partições ano/UF que restam depois da poda, com as contagens
    do controle do armazém) e duração estimada: linhas_por_segundo de cada fato (leitura simples),
    vezes as passadas (totais de valores não aditivos) e o fator_ligacao quando junta dois fatos."""
    lidas: dict[str, float] = {}
    for fato, poda in comp.leituras:
        for chave, n in cat.particoes.get(fato, {}).items():
            ano, uf = chave.split("/")
            if all(_atende({"ano_arquivo": int(ano), "uf_arquivo": uf}.get(c), op, vals)
                   for c, op, vals in poda if c in ("ano_arquivo", "uf_arquivo")):
                lidas[fato] = lidas.get(fato, 0) + n
    segundos = sum(n / cat.fatos[f].linhas_por_segundo for f, n in lidas.items() if f in cat.fatos)
    segundos *= comp.passadas * (fator_ligacao if len(lidas) > 1 else 1.0)
    return {"linhas_lidas": int(sum(lidas.values())), "segundos": round(segundos, 1), "custo": None}


def _atende(x, op: str, vals: list) -> bool:
    """A partição (valor x da coluna) pode ter linhas que atendem ao filtro?"""
    reais = [v for v in vals if v is not None]
    try:
        if op in ("em", "igual"):
            return x in reais
        if op == "entre":
            lo, hi = (list(vals) + [None, None])[:2]
            return (lo is None or x >= lo) and (hi is None or x <= hi)
        if op == "maior":
            return x > reais[0]
        if op == "maior_igual":
            return x >= reais[0]
        if op == "menor":
            return x < reais[0]
        if op == "menor_igual":
            return x <= reais[0]
    except (TypeError, IndexError):
        return True
    return True
