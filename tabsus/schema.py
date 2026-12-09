# SPDX-License-Identifier: AGPL-3.0-or-later
"""Regras de tipos e nomes das colunas de dados (a partir dos campos do DBF e da configuração)."""
from __future__ import annotations

import re

from .dbf import Campo

UFS = ["AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS", "MT", "PA", "PB", "PE",
       "PI", "PR", "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO"]

_RE_IDENT = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")

# forma de um código da CID-10 sem ponto: letra, dois algarismos e, na subcategoria, um algarismo ou X.
# Fora dela (ex.: 1, 1111, 8N87, A, C79., IV) o código não existe na CID-10: a carga grava como nulo
CID10_FORMA = "[A-Z][0-9]{2}[0-9X]?"
# códigos com a forma certa que não existem na CID-10 (nem nas atualizações da OMS): também gravados como nulo
CID10_INEXISTENTES = ("M986",)


def ident_ok(nome: str) -> str:
    if not _RE_IDENT.match(nome):
        raise ValueError(f"identificador inválido: {nome!r}")
    return nome


def tipo_inteiro(digitos: int) -> str | None:
    if digitos <= 4:
        return "smallint"
    if digitos <= 9:
        return "integer"
    if digitos <= 18:
        return "bigint"
    return None


def campos_excluidos(cfg) -> set[str]:
    """Campos do DBF (minúsculos) que não são importados (tabela.campos_excluidos)."""
    return {c.lower() for c in cfg["tabela"].get("campos_excluidos", [])}


def campo_importado(cfg, nome_dbf: str) -> bool:
    """tabela.campos_incluidos (se definido) é a lista exata; senão, tudo menos campos_excluidos."""
    n = nome_dbf.lower()
    inc = cfg["tabela"].get("campos_incluidos")
    if inc:
        return n in {c.lower() for c in inc}
    return n not in campos_excluidos(cfg)


def coluna(cfg, nome_dbf: str) -> str:
    """Nome da coluna para um campo do DBF (minúsculo, ou tabela.renomear)."""
    n = nome_dbf.lower()
    return {k.lower(): v for k, v in cfg["tabela"].get("renomear", {}).items()}.get(n, n)


def regras_tipos(cfg) -> dict:
    t = cfg["tabela"]
    return {"data": {c.lower() for c in t.get("campos_data", [])},
            "numericos": {c.lower() for c in t.get("campos_numericos", [])},
            "booleanos": {c.lower() for c in t.get("campos_booleanos", [])},
            "tipos": {k.lower(): v for k, v in t.get("tipos", {}).items()},
            "centavos": {c.lower() for c in t.get("campos_centavos", [])},
            "nulo_zero": {c.lower() for c in t.get("campos_nulo_zero", [])}}


def tipo_pg(campo: Campo, regras: dict | None = None, nome: str | None = None) -> str:
    """Tipo lógico da coluna (nomes SQL padrão; armazem.tipo_duckdb dá o tipo no Parquet). Campos C listados em 'numericos' (códigos só com dígitos, de largura fixa
    no DATASUS) viram inteiros pelo nº de dígitos: <=4 smallint, <=9 integer, <=18 bigint; 'booleanos'
    (0/1) viram boolean; 'tipos' força um tipo por coluna. Zeros à esquerda: lpad(col::VARCHAR, n, '0')."""
    regras = regras or {}
    n = nome or campo.nome.lower()
    t = campo.tipo
    if n in regras.get("tipos", {}):
        return regras["tipos"][n]
    if n in regras.get("booleanos", ()):
        return "boolean"
    if t == "D" or (t == "C" and n in regras.get("data", ()) and campo.tamanho == 8):
        return "date"
    campos_numericos = regras.get("numericos", ())
    if t == "C" and n in campos_numericos and tipo_inteiro(campo.tamanho):
        return tipo_inteiro(campo.tamanho)
    if t in ("N", "F"):
        if campo.decimais > 0 or t == "F":
            return "numeric"
        if campo.tamanho <= 4:
            return "smallint"
        if campo.tamanho <= 9:
            return "integer"
        if campo.tamanho <= 18:
            return "bigint"
        return "numeric"
    if t == "L":
        return "boolean"
    return "text"


def faixa(itens) -> dict | None:
    """Resume [(job com ano/mes/uf, linhas)] em intervalo de competências, UFs, arquivos e linhas."""
    if not itens:
        return None
    comps = sorted(f'{j["ano"]:04d}-{int(j["mes"]):02d}' for j, _n in itens)
    return {"de": comps[0], "ate": comps[-1], "competencias": sorted(set(comps)), "arquivos": len(itens),
            "ufs": sorted({j["uf"] for j, _n in itens}), "linhas": sum(n for _j, n in itens)}
