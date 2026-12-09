# SPDX-License-Identifier: AGPL-3.0-or-later
"""Leitura de arquivos DBF (dBase III/xBase) em modo streaming, sem dependências."""
from __future__ import annotations

import mmap
import struct
from dataclasses import dataclass
from pathlib import Path

# Byte 29 do cabeçalho DBF ("language driver") -> codec Python
LANGUAGE_DRIVERS = {
    0x01: "cp437", 0x02: "cp850", 0x03: "cp1252", 0x57: "cp1252", 0x58: "cp1252",
    0x59: "cp1252", 0x64: "cp852", 0x65: "cp866", 0x7D: "cp1255", 0x7E: "cp1256",
    0xC8: "cp1250", 0xC9: "cp1251", 0xCA: "cp1254", 0xCB: "cp1253",
}


@dataclass(frozen=True)
class Campo:
    nome: str          # nome original (maiúsculo)
    tipo: str          # C, N, F, D, L, M ...
    tamanho: int
    decimais: int
    deslocamento: int  # posição dentro do registro (o byte 0 é o flag de exclusão)


@dataclass(frozen=True)
class Cabecalho:
    versao: int
    n_registros: int
    tamanho_cabecalho: int
    tamanho_registro: int
    language_driver: int
    campos: tuple[Campo, ...]

    def codificacao(self, padrao: str = "cp850") -> str:
        return LANGUAGE_DRIVERS.get(self.language_driver, padrao)


def ler_cabecalho_bytes(b: bytes) -> Cabecalho:
    if len(b) < 32:
        raise ValueError("cabeçalho DBF muito curto")
    versao = b[0]
    n_reg, h_len, r_len = struct.unpack("<IHH", b[4:12])
    lang = b[29]
    campos = []
    pos = 32
    desloc = 1
    while pos + 32 <= len(b) and b[pos] != 0x0D and pos < h_len - 1:
        d = b[pos:pos + 32]
        nome = d[:11].split(b"\0", 1)[0].decode("ascii", "replace").strip().upper()
        tipo = chr(d[11]).upper()
        tam = d[16]
        dec = d[17]
        if tipo == "C" and dec:
            # extensão Clipper/FoxPro: campos C maiores que 255
            tam = tam + dec * 256
            dec = 0
        campos.append(Campo(nome, tipo, tam, dec, desloc))
        desloc += tam
        pos += 32
    if desloc != r_len:
        # tolera cabeçalhos levemente inconsistentes, mas avisa via exceção se absurdo
        if desloc > r_len:
            raise ValueError(f"soma dos campos ({desloc}) > tamanho do registro ({r_len})")
    return Cabecalho(versao, n_reg, h_len, r_len, lang, tuple(campos))


def ler_cabecalho(caminho: Path | str) -> Cabecalho:
    """Lê o cabeçalho de um .dbf ou de um .dbc (o cabeçalho do DBC não é comprimido)."""
    with open(caminho, "rb") as f:
        inicio = f.read(32)
        h_len = struct.unpack("<H", inicio[8:10])[0]
        return ler_cabecalho_bytes(inicio + f.read(max(0, h_len - 32)))


class LeitorDBF:
    """Itera os registros (bytes crus) de um DBF via mmap."""

    def __init__(self, caminho: Path | str):
        self.caminho = Path(caminho)
        self._f = open(self.caminho, "rb")
        self.cabecalho = ler_cabecalho(self.caminho)
        tamanho = self.caminho.stat().st_size
        self._mm = mmap.mmap(self._f.fileno(), 0, access=mmap.ACCESS_READ) if tamanho else None
        h = self.cabecalho
        disponiveis = max(0, (tamanho - h.tamanho_cabecalho) // h.tamanho_registro) if h.tamanho_registro else 0
        # alguns DBF têm n_registros no cabeçalho diferente do conteúdo real
        self.n_registros = min(h.n_registros, disponiveis) if h.n_registros else disponiveis

    def registros(self, bloco: int = 20000):
        """Gera blocos (bytes) com até `bloco` registros consecutivos."""
        h = self.cabecalho
        r = h.tamanho_registro
        ini = h.tamanho_cabecalho
        total = self.n_registros
        i = 0
        while i < total:
            n = min(bloco, total - i)
            yield self._mm[ini + i * r: ini + (i + n) * r], n
            i += n

    def fechar(self):
        if self._mm is not None:
            self._mm.close()
        self._f.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.fechar()


def ler_tabela(caminho: Path | str, codificacao_padrao: str = "cp850"):
    """Lê um DBF pequeno inteiro: retorna (cabecalho, lista de dicts com strings já sem espaços)."""
    with LeitorDBF(caminho) as lr:
        cab = lr.cabecalho
        cod = cab.codificacao(codificacao_padrao)
        r = cab.tamanho_registro
        linhas = []
        for bloco, n in lr.registros():
            for k in range(n):
                rec = bloco[k * r:(k + 1) * r]
                if rec[:1] == b"*":
                    continue
                s = rec.decode(cod, "replace")
                linhas.append({c.nome: s[c.deslocamento:c.deslocamento + c.tamanho].strip() for c in cab.campos})
        return cab, linhas
