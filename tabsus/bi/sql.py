# SPDX-License-Identifier: AGPL-3.0-or-later
"""Composição segura de SQL para o DuckDB (identificadores, literais e parâmetros compostos com segurança).

    SQL("SELECT {c} FROM {t} WHERE x = {p}").format(c=Identifier("a"), t=Identifier("sih", "rd"), p=Placeholder("p0"))

- SQL: trecho literal de SQL (só texto do programa, nunca do usuário);
- Identifier: nome entre aspas duplas (aspas internas dobradas);
- Literal: valor escrito na consulta (None, bool, int, Decimal, float, date, str, lista);
- Placeholder: parâmetro vinculado ($nome), passado à parte em execute(consulta, params).
"""
from __future__ import annotations

import datetime as dt
import string
from decimal import Decimal


class Composable:
    def as_string(self, _contexto=None) -> str:
        raise NotImplementedError

    def __add__(self, outro: "Composable") -> "Composed":
        if not isinstance(outro, Composable):
            return NotImplemented
        return Composed([self, outro])

    def __str__(self) -> str:
        return self.as_string()

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self.as_string()!r})"


class Composed(Composable):
    def __init__(self, partes):
        self.partes = []
        for p in partes:
            if isinstance(p, Composed):
                self.partes.extend(p.partes)
            elif isinstance(p, Composable):
                self.partes.append(p)
            else:
                raise TypeError(f"esperado Composable, recebido {type(p).__name__}")

    def as_string(self, _contexto=None) -> str:
        return "".join(p.as_string() for p in self.partes)

    def join(self, sep) -> "Composed":
        sep = SQL(sep) if isinstance(sep, str) else sep
        return sep.join(self.partes)


class SQL(Composable):
    _fmt = string.Formatter()

    def __init__(self, texto: str):
        if not isinstance(texto, str):
            raise TypeError("SQL aceita só texto")
        self.texto = texto

    def as_string(self, _contexto=None) -> str:
        return self.texto

    def format(self, *args, **kw) -> Composed:
        partes: list[Composable] = []
        auto = 0
        for literal, campo, espec, conv in self._fmt.parse(self.texto):
            if literal:
                partes.append(SQL(literal))
            if campo is None:
                continue
            if espec or conv:
                raise ValueError("formatação não suportada em SQL.format")
            if campo == "":
                valor = args[auto]
                auto += 1
            elif campo.isdigit():
                valor = args[int(campo)]
            else:
                valor = kw[campo]
            if not isinstance(valor, Composable):
                raise TypeError(f"{campo or auto}: esperado Composable, recebido {type(valor).__name__}")
            partes.append(valor)
        return Composed(partes)

    def join(self, itens) -> Composed:
        partes: list[Composable] = []
        for i, x in enumerate(itens):
            if i:
                partes.append(self)
            partes.append(x)
        return Composed(partes)


class Identifier(Composable):
    def __init__(self, *nomes: str):
        if not nomes:
            raise TypeError("Identifier precisa de ao menos um nome")
        self.nomes = nomes

    def as_string(self, _contexto=None) -> str:
        return ".".join('"' + n.replace('"', '""') + '"' for n in self.nomes)


class Literal(Composable):
    def __init__(self, valor):
        self.valor = valor

    def as_string(self, _contexto=None) -> str:
        return literal(self.valor)


class Placeholder(Composable):
    def __init__(self, nome: str):
        if not nome.isidentifier():
            raise ValueError(f"nome de parâmetro inválido: {nome!r}")
        self.nome = nome

    def as_string(self, _contexto=None) -> str:
        return "$" + self.nome


def literal(v) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, Decimal):
        if not v.is_finite():
            raise ValueError("número não finito")
        return format(v, "f")
    if isinstance(v, float):
        if v != v or v in (float("inf"), float("-inf")):
            raise ValueError("número não finito")
        return repr(v)
    if isinstance(v, dt.datetime):
        return f"TIMESTAMP '{v.isoformat(sep=' ')}'"
    if isinstance(v, dt.date):
        return f"DATE '{v.isoformat()}'"
    if isinstance(v, str):
        return "'" + v.replace("'", "''") + "'"
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(literal(x) for x in v) + "]"
    raise TypeError(f"tipo sem literal SQL: {type(v).__name__}")
