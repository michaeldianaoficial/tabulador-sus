# SPDX-License-Identifier: AGPL-3.0-or-later
"""Descoberta da estrutura do banco e montagem do catálogo de variáveis.

Fluxo de `construir()`:
1. lê a estrutura do armazém: colunas e comentários dos fatos (tabela campo do controle), linhas
   por partição ano/UF e o dicionário das auxiliares (colunas, chaves, tabela de origem das views);
2. propõe ligações fato → domínio a partir do comentário da coluna ("Ver sih_aux.x") e lê as
   ligações declaradas no modelo (ex.: SP → RD);
3. valida cada ligação: tipos compatíveis, chave única no destino e cobertura numa amostra do
   último ano do fato;
   as rejeitadas ficam registradas no diagnóstico e não são usadas;
4. monta as variáveis de cada fato: colunas próprias, atributos dos domínios ligados, faixas,
   colunas do fato ligado (muitos-para-um) e, no sentido inverso, colunas só para filtro (EXISTS).

O resultado é serializado em dados/bi_catalogo.json (a interface abre sem refazer a descoberta).
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import re
import time
from dataclasses import asdict, dataclass, field

from ..armazem import tipo_catalogo
from . import sql
from .conexao import ARQ_CATALOGO, banco, carregar_modelo

log = logging.getLogger("tabsus.bi")

INTEIROS = {"smallint", "integer", "bigint"}
NUMERICOS = INTEIROS | {"numeric", "real", "double precision"}
TEXTOS = {"text", "character", "character varying"}
CLASSES = ["categorica", "geografica", "numerica", "metrica", "data", "temporal", "texto", "identificador"]
NOMES_CLASSES = {"categorica": "Categórica", "geografica": "Geográfica", "numerica": "Numérica",
                 "metrica": "Possível métrica", "data": "Data", "temporal": "Temporal (ano/mês)",
                 "texto": "Texto", "identificador": "Identificador"}

PALAVRAS = {"regiao": "região", "saude": "saúde", "codigo": "código", "numero": "número",
            "descricao": "descrição", "capitulo": "capítulo", "territorio": "território",
            "amazonia": "amazônia", "semiarido": "semiárido", "notificacao": "notificação",
            "condicao": "condição", "atencao": "atenção", "basica": "básica", "restricao": "restrição",
            "classificacao": "classificação", "obstetrico": "obstétrico", "bariatrica": "bariátrica",
            "plastica": "plástica", "pos": "pós", "medico": "médico", "familia": "família",
            "ocupacao": "ocupação", "uf": "UF", "ibge": "IBGE", "cbo": "CBO", "cnes": "CNES",
            "sus": "SUS", "icsap": "ICSAP", "mec": "MEC", "ebserh": "EBSERH", "hu": "HU"}


def humanizar(nome: str) -> str:
    p = [PALAVRAS.get(w, w) for w in nome.split("_") if w]
    s = " ".join(p)
    return s[:1].upper() + s[1:]


def rotulo_de_comentario(com: str | None, col: str) -> str:
    """'Município de residência do paciente (IBGE 6 dígitos). Ver ...' → 'Município de residência do paciente'."""
    if not com:
        return humanizar(col)
    s = re.split(r"\s*\[DBF|\.\s|\.$| Ver sih_aux", com, maxsplit=1)[0].strip()
    m = re.match(r"^(.*?)\s*\(([^)]*)\)$", s)
    if m and m.group(2) not in ("R$",) and len(m.group(1)) >= 4:
        s = m.group(1)
    return s or humanizar(col)


def descricao_de_comentario(com: str | None) -> str:
    s = re.sub(r"\s*\[DBF[^\]]*\]", "", com or "")
    return re.sub(r"\s*Ver sih_aux\.\w+( \([^)]*\))?\.?", "", s).strip()


# ------------------------------------------------------------------ estruturas


@dataclass
class Var:
    id: str
    fato: str
    rotulo: str
    descricao: str
    origem: str                    # tabela.coluna de onde vem o código
    tipo: str                      # tipo do código (nomes SQL padrão: smallint, integer, text...)
    classe: str
    classe_auto: str
    pasta: list[str]
    passos: list[dict]             # junções até a tabela que contém `col`
    col: str | None                # coluna do código (None em faixas)
    rot: dict | None = None        # {"passos": [...], "col": ...}: descrição do código
    faixa: dict | None = None      # {"col", "esquema", "linhas": [[ordem, rotulo, min, max], ...]}
    escala: float | None = None
    somente_filtro: bool = False
    raiz: bool = True              # coluna do próprio fato (sem junção muitos-para-um)
    pai: str | None = None
    mostrar_codigo: bool = True
    dominio: dict | None = None    # {"tabela", "codigo", "rotulo"} para listar valores
    ordem: int = 0
    geo: str | None = None         # "municipio" | "uf_ibge" | "uf_sigla": pode ir para o mapa
    proximo: str | None = None     # próximo nível da hierarquia (detalhar)
    oculta: bool = False           # fora do painel (o motor ainda a usa: métricas, recorte, registros)
    formato_codigo: str | None = None   # "cid" (C50.1) | "zerosN" (zeros à esquerda até N dígitos) | "romano" (V)
    derivada: dict | None = None   # {"grao": ...} | {"tipo": "idade_unidade", ...} | {"tipo": "qualquer", "colunas": [...]}
                                   # | {"tipo": "condicional", "se_col", "se_valores", "senao_codigo", "senao_rotulo"}


@dataclass
class Fato:
    id: str
    rotulo: str
    registro: str
    sistema: str
    linhas: int
    linhas_por_segundo: float
    equivalencias: dict
    pastas: list[str]
    metricas: list[dict]
    particoes: int
    recorte: dict = field(default_factory=dict)   # {"ano": {"col", "valores"}, "uf": {"col", "valores": [{c, r}]}}
    valor_padrao: str | None = None               # métrica mostrada ao escolher o fato (None = registros)
    fonte: str | None = None                      # texto da fonte nas notas (None = DATASUS — <sistema>/SUS)
    rotulo_curto: str | None = None               # nome no seletor de tabelas (o completo fica na dica)
    ocultar_registros: bool = False               # contagem de linhas sem sentido para quem tabula (tabelas agregadas)
    descricao_registro: str | None = None
    no_seletor: bool = True                       # False: só por outro conjunto (SP dentro de "Internações")


@dataclass
class Catalogo:
    gerado_em: str
    fatos: dict[str, Fato]
    vars: dict[str, Var]
    ligacoes: dict[str, dict]
    relacoes: dict[str, dict]      # "esquema.tabela" → {"tipo", "linhas", "comentario", "colunas": {...}}
    particao_raiz: dict[str, str]  # partição → tabela raiz
    reltuples: dict[str, float]
    diagnostico: list[dict] = field(default_factory=list)
    particoes: dict[str, dict[str, int]] = field(default_factory=dict)   # fato → {"ano/UF": linhas}
    duracao_s: float = 0.0

    # -------------------------------------------------- serialização
    def salvar(self) -> None:
        d = asdict(self)
        ARQ_CATALOGO.parent.mkdir(parents=True, exist_ok=True)
        tmp = ARQ_CATALOGO.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, default=str), encoding="utf-8")
        tmp.replace(ARQ_CATALOGO)

    @classmethod
    def carregar(cls) -> "Catalogo | None":
        try:
            d = json.loads(ARQ_CATALOGO.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return None
        d["fatos"] = {k: Fato(**v) for k, v in d["fatos"].items()}
        d["vars"] = {k: Var(**v) for k, v in d["vars"].items()}
        return cls(**d)

    def aplicar_classes(self, manuais: dict[str, str]) -> None:
        for v in self.vars.values():
            v.classe = manuais.get(v.id, v.classe_auto)

    def para_interface(self) -> dict:
        """Árvore compacta para o painel de variáveis."""
        fatos = []
        for f in self.fatos.values():
            vs = [v for v in self.vars.values() if v.fato == f.id and not v.oculta]
            vs.sort(key=lambda v: v.ordem)
            fatos.append({
                "id": f.id, "rotulo": f.rotulo, "registro": f.registro, "sistema": f.sistema,
                "linhas": f.linhas, "particoes": f.particoes, "recorte": f.recorte,
                "metricas": f.metricas, "valor_padrao": f.valor_padrao, "fonte": f.fonte,
                "rotulo_curto": f.rotulo_curto, "ocultar_registros": f.ocultar_registros,
                "descricao_registro": f.descricao_registro, "no_seletor": f.no_seletor,
                "vars": [{
                    "id": v.id, "rotulo": v.rotulo, "descricao": v.descricao, "origem": v.origem,
                    "tipo": v.tipo, "classe": v.classe, "classe_auto": v.classe_auto, "pasta": v.pasta,
                    "pai": v.pai, "somente_filtro": v.somente_filtro, "raiz": v.raiz,
                    "agregacoes": agregacoes(v), "graos": graos(v), "mostrar_codigo": v.mostrar_codigo,
                    "tem_rotulo": bool(v.rot or v.faixa or (v.derivada or {}).get("tipo") == "idade_unidade"),
                    "lista": bool(v.dominio or v.faixa or v.tipo == "boolean" or v.derivada),
                    "escala": v.escala, "geo": v.geo, "proximo": v.proximo,
                    "formato_codigo": v.formato_codigo, "grao_fixo": (v.derivada or {}).get("grao"),
                } for v in vs],
            })
        return {"gerado_em": self.gerado_em, "fatos": fatos, "classes": NOMES_CLASSES,
                "diagnostico": self.diagnostico}


_ROMANOS = [(10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")]


def romano(n: int) -> str:
    out = ""
    for valor, letras in _ROMANOS:
        while n >= valor:
            out, n = out + letras, n - valor
    return out or "0"


def codigo_exibido(v: Var, c) -> str:
    """Código como aparece na tela (o mesmo formato do painel): CID-10 com ponto, zeros à esquerda, romanos."""
    s, f = str(c), v.formato_codigo or ""
    if f == "cid":
        return f"{s[:3]}.{s[3:]}" if len(s) == 4 and re.match(r"^[A-Z]\d", s) else s
    if f.startswith("zeros"):
        return s.zfill(int(f[5:]))
    if f == "romano":
        return re.sub(r"\d+$", lambda m: romano(int(m.group())), s)
    return s


def codigo_digitado(v: Var, x: str, codigos: list) -> object | None:
    """O código guardado correspondente a um código escrito como na tela ("V" → 5; "C50.1" → "C501"), ou None."""
    alvo = x.strip().upper()
    for c in codigos:
        if codigo_exibido(v, c).upper() == alvo:
            return c
    return None


def agregacoes(v: Var) -> list[str]:
    if v.somente_filtro or v.derivada:
        return []
    ag = ["contagem_distinta"]
    numerico = v.tipo in NUMERICOS and not v.faixa and not v.rot
    if numerico or v.tipo == "date":
        ag += ["minimo", "maximo"]
    # somas e médias só sobre colunas do próprio fato: por uma ligação muitos-para-um a mesma linha
    # do destino se repete para cada registro de origem e seria contada várias vezes
    if numerico and v.raiz and v.classe in ("metrica", "numerica"):
        ag = ["soma", "media", "mediana"] + ag
    return ag


def graos(v: Var) -> list[str]:
    if v.derivada:
        return []
    if v.tipo == "date":
        return ["mes", "ano", "trimestre", "mes_do_ano", "dia", "dia_semana"]
    # números com fração (ex.: idade em anos, 0,0833 = 1 mês): agrupar pela parte inteira por padrão
    if v.tipo in ("numeric", "real", "double precision") and not v.escala and not v.rot and not v.faixa:
        return ["inteiro", "exato"]
    return []


def _familia(tipo: str) -> str:
    if tipo in INTEIROS:
        return "int"
    if tipo in TEXTOS:
        return "texto"
    return tipo


def _chave_dominio(rels: dict, tabela: str) -> tuple[str | None, str]:
    r = rels.get(tabela)
    if r is None:
        return None, "tabela não encontrada ou sem permissão"
    pk = r["pk"]
    if not pk and r["base"]:
        pk = [c for c in rels.get(r["base"], {}).get("pk", []) if c in r["colunas"]]
    if len(pk) != 1:
        return None, "sem chave primária de uma coluna"
    return pk[0], ""


def _coluna_rotulo(colunas: dict, chave: str) -> str | None:
    for c in ("descricao", "nome", "faixa"):
        if c in colunas and c != chave:
            return c
    for c, i in colunas.items():
        if c != chave and _familia(i["tipo"]) == "texto":
            return c
    return None


def _recorte(bd, mod: dict, rels: dict, fato: str, contagens: dict) -> dict:
    """Anos (das partições carregadas, sem ler dados) e UFs (do domínio) para o recorte global."""
    cfg = mod.get("geral", {}).get("recorte", {"ano": "ano_arquivo", "uf": "uf_arquivo"})
    cols = rels[fato]["colunas"]
    out: dict = {}
    anos = sorted({int(k.split("/")[0]) for k in contagens.get(fato, {})})
    if cfg.get("ano") in cols and anos:
        out["ano"] = {"col": cfg["ano"], "valores": anos}
    uf = cfg.get("uf")
    m = re.search(r"Ver (sih_aux\.\w+)", (cols.get(uf) or {}).get("comentario") or "")
    if uf in cols and m and m.group(1) in rels:
        dom = rels[m.group(1)]
        chave = (dom["pk"] or ["codigo"])[0]
        rot = _coluna_rotulo(dom["colunas"], chave)
        ibge = sql.Identifier("codigo_ibge") if "codigo_ibge" in dom["colunas"] else sql.SQL("NULL")
        _, linhas = bd.consultar(sql.SQL("SELECT {k}, {r}, {i} FROM {t} ORDER BY 1").format(
            k=sql.Identifier(chave), r=sql.Identifier(rot) if rot else sql.SQL("NULL"), i=ibge,
            t=sql.Identifier(*m.group(1).split("."))))
        out["uf"] = {"col": uf, "valores": [{"c": str(c).strip(), "r": r, "ibge": i} for c, r, i in linhas]}
    return out


# ------------------------------------------------------------------ estrutura


def _relacoes(bd) -> tuple[dict, dict]:
    """Relações no formato do catálogo: fatos (views sobre os Parquet, colunas da tabela campo do
    controle do armazém) e auxiliares (dicionario.json). Devolve (relações, linhas por partição)."""
    rels = json.loads(json.dumps(bd.dicionario["relacoes"]))
    contagens: dict[str, dict[str, int]] = {}
    with bd.arm.conectar() as c:
        por_tabela = bd.arm.contagens(c)
        for t in bd.arm.tabelas(c):
            if not bd.arm.arquivos_parquet(t):
                continue
            q = f"{bd.esquema(t)}.{t}"
            parts = por_tabela.get(t, {})
            contagens[q] = parts
            colunas = {}
            for i, col in enumerate(bd.arm.colunas_fato(c, t), start=1):
                colunas[col["nome"]] = {"tipo": tipo_catalogo(col["tipo"]), "gerada": "v" if col.get("expr") else "",
                                        "comentario": col["comentario"], "num": i, "not_null": False}
            rels[q] = {"tipo": "particionada", "comentario": f"Parquet do armazém ({len(parts)} partições ano/UF)",
                       "linhas": float(sum(parts.values())), "colunas": colunas, "pk": [], "indices": [], "base": None,
                       "particoes": len(parts)}
    # Atenção Primária (SIAPS): tabelas agregadas (tabsus/aps.py)
    from .. import aps
    cont_aps = aps.contagens(bd.arm)
    for t in aps.tabelas_carregadas(bd.arm):
        q = f"{aps.ESQUEMA}.{t.nome}"
        parts = cont_aps.get(q, {})
        contagens[q] = parts
        colunas = {col["nome"]: {"tipo": col["tipo"], "gerada": "", "comentario": col["comentario"], "num": i,
                                 "not_null": False} for i, col in enumerate(aps.colunas_fato(t), start=1)}
        rels[q] = {"tipo": "particionada", "comentario": f"SIAPS: tabela agregada ({len(parts)} ano(s))",
                   "linhas": float(sum(parts.values())), "colunas": colunas, "pk": [], "indices": [], "base": None,
                   "particoes": len(parts)}
    # ocupação de leitos (tabsus/ocupacao.py): tabela agregada por estabelecimento × modalidade × mês
    from .. import ocupacao
    if ocupacao.disponivel(bd.arm):
        q = f"{ocupacao.ESQUEMA}.{ocupacao.NOME}"
        parts = ocupacao.contagens(bd.arm)
        contagens[q] = parts
        colunas = {col["nome"]: {"tipo": col["tipo"], "gerada": "", "comentario": col["comentario"], "num": i,
                                 "not_null": False} for i, col in enumerate(ocupacao.colunas_fato(), start=1)}
        rels[q] = {"tipo": "particionada", "comentario": f"Ocupação de leitos SUS ({len(parts)} ano(s))",
                   "linhas": float(sum(parts.values())), "colunas": colunas, "pk": [], "indices": [], "base": None,
                   "particoes": len(parts)}
    return rels, contagens


def _ultimo_ano(contagens: dict, fato: str) -> int | None:
    anos = [int(k.split("/")[0]) for k in contagens.get(fato, {})]
    return max(anos) if anos else None


def _amostra(fato: str, cols: sql.Composable, ano: int | None, n: int, anocol: str = "ano_arquivo") -> sql.Composable:
    """Amostra fixa (reservatório, repetível) do último ano carregado do fato."""
    w = sql.SQL("WHERE {a} = {v}").format(a=sql.Identifier(anocol), v=sql.Literal(ano)) if ano else sql.SQL("")
    return sql.SQL("(SELECT {c} FROM {f} {w} USING SAMPLE reservoir({n} ROWS) REPEATABLE (42))").format(
        c=cols, f=sql.Identifier(*fato.split(".")), w=w, n=sql.Literal(int(n)))


# ------------------------------------------------------------------ construção


def construir(cfg: dict, manuais: dict[str, str] | None = None) -> Catalogo:
    t0 = time.time()
    mod = carregar_modelo()
    g = mod["geral"]
    bd0 = banco(cfg)
    from .. import aps
    mod_aps = aps.modelo_bi(bd0.arm)   # fatos da Atenção Primária: modelo gerado das especificações das tabelas
    mod.setdefault("fatos", {}).update(mod_aps["fatos"])
    mod.setdefault("metricas", []).extend(mod_aps["metricas"])
    mod.setdefault("derivadas", []).extend(mod_aps["derivadas"])
    if mod_aps["fatos"] and aps.ESQUEMA not in g["esquemas_fatos"]:
        g["esquemas_fatos"] = [*g["esquemas_fatos"], aps.ESQUEMA]
    from .. import ocupacao
    ocup = ocupacao.modelo_bi(bd0.arm)
    mod["fatos"].update(ocup["fatos"])
    mod["metricas"].extend(ocup["metricas"])
    mod["derivadas"].extend(ocup["derivadas"])
    diag: list[dict] = []
    bd = banco(cfg)
    bd.preparar()
    rels, contagens = _relacoes(bd)
    anocol = g.get("recorte", {}).get("ano", "ano_arquivo")
    n_amostra = int(g.get("amostra_linhas", 200_000))

    def um(q):
        return bd.consultar(q)[1][0]

    fatos_ids = [q for q, r in rels.items() if q.split(".")[0] in g["esquemas_fatos"]
                 and q not in g.get("ocultar", []) and r["tipo"] in ("tabela", "particionada", "materializada")]
    # 1) ligações candidatas pelo comentário + validação de tipo/chave
    relacoes: dict[tuple[str, str], dict] = {}
    padrao = re.compile(g["padrao_ligacao"])
    for f in fatos_ids:
        for col, info in rels[f]["colunas"].items():
            m = padrao.search(info["comentario"] or "")
            if not m:
                continue
            destino = m.group(1)
            chave, erro = _chave_dominio(rels, destino)
            item = {"fato": f, "coluna": col, "destino": destino, "chave": chave}
            if chave and _familia(rels[destino]["colunas"][chave]["tipo"]) != _familia(info["tipo"]):
                erro = f"tipos incompatíveis ({info['tipo']} × {rels[destino]['colunas'][chave]['tipo']})"
            if erro:
                diag.append({"tipo": "ligação rejeitada", "objeto": f"{f}.{col} → {destino}", "detalhe": erro})
                continue
            relacoes[(f, col)] = item

    # chave única nos destinos que são views (tabelas já têm PK)
    for item in relacoes.values():
        d = rels[item["destino"]]
        if d["tipo"] == "view":
            dup = um(sql.SQL("SELECT count(*) - count(DISTINCT {k}) FROM {t}").format(
                k=sql.Identifier(item["chave"]), t=sql.Identifier(*item["destino"].split("."))))[0]
            if dup:
                item["erro"] = f"chave {item['chave']} repetida {dup} vez(es) na view"

    # 2) cobertura numa amostra do último ano de cada fato (uma leitura por fato)
    for f in fatos_ids:
        itens = [i for (ff, _), i in relacoes.items() if ff == f and "erro" not in i]
        if not itens:
            continue
        exprs = []
        for i in itens:
            exprs.append(sql.SQL("count({c})").format(c=sql.Identifier(i["coluna"])))
            exprs.append(sql.SQL("count(*) FILTER (WHERE {c} IS NOT NULL AND NOT EXISTS "
                                 "(SELECT 1 FROM {t} d WHERE d.{k} = s.{c}))").format(
                c=sql.Identifier(i["coluna"]), t=sql.Identifier(*i["destino"].split(".")), k=sql.Identifier(i["chave"])))
        cols = sql.SQL(", ").join(sql.Identifier(i["coluna"]) for i in itens)
        res = um(sql.SQL("SELECT count(*), {e} FROM {a} s").format(
            a=_amostra(f, cols, _ultimo_ano(contagens, f), n_amostra, anocol), e=sql.SQL(", ").join(exprs)))
        amostra = res[0]
        for n, i in enumerate(itens):
            com_valor, faltando = res[1 + 2 * n], res[2 + 2 * n]
            cob = 1.0 if not com_valor else 1 - faltando / com_valor
            i["cobertura"] = round(cob, 5)
            i["amostra"] = amostra
            # coluna quase sempre vazia (ex.: diagsec9, truncado na origem): poucos códigos não bastam para
            # recusar a ligação; os que não tiverem descrição aparecem só com o código
            if com_valor < g.get("cobertura_codigos_minimos", 30):
                continue
            if cob < g.get("cobertura_minima", 0.95):
                i["erro"] = f"cobertura {cob:.1%} na amostra ({faltando} de {com_valor} códigos sem descrição)"
    for i in relacoes.values():
        if "erro" in i:
            diag.append({"tipo": "ligação rejeitada", "objeto": f"{i['fato']}.{i['coluna']} → {i['destino']}",
                         "detalhe": i["erro"]})
        else:
            diag.append({"tipo": "ligação validada", "objeto": f"{i['fato']}.{i['coluna']} → {i['destino']}.{i['chave']}",
                         "detalhe": f"cobertura {i.get('cobertura', 1):.2%} (amostra de {i.get('amostra', 0):,} linhas)".replace(",", ".")})
    relacoes = {k: v for k, v in relacoes.items() if "erro" not in v}

    # 3) ligações entre fatos declaradas no modelo: exatamente 1 correspondente no destino (amostra)
    ligacoes = {}
    for lg in mod.get("ligacoes", []):
        de, para, cols = lg["de"], lg["para"], lg["colunas"]
        if de not in fatos_ids or para not in fatos_ids or any(c not in rels[de]["colunas"] or c not in rels[para]["colunas"] for c in cols):
            diag.append({"tipo": "ligação rejeitada", "objeto": f"{de} → {para}", "detalhe": "tabela ou coluna inexistente"})
            continue
        ano = _ultimo_ano(contagens, de)
        idc = sql.SQL(", ").join(sql.Identifier(c) for c in cols)
        cond = sql.SQL(" AND ").join(sql.SQL("r.{c} = s.{c}").format(c=sql.Identifier(c)) for c in cols)
        filtro_para = sql.SQL("WHERE {a} = {v}").format(a=sql.Identifier(anocol), v=sql.Literal(ano)) if ano and anocol in cols else sql.SQL("")
        n, ruins = um(sql.SQL("SELECT count(*), count(*) FILTER (WHERE coalesce(n, 0) <> 1) FROM {s} s "
                              "LEFT JOIN (SELECT {c}, count(*) AS n FROM {p} {w} GROUP BY ALL) r ON {cond}").format(
            s=_amostra(de, idc, ano, n_amostra // 10, anocol), c=idc, p=sql.Identifier(*para.split(".")), w=filtro_para, cond=cond))
        if ruins:
            diag.append({"tipo": "ligação rejeitada", "objeto": f"{de} → {para}",
                         "detalhe": f"{ruins} de {n} registros da amostra sem exatamente 1 correspondente"})
            continue
        diag.append({"tipo": "ligação validada", "objeto": f"{de} → {para} ({', '.join(cols)})",
                     "detalhe": f"muitos-para-um: cada um dos {n:,} registros da amostra tem exatamente 1 correspondente".replace(",", ".")})
        ligacoes[lg["id"]] = dict(lg)

    # 4) equivalências de partição (validadas numa amostra)
    equivalencias: dict[str, dict] = {}
    for f in fatos_ids:
        eq = mod.get("fatos", {}).get(f, {}).get("equivalencias", {})
        ok = {}
        for col, alvo in eq.items():
            info = rels[f]["colunas"].get(col)
            if not info or alvo not in rels[f]["colunas"]:
                continue
            conv = "ano" if info["tipo"] == "date" else "igual"
            expr = sql.SQL("extract(year FROM {c})::int" if conv == "ano" else "{c}").format(c=sql.Identifier(col))
            n, dif = um(sql.SQL("SELECT count(*), count(*) FILTER (WHERE {e} IS DISTINCT FROM {a}) FROM {s} s").format(
                e=expr, a=sql.Identifier(alvo),
                s=_amostra(f, sql.SQL(", ").join([sql.Identifier(col), sql.Identifier(alvo)]), None, n_amostra, anocol)))
            if dif:
                diag.append({"tipo": "equivalência rejeitada", "objeto": f"{f}.{col} ≡ {alvo}", "detalhe": f"{dif} de {n} diferem"})
            else:
                ok[col] = {"alvo": alvo, "conversao": conv}
                diag.append({"tipo": "equivalência validada", "objeto": f"{f}.{col} ≡ {alvo}",
                             "detalhe": f"iguais em {n:,} linhas da amostra; filtros em {col} também podam partições".replace(",", ".")})
        equivalencias[f] = ok

    # 5) faixas
    faixas: dict[tuple[str, str], list[dict]] = {}
    for fx in mod.get("faixas", []):
        t = fx["tabela"]
        if t not in rels or fx["fato"] not in rels or fx["coluna"] not in rels[fx["fato"]]["colunas"]:
            continue
        _, linhas = bd.consultar(sql.SQL("SELECT {e}, {o}, {r}, {mi}, {ma} FROM {t} ORDER BY 1, 2").format(
            e=sql.Identifier(fx["esquema_col"]), o=sql.Identifier(fx["ordem_col"]), r=sql.Identifier(fx["rotulo_col"]),
            mi=sql.Identifier(fx["min_col"]), ma=sql.Identifier(fx["max_col"]), t=sql.Identifier(*t.split("."))))
        esq: dict[str, list] = {}
        for e, o, r, mi, ma in linhas:
            esq.setdefault(e, []).append([o, r, None if mi is None else float(mi), None if ma is None else float(ma)])
        for e, lins in esq.items():
            erro = _validar_faixas(lins)
            if erro:
                diag.append({"tipo": "faixa rejeitada", "objeto": f"{t} ({e})", "detalhe": erro})
                continue
            faixas.setdefault((fx["fato"], fx["coluna"]), []).append({"esquema": e, "linhas": lins, "rotulo": fx["rotulo"]})

    # 6) valores do recorte (guardados no catálogo)
    recortes = {f: _recorte(bd, mod, rels, f, contagens) for f in fatos_ids}

    # 7) variáveis
    cat = Catalogo(gerado_em=dt.datetime.now().astimezone().isoformat(timespec="seconds"), fatos={}, vars={},
                   ligacoes=ligacoes, relacoes=rels, particao_raiz={}, reltuples={}, diagnostico=diag,
                   particoes={f: contagens.get(f, {}) for f in fatos_ids})
    montador = _Montador(mod, rels, relacoes, faixas, cat)
    for f in fatos_ids:
        fm = mod.get("fatos", {}).get(f, {})
        cat.fatos[f] = Fato(id=f, rotulo=fm.get("rotulo", f), registro=fm.get("registro", "Registros"),
                            sistema=fm.get("sistema", f.split(".")[0].upper()), linhas=int(rels[f]["linhas"]),
                            linhas_por_segundo=float(fm.get("linhas_por_segundo", 3e8)),
                            equivalencias=equivalencias.get(f, {}), pastas=list(fm.get("pastas", {})),
                            metricas=[], particoes=rels[f]["particoes"], recorte=recortes.get(f, {}),
                            valor_padrao=fm.get("valor_padrao"), fonte=fm.get("fonte"),
                            rotulo_curto=fm.get("rotulo_curto"), ocultar_registros=bool(fm.get("ocultar_registros")),
                            descricao_registro=fm.get("descricao_registro"),
                            no_seletor=fm.get("no_seletor", True))
        montador.fato(f)
    for f in cat.fatos.values():
        f.metricas = _metricas(mod, f, cat)
        if f.valor_padrao and not any(m["id"] == f.valor_padrao for m in f.metricas):
            f.valor_padrao = None
    _unificar(cat)
    _mapas_e_hierarquias(mod, rels, cat)
    _ordenar_pastas(g.get("ordem_pastas", []), cat)
    cat.aplicar_classes(manuais or {})
    cat.duracao_s = round(time.time() - t0, 1)
    cat.salvar()
    log.info("catálogo: %d fatos, %d variáveis, %d ligações validadas em %.1fs", len(cat.fatos), len(cat.vars),
             len(relacoes) + len(ligacoes), cat.duracao_s)
    return cat


def _mapas_e_hierarquias(mod: dict, rels: dict, cat: Catalogo) -> None:
    mp = mod.get("mapa", {})
    munic, uf_sigla = set(mp.get("municipio", [])), set(mp.get("uf_sigla", []))
    uf_attr = set(mp.get("uf_ibge_atributos", []))
    uf_sigla_attr = set(mp.get("uf_sigla_atributos", []))
    agrupamentos = set(mp.get("agrupamentos", []))
    for v in cat.vars.values():
        d = v.dominio or {}
        chave = (rels.get(d.get("tabela"), {}).get("pk") or ["codigo"])[0] if d else None
        if d.get("tabela") in munic:
            # views (munic_mov_municipios) herdam a chave da tabela base
            if d["codigo"] in (chave, "codigo"):
                v.geo = "municipio"
            elif d["codigo"] in uf_attr:
                v.geo = "uf_ibge"
            elif d["codigo"] in uf_sigla_attr:
                v.geo = "uf_sigla"
            elif d["codigo"] in agrupamentos:
                # agrupamento de municípios (região de saúde, macrorregião, microrregião...): no mapa,
                # cada município recebe o valor do seu grupo; nos fluxos, o grupo fica no centro dos seus municípios
                v.geo = "grupo_municipio"
        elif d.get("tabela") in uf_sigla and d["codigo"] == chave:
            v.geo = "uf_sigla"
    for f in cat.fatos.values():
        prefixos = [""] + [f"@{lg['id']}/" for lg in cat.ligacoes.values() if lg["de"] == f.id]
        for h in mod.get("hierarquias", []):
            for pre in prefixos:
                ids = [f"{f.id}:{pre}{n}" for n in h["niveis"]]
                ids = [i for i in ids if i in cat.vars]
                for a, b in zip(ids, ids[1:]):
                    if cat.vars[a].proximo is None:
                        cat.vars[a].proximo = b


def _ordenar_pastas(ordem: list[str], cat: Catalogo) -> None:
    """Mesma sequência de pastas em todos os fatos (as que não estão na lista vão para o fim, na ordem atual)."""
    pos = {p: i for i, p in enumerate(ordem)}
    vs = sorted(cat.vars.values(), key=lambda v: (v.fato, pos.get(v.pasta[0] if v.pasta else "", len(pos)), v.ordem))
    for i, v in enumerate(vs, start=1):
        v.ordem = i


def _validar_faixas(linhas: list) -> str:
    ant = None
    for _o, r, mi, ma in linhas:
        if mi is None:
            continue
        if ma is not None and ma <= mi:
            return f"faixa {r}: máximo ≤ mínimo"
        if ant is not None and mi != ant:
            return f"faixa {r} não começa onde a anterior termina ({ant} ≠ {mi})"
        ant = ma
    return ""


def _unificar(cat: Catalogo) -> None:
    """Ligação com `unificar`: as métricas do conjunto de itens (SP) entram no conjunto principal (RD), com o
    prefixo "item:" no id e o grão anotado; o motor troca de tabela quando só elas são pedidas."""
    for lg in cat.ligacoes.values():
        if not lg.get("unificar") or lg["de"] not in cat.fatos or lg["para"] not in cat.fatos:
            continue
        itens, princ = cat.fatos[lg["de"]], cat.fatos[lg["para"]]
        for m in itens.metricas:
            if m["tipo"] == "distintos":   # AIH distintas = a quantidade de AIHs do próprio RD
                continue
            princ.metricas.append({**m, "id": f"item:{m['id']}", "grao": lg["id"], "grupo": lg.get("inversa", itens.registro),
                                   "rotulo": m["rotulo"] if m["tipo"] != "registros" else f"Quantidade de {itens.registro.lower()}"})


def _metricas(mod: dict, f: Fato, cat: Catalogo) -> list[dict]:
    desc = mod.get("fatos", {}).get(f.id, {}).get("descricao_registro", f"Número de registros ({f.registro.lower()}).")
    ms = [{"id": "registros", "rotulo": f.registro, "tipo": "registros", "formato": "inteiro", "descricao": desc}]
    for lg in cat.ligacoes.values():
        if lg["de"] == f.id and lg["para"] in cat.fatos:
            ms.append({"id": f"distintos_{lg['id']}", "rotulo": f"{cat.fatos[lg['para']].registro} distintas",
                       "tipo": "distintos", "colunas": lg["colunas"], "formato": "inteiro"})
    for m in mod.get("metricas", []):
        if m["fato"] != f.id:
            continue
        m = dict(m)
        if m.get("var"):
            m["var"] = f"{f.id}:{m['var']}"
            if m["var"] not in cat.vars:
                continue
        if m.get("condicao"):
            m["condicao"] = dict(m["condicao"], var=f"{f.id}:{m['condicao']['var']}")
            if m["condicao"]["var"] not in cat.vars:
                continue
        m["formato"] = "decimal" if m["tipo"] in ("razao", "media") else "inteiro"
        v = cat.vars.get(m.get("var", ""))
        if m.get("var", "").split(":")[-1].startswith("val_") or (v is not None and v.escala):
            m["formato"] = "moeda"
        ms.append(m)
    return ms


class _Montador:
    def __init__(self, mod, rels, relacoes, faixas, cat: Catalogo):
        self.mod, self.rels, self.relacoes, self.faixas, self.cat = mod, rels, relacoes, faixas, cat
        self.regras = [(re.compile(r["padrao"]), r["classe"]) for r in mod.get("classes", [])]
        self.geo = set(mod.get("geograficas", {}).get("tabelas", []))
        self.rot_attr = mod.get("rotulos_atributos", {})
        # pares código → descrição fora do padrão <x>_codigo/<x>_descricao (ex.: CNES: tp_unidade e ds_tipo_unidade)
        self.pares = mod.get("pares_atributos", {})
        self.ocultar_attr = set(mod.get("ocultar_atributos", {}).get("colunas", []))
        # colunas de uma auxiliar fora do painel (views herdam da tabela base)
        self.ocultar_tab = {t: set(cs) for t, cs in mod.get("ocultar_atributos", {}).get("por_tabela", {}).items()}
        # ordem dos atributos de uma auxiliar (ex.: CID-10 do capítulo à categoria)
        self.ordem_attr = mod.get("ordem_atributos", {})
        self.formatos = mod.get("formato_codigo", {})
        self.sem_codigo = set(mod.get("codigo_na_frente", {}).get("exceto", []))
        self.ordem = 0

    def _add(self, v: Var) -> None:
        self.ordem += 1
        v.ordem = self.ordem
        self.cat.vars[v.id] = v

    @staticmethod
    def _cod(passos: list[dict]) -> str:
        return "".join({"rel": p.get("col", ""), "edge": "@" + p.get("id", ""), "inv": "!" + p.get("id", "")}[p["t"]] + "/"
                       for p in passos)

    def _classe(self, col: str, tipo: str, rel: dict | None) -> str:
        if rel:
            return "geografica" if rel["destino"] in self.geo else "categorica"
        if tipo == "date":
            return "data"
        if tipo == "boolean":
            return "categorica"
        for rx, cl in self.regras:
            if rx.search(col):
                return cl
        if tipo in NUMERICOS:
            return "numerica"
        return "texto"

    def _formato(self, tabela: str, col: str) -> str | None:
        base = self.rels.get(tabela, {}).get("base") or tabela
        return self.formatos.get(f"{base}.{col}") or self.formatos.get(f"{tabela}.{col}")

    def _derivada(self, fato: str, d: dict, passos: list[dict], pasta: list[str], somente_filtro: bool, raiz: bool) -> Var:
        vid = f"{fato}:{self._cod(passos)}{d['id']}"
        cols = self.rels[d["_tabela"]]["colunas"]
        comum = dict(id=vid, fato=fato, rotulo=d["rotulo"], descricao=d.get("descricao", ""), classe="categorica",
                     classe_auto="categorica", pasta=pasta, passos=passos, somente_filtro=somente_filtro, raiz=raiz)
        if "grao" in d:
            return Var(**comum, origem=f"{d['_tabela']}.{d['base']}", tipo="date" if d["grao"] == "mes" else "integer",
                       col=d["base"], derivada={"grao": d["grao"]}, mostrar_codigo=False)
        if d.get("tipo") == "idade_unidade":
            dv = {k: d[k] for k in ("idade", "unidade", "anos") if k in d}
            return Var(**comum, origem=f"{d['_tabela']}.{d.get('idade') or d.get('anos')}", tipo="integer", col=None,
                       derivada={"tipo": "idade_unidade", **dv}, mostrar_codigo=False)
        if d.get("tipo") == "qualquer":
            dom = d["dominio"]
            dcols = self.rels[dom]["colunas"]
            chave = (self.rels[dom].get("pk") or ["codigo"])[0]
            rc = _coluna_rotulo(dcols, chave)
            comum["somente_filtro"] = True
            return Var(**comum, origem=f"{d['_tabela']}.{d['colunas'][0]}", tipo=cols[d["colunas"][0]]["tipo"], col=None,
                       derivada={"tipo": "qualquer", "colunas": d["colunas"], "chave": chave},
                       dominio={"tabela": dom, "codigo": chave, "rotulo": rc, "validos": d.get("validos")},
                       formato_codigo=self._formato(dom, chave))
        raise ValueError(f"derivada desconhecida: {d}")

    def fato(self, f: str) -> None:
        self.tabela(f, f, [], [], somente_filtro=False, pular=set())
        for lg in self.cat.ligacoes.values():
            if lg["de"] == f:      # muitos-para-um: colunas do destino como dimensões/filtros
                self.tabela(f, lg["para"], [{"t": "edge", "id": lg["id"]}], [] if lg.get("mesclar_pastas") else [lg["rotulo"]],
                            False, set(lg["colunas"]))
            if lg["para"] == f:    # um-para-muitos: só filtro ("existe item que...")
                # pastas do próprio item (no SP, "Item da AIH"), sem um nível a mais só para agrupar
                self.tabela(f, lg["de"], [{"t": "inv", "id": lg["id"]}], [] if lg.get("inversa") else [lg["de"] + " — só filtro"],
                            True, set(lg["colunas"]) | set(lg.get("inversa_sem", [])))

    def tabela(self, fato: str, tabela: str, passos: list[dict], pasta0: list[str], somente_filtro: bool, pular: set) -> None:
        fm = self.mod.get("fatos", {}).get(tabela, {})
        ocultas = set(fm.get("ocultar", []))
        esconder, promover, filhos = set(fm.get("esconder", [])), set(fm.get("promover", [])), fm.get("filhos", {})
        derivadas = {d["id"]: dict(d, _tabela=tabela) for d in self.mod.get("derivadas", []) if d["fato"] == tabela}
        rotulos = fm.get("rotulos", {})
        pastas = fm.get("pastas", {})
        pasta_de = {c: p for p, cs in pastas.items() for c in cs}
        ordem_col = {c: i for i, c in enumerate(c for cs in pastas.values() for c in cs)}
        cols = self.rels[tabela]["colunas"]
        condicionais = fm.get("condicionais", {})
        elevar = set(fm.get("elevar", []))
        nomes = sorted([c for c in cols if c not in ocultas and c not in pular] + list(derivadas),
                       key=lambda c: (list(pastas).index(pasta_de[c]) if c in pasta_de else 999,
                                      ordem_col.get(c, 10_000 + (cols[c]["num"] if c in cols else 0))))
        raiz = not any(p["t"] == "edge" for p in passos)
        ids_col: dict[str, str] = {}
        for col in nomes:
            if col in derivadas:
                dv = self._derivada(fato, derivadas[col], passos, pasta0 + [pasta_de.get(col, "Outros")], somente_filtro, raiz)
                self._add(dv)
                if (dv.derivada or {}).get("tipo") == "qualquer":
                    # subitens (capítulo, grupo...): algum dos códigos tem o atributo
                    self.atributos(dv, passos, dv.dominio["tabela"], {dv.dominio["codigo"], dv.dominio["rotulo"] or ""},
                                   qualquer=dv.derivada)
                continue
            info = cols[col]
            rel = self.relacoes.get((tabela, col))
            vid = f"{fato}:{self._cod(passos)}{col}"
            classe = self._classe(col, info["tipo"], rel)
            v = Var(id=vid, fato=fato, rotulo=rotulos.get(col) or rotulo_de_comentario(info["comentario"], col),
                    descricao=descricao_de_comentario(info["comentario"]), origem=f"{tabela}.{col}", tipo=info["tipo"],
                    classe=classe, classe_auto=classe, pasta=pasta0 + [pasta_de.get(col, "Outros")], passos=passos, col=col,
                    escala=fm.get("escalas", {}).get(col), somente_filtro=somente_filtro, raiz=raiz,
                    oculta=col in esconder or col in promover)
            ids_col[col] = vid
            if col in filhos and filhos[col] in ids_col:
                v.pai = ids_col[filhos[col]]
            if rel:
                dcols = self.rels[rel["destino"]]["colunas"]
                rc = _coluna_rotulo(dcols, rel["chave"])
                passo = {"t": "rel", "col": col, "tabela": rel["destino"], "chave": rel["chave"]}
                if rc:
                    v.rot = {"passos": passos + [passo], "col": rc}
                v.dominio = {"tabela": rel["destino"], "codigo": rel["chave"], "rotulo": rc}
                # código na frente do texto ("C50.1 - Neoplasia..."), salvo domínios de códigos sintéticos
                v.mostrar_codigo = col not in self.sem_codigo and bool(rc)
                v.formato_codigo = self._formato(rel["destino"], rel["chave"])
            elif info["tipo"] == "boolean":
                v.mostrar_codigo = False
            if col in condicionais:
                c = condicionais[col]
                v.derivada = {"tipo": "condicional", "se_col": c["se"], "se_valores": c["valores"],
                              "senao_codigo": c["codigo"], "senao_rotulo": c["rotulo"]}
            self._add(v)
            if rel:
                self.atributos(v, passos + [passo], rel["destino"], {rel["chave"], v.rot["col"] if v.rot else ""},
                               esconder=col in esconder, promover=col in promover, elevar=col in elevar)
            for fx in self.faixas.get((tabela, col), []):
                self._add(Var(id=f"{vid}~{fx['esquema']}", fato=fato, rotulo=f"{fx['rotulo']} ({fx['esquema']})",
                              descricao=f"Faixas de {v.rotulo.lower()} ({fx['esquema']}); intervalos fechados à esquerda.",
                              origem=f"{tabela}.{col}", tipo="smallint", classe="categorica", classe_auto="categorica",
                              pasta=v.pasta, passos=passos, col=None, faixa={"col": col, **fx}, somente_filtro=somente_filtro,
                              raiz=raiz, pai=vid, mostrar_codigo=False, oculta=col in esconder))

    def atributos(self, pai: Var, passos: list[dict], tabela: str, usados: set, esconder: bool = False,
                  promover: bool = False, elevar: bool = False, qualquer: dict | None = None) -> None:
        """Colunas da auxiliar como variáveis filhas de `pai`. promover: pai fora do painel e atributos soltos na
        pasta; elevar: pai no painel e atributos soltos na pasta (um nível acima); qualquer: filtros do tipo
        "algum dos códigos (de várias colunas) tem este atributo"."""
        cols = self.rels[tabela]["colunas"]
        base = (self.rels.get(tabela, {}).get("base") or tabela).split(".")[-1]
        ocultas = self.ocultar_tab.get(base, set()) | self.ocultar_tab.get(tabela.split(".")[-1], set())
        livres = [c for c in cols if c not in usados and c not in self.ocultar_attr and c not in ocultas]
        ordem = self.ordem_attr.get(base) or self.ordem_attr.get(tabela.split(".")[-1]) or []
        if ordem:
            livres.sort(key=lambda c: ordem.index(c) if c in ordem else len(ordem))
        consumidos: set[str] = set()
        geo = tabela in self.geo
        for c in livres:
            if c in consumidos:
                continue
            m = re.match(r"^(.*)_(codigo|numero)$", c)
            rot_col, prefixo = None, c
            par = self.pares.get(c)
            if par and par in cols and par not in usados:
                rot_col = par
            elif m:
                prefixo = m.group(1)
                for cand in (f"{prefixo}_nome", f"{prefixo}_descricao", prefixo):
                    if cand in cols and cand not in usados and cand != c:
                        rot_col = cand
                        break
            if rot_col:
                consumidos.add(rot_col)
            info = cols[c]
            tipo = info["tipo"]
            if tipo == "boolean" or _familia(tipo) in ("texto", "int"):
                classe = "geografica" if geo and (prefixo.startswith(("uf", "regiao", "macrorregiao", "microrregiao", "mesorregiao"))) else "categorica"
            else:
                classe = "numerica" if tipo in NUMERICOS else ("data" if tipo == "date" else "texto")
            curta = tabela.split(".")[-1]   # rótulo específico da tabela ("diag_princ_cid10.grupo") vence o geral
            rotulo = (self.rot_attr.get(f"{curta}.{prefixo}") or self.rot_attr.get(f"{base}.{prefixo}")
                      or self.rot_attr.get(prefixo) or self.rot_attr.get(c) or humanizar(prefixo))
            vid = f"{pai.id}/{c}"
            v = Var(id=vid, fato=pai.fato, rotulo=rotulo,
                    descricao=descricao_de_comentario(info["comentario"]) or f"{rotulo} de {pai.rotulo.lower()} ({tabela}).",
                    origem=f"{tabela}.{c}", tipo=tipo, classe=classe, classe_auto=classe, pasta=pai.pasta, passos=passos, col=c,
                    rot={"passos": passos, "col": rot_col} if rot_col else None, somente_filtro=pai.somente_filtro,
                    raiz=False, pai=None if (promover or elevar) else pai.id,
                    mostrar_codigo=bool((m or par) and rot_col) and prefixo not in self.sem_codigo,
                    dominio={"tabela": tabela, "codigo": c, "rotulo": rot_col}, oculta=esconder,
                    formato_codigo=self._formato(tabela, c))
            if tipo == "boolean":
                v.dominio = None
            if qualquer:
                v.derivada = {**qualquer, "atributo": c}
                v.col, v.rot, v.somente_filtro = None, None, True
                v.descricao = f"{rotulo} de algum dos códigos de {pai.rotulo.lower()}. Só filtro."
                if tipo == "boolean":
                    continue
                v.dominio = {"tabela": tabela, "codigo": c, "rotulo": rot_col}
            self._add(v)
