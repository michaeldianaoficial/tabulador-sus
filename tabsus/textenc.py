# SPDX-License-Identifier: AGPL-3.0-or-later
"""Detecção de codificação dos arquivos do DATASUS (CP1252/Latin-1 x CP850)."""

_PT = set("áéíóúâêôãõçàÁÉÍÓÚÂÊÔÃÕÇÀüÜº")


def _score(s: str) -> int:
    good = sum(1 for c in s if c in _PT)
    bad = sum(1 for c in s if (0x80 <= ord(c) < 0x100 and c not in _PT) or 0x2500 <= ord(c) < 0x2600)
    return good - 3 * bad


def decode_best(raw: bytes) -> str:
    if all(b < 0x80 for b in raw):
        return raw.decode("ascii")
    cands = []
    for enc in ("cp1252", "cp850", "latin-1"):
        try:
            cands.append((_score(raw.decode(enc)), enc))
        except UnicodeDecodeError:
            pass
    best = max(cands)[1]
    return raw.decode(best, errors="replace")


def melhor_codificacao(raw: bytes) -> str:
    """Nome da codificação que decode_best escolheria para estes bytes."""
    if all(b < 0x80 for b in raw):
        return "ascii"
    cands = []
    for enc in ("cp1252", "cp850", "latin-1"):
        try:
            cands.append((_score(raw.decode(enc)), enc))
        except UnicodeDecodeError:
            pass
    return max(cands)[1]
