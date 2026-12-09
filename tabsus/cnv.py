# SPDX-License-Identifier: AGPL-3.0-or-later
"""Leitor de arquivos de conversão (.CNV) do TabWin.

Formato (bytes em Latin-1/CP850):
    linha 1:  [N] <qtd_categorias> <tamanho_codigo> [L]
    demais:   [pai] <seq>  <descrição (50 col, ou 100 no formato "N")> <códigos>

<códigos> é uma lista separada por vírgulas de valores ou intervalos "a-b"
(comparação lexicográfica sobre os primeiros <tamanho_codigo> caracteres do
campo, completados com espaços). "-zz" significa "do menor até zz"; um item
vazio (" ,") representa campo em branco. Quando um código casa com mais de uma
linha, prevalece a ÚLTIMA (padrão do TabWin: linhas genéricas primeiro,
específicas depois).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .textenc import decode_best

_CODE_RE = re.compile(r"^[0-9A-Za-z ,\-\.\*/]*$")
_HEADER_RE = re.compile(r"^\s*(N\s+)?(\d+)\s+(\d+)\b", re.I)


@dataclass
class Rule:
    seq: str
    parent: str | None
    desc: str
    items: list[tuple[str, str]]  # (lo, hi) já completados até codelen


@dataclass
class Cnv:
    path: Path
    codelen: int
    rules: list[Rule] = field(default_factory=list)

    # ------------------------------------------------------------ consulta
    def pad(self, value: str | None) -> str:
        v = "" if value is None else str(value)
        return v[: self.codelen].ljust(self.codelen)

    def lookup_rule(self, value: str | None) -> Rule | None:
        key = self.pad(value)
        for rule in reversed(self.rules):
            for lo, hi in rule.items:
                if lo <= key <= hi:
                    return rule
        return None

    def lookup(self, value: str | None) -> str | None:
        r = self.lookup_rule(value)
        return r.desc if r else None

    def by_seq(self) -> dict[str, Rule]:
        out: dict[str, Rule] = {}
        for r in self.rules:
            out.setdefault(r.seq, r)
        return out

    def explicit_codes(self, max_span: int = 10000) -> set[str]:
        """Códigos enumeráveis: valores isolados e intervalos numéricos pequenos."""
        codes: set[str] = set()
        for r in self.rules:
            for lo, hi in r.items:
                if lo == hi:
                    codes.add(lo.rstrip())
                    continue
                a, b = lo.strip(), hi.strip()
                if max_span and a.isdigit() and b.isdigit() and len(a) == len(b) and int(b) - int(a) <= max_span:
                    w = len(a)
                    codes.update(str(i).zfill(w) for i in range(int(a), int(b) + 1))
        codes.discard("")
        return codes


def _parse_items(text: str, codelen: int) -> list[tuple[str, str]]:
    items = []
    for i, raw in enumerate(text.split(",")):
        if raw == "":
            continue  # vírgula final / dupla
        tok = raw.rstrip()
        if i == 0:
            tok = tok.lstrip()
        if tok.strip() == "":
            items.append((" " * codelen, " " * codelen))  # campo em branco
            continue
        if tok.lstrip().startswith("-"):
            lo, hi = "", tok.lstrip()[1:].strip()
        elif "-" in tok:
            lo, hi = (p.strip() for p in tok.split("-", 1))
        else:
            lo = hi = tok
        lo = lo[:codelen].ljust(codelen) if lo else ""
        hi = hi[:codelen].ljust(codelen) if hi else "\uffff"
        items.append((lo, hi))
    return items


def parse_cnv(path: str | Path) -> Cnv:
    path = Path(path)
    raw = path.read_bytes()
    text = decode_best(raw)
    lines = text.replace("\r", "").split("\n")
    while lines and (lines[0].lstrip().startswith(";") or not lines[0].strip()):
        lines.pop(0)
    m = _HEADER_RE.match(lines[0]) if lines else None
    if not m:
        raise ValueError(f"{path.name}: cabeçalho CNV inesperado: {lines[0]!r}")
    nformat = bool(m.group(1))
    codelen = int(m.group(3))
    desc_start, width = (11, 100) if nformat else (9, 50)
    cnv = Cnv(path=path, codelen=codelen)
    for line in lines[1:]:
        if not line.strip() or line.lstrip().startswith(";"):
            continue
        line = line.replace("\t", " ")
        head = line[:desc_start]
        toks = head.split()
        if not toks:
            continue
        seq = toks[-1]
        parent = toks[0] if len(toks) > 1 else None
        desc = line[desc_start: desc_start + width]
        codes = line[desc_start + width:]
        if not _CODE_RE.match(codes) or not codes.strip():
            # fallback: códigos = último token separado por espaços
            parts = line[desc_start:].rstrip().rsplit(None, 1)
            if len(parts) == 2 and _CODE_RE.match(parts[1]):
                desc, codes = parts
            else:
                continue
        cnv.rules.append(Rule(seq=seq, parent=parent, desc=" ".join(desc.split()),
                              items=_parse_items(codes.rstrip(), codelen)))
    return cnv


_SPLIT_CODE = re.compile(r"^(\d+|[A-Z]\d{2}(?:\.\d|-[A-Z]?\d{2})?)\s+(.*)$")


def split_code_desc(desc: str | None) -> tuple[str | None, str | None]:
    """'11001 Vale do Jamari' -> ('11001', 'Vale do Jamari')."""
    if not desc:
        return None, desc
    m = _SPLIT_CODE.match(desc)
    if m:
        return m.group(1), m.group(2).strip()
    return None, desc


class CnvIndex:
    """Consulta rápida a um Cnv (mesma semântica: a última regra que casa vence)."""

    def __init__(self, cnv: Cnv):
        self.cnv = cnv
        self.exact: dict[str, int] = {}
        self.ranges: list[tuple[int, str, str]] = []
        for idx, r in enumerate(cnv.rules):
            for lo, hi in r.items:
                if lo == hi:
                    self.exact[lo] = idx
                else:
                    self.ranges.append((idx, lo, hi))
        self.ranges.sort(reverse=True)

    def rule(self, value) -> Rule | None:
        key = self.cnv.pad(value)
        best = self.exact.get(key, -1)
        for idx, lo, hi in self.ranges:
            if idx <= best:
                break
            if lo <= key <= hi:
                best = idx
                break
        return self.cnv.rules[best] if best >= 0 else None

    def desc(self, value) -> str | None:
        r = self.rule(value)
        return r.desc if r else None
