# SPDX-License-Identifier: AGPL-3.0-or-later
"""Origens dos arquivos: espelho local (diretório) ou FTP do DATASUS."""
from __future__ import annotations

import datetime as dt
import ftplib
import hashlib
import os
import re
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path

from .config import Config

UFS = {"AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS", "MT", "PA", "PB", "PE",
       "PI", "PR", "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO"}


@dataclass(frozen=True)
class ArquivoOrigem:
    nome: str            # RDSP2501.dbc, PASP2501a.dbc
    prefixo: str         # RD, SP, PA
    uf: str              # SP
    ano: int             # 2025
    mes: int             # 1
    tamanho: int
    modificado: dt.datetime   # timezone-aware
    parte: str = ""      # PA: arquivos grandes vêm em partes a, b, c... (PASP2501a.dbc)

    @property
    def competencia(self) -> dt.date:
        return dt.date(self.ano, self.mes, 1)


def regex_arquivo(prefixo: str) -> re.Pattern:
    return re.compile(rf"^({re.escape(prefixo)})([A-Z]{{2}})(\d{{2}})(\d{{2}})([A-Z]?)\.dbc$", re.I)


def interpretar_nome(nome: str, prefixo: str, tamanho: int, modificado: dt.datetime) -> ArquivoOrigem | None:
    m = regex_arquivo(prefixo).match(nome)
    if not m:
        return None
    uf = m.group(2).upper()
    aa, mm = int(m.group(3)), int(m.group(4))
    if uf not in UFS or not 1 <= mm <= 12:
        return None
    ano = 2000 + aa if aa < 90 else 1900 + aa
    return ArquivoOrigem(nome, m.group(1).upper(), uf, ano, mm, tamanho, modificado, m.group(5).lower())


def sha256_arquivo(caminho: Path) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


# ------------------------------------------------------------------ diretório local

class OrigemDiretorio:
    tipo = "diretorio"

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.dir_dados = cfg.caminho("origem", "dados")
        self.dir_aux = cfg.caminho("origem", "auxiliares")

    def listar(self) -> list[ArquivoOrigem]:
        if not self.dir_dados.is_dir():
            raise FileNotFoundError(f"diretório de dados não encontrado: {self.dir_dados}")
        prefixo = self.cfg["carga"]["prefixo"]
        out = []
        with os.scandir(self.dir_dados) as it:
            for e in it:
                if not e.is_file():
                    continue
                st = e.stat()
                a = interpretar_nome(e.name, prefixo, st.st_size,
                                     dt.datetime.fromtimestamp(st.st_mtime, dt.timezone.utc))
                if a:
                    out.append(a)
        return out

    def obter(self, arq: ArquivoOrigem, destino_dir: Path) -> tuple[Path, bool]:
        """Retorna (caminho local, temporario?)"""
        return self.dir_dados / arq.nome, False

    def diretorio_auxiliares(self, destino_dir: Path) -> Path:
        return self.dir_aux


# ------------------------------------------------------------------ FTP

_RE_LIST = re.compile(r"^(\d\d)-(\d\d)-(\d\d)\s+(\d\d):(\d\d)(AM|PM)\s+(<DIR>|\d+)\s+(.+)$")


try:
    from zoneinfo import ZoneInfo
    _BRT = ZoneInfo("America/Sao_Paulo")
except Exception:  # noqa: BLE001 - sem base de fusos: UTC-3 fixo
    _BRT = dt.timezone(dt.timedelta(hours=-3))


class OrigemFTP:
    tipo = "ftp"

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.f = cfg["ftp"]
        self._ftp = None

    def _conectar(self):
        ftp = ftplib.FTP(self.f["host"], timeout=180)
        ftp.login()
        ftp.voidcmd("TYPE I")
        return ftp

    def _con(self):
        if self._ftp is None:
            self._ftp = self._conectar()
        else:
            try:
                self._ftp.voidcmd("NOOP")
            except Exception:
                self._ftp = self._conectar()
        return self._ftp

    def _tentar(self, fn):
        ult = None
        for t in range(int(self.f["tentativas"])):
            try:
                return fn(self._con())
            except (ftplib.all_errors) as e:  # noqa: PERF203
                ult = e
                self._ftp = None
                time.sleep(5 * (t + 1))
        raise RuntimeError(f"FTP falhou após {self.f['tentativas']} tentativas: {ult}")

    def _listar_dir(self, diretorio: str) -> dict[str, tuple[int, dt.datetime]]:
        def fn(ftp):
            linhas = []
            ftp.cwd(diretorio)
            ftp.retrlines("LIST", linhas.append)
            return linhas
        out = {}
        for l in self._tentar(fn):
            m = _RE_LIST.match(l.strip())
            if not m or m.group(7) == "<DIR>":
                continue
            mm, dd, yy, hh, mi, ap = m.group(1, 2, 3, 4, 5, 6)
            h = int(hh) % 12 + (12 if ap == "PM" else 0)
            # o servidor do DATASUS informa a hora local de Brasília, inclusive com o antigo horário
            # de verão (arquivos até 2019): America/Sao_Paulo converte corretamente para UTC
            quando = dt.datetime(2000 + int(yy), int(mm), int(dd), h, int(mi), tzinfo=_BRT)
            out[m.group(8)] = (int(m.group(7)), quando)
        return out

    def listar(self) -> list[ArquivoOrigem]:
        prefixo = self.cfg["carga"]["prefixo"]
        out = []
        for nome, (tam, quando) in self._listar_dir(self.f["dados"]).items():
            a = interpretar_nome(nome, prefixo, tam, quando)
            if a:
                out.append(a)
        return out

    def baixar(self, diretorio: str, nome: str, destino: Path):
        destino.parent.mkdir(parents=True, exist_ok=True)
        tmp = destino.with_suffix(destino.suffix + ".part")

        def fn(ftp):
            ftp.cwd(diretorio)
            with open(tmp, "wb") as f:
                ftp.retrbinary(f"RETR {nome}", f.write, blocksize=1 << 16)
        self._tentar(fn)
        tmp.replace(destino)

    def obter(self, arq: ArquivoOrigem, destino_dir: Path) -> tuple[Path, bool]:
        destino = destino_dir / "cache" / arq.nome
        if destino.exists() and destino.stat().st_size == arq.tamanho and \
                abs(destino.stat().st_mtime - arq.modificado.timestamp()) < 61:
            return destino, not self.f["manter_cache"]
        self.baixar(self.f["dados"], arq.nome, destino)
        os.utime(destino, (arq.modificado.timestamp(), arq.modificado.timestamp()))
        return destino, not self.f["manter_cache"]

    def diretorio_auxiliares(self, destino_dir: Path) -> Path:
        """Baixa e extrai o pacote auxiliar (somente se mudou): TAB_SIH.zip em <trabalho>/auxiliar,
        os demais (TAB_SIA.zip...) em <trabalho>/auxiliar_<nome do pacote>."""
        nome = self.f["auxiliar_zip"]
        zipp = destino_dir / "cache" / nome
        base = Path(nome).stem.lower()
        alvo = destino_dir / ("auxiliar" if base == "tab_sih" else f"auxiliar_{base}")
        try:
            info = self._listar_dir(self.f["auxiliar_dir"]).get(nome)
        except RuntimeError as e:
            # FTP fora do ar: segue com o pacote já extraído (a próxima execução confere de novo)
            if alvo.is_dir():
                import logging
                logging.getLogger("tabsus").warning("%s: FTP indisponível (%s); usando o pacote já baixado em %s",
                                                   nome, e, alvo)
                return alvo
            raise
        if info is None:
            raise FileNotFoundError(f"{nome} não encontrado no FTP")
        tam, quando = info
        if not (zipp.exists() and zipp.stat().st_size == tam and alvo.is_dir()):
            self.baixar(self.f["auxiliar_dir"], nome, zipp)
            tmp = alvo.with_name(alvo.name + ".novo")
            if tmp.exists():
                import shutil
                shutil.rmtree(tmp)
            with zipfile.ZipFile(zipp) as z:
                for zi in z.infolist():
                    # proteção contra caminhos maliciosos no zip
                    p = Path(zi.filename.replace("\\", "/"))
                    if p.is_absolute() or ".." in p.parts:
                        continue
                    dst = tmp / p
                    if zi.is_dir():
                        dst.mkdir(parents=True, exist_ok=True)
                        continue
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(zi) as src, open(dst, "wb") as out:
                        out.write(src.read())
            if alvo.exists():
                import shutil
                shutil.rmtree(alvo)
            tmp.rename(alvo)
        return alvo


def ftp_disponivel(host: str, tempo: float = 20) -> bool:
    """Teste rápido de conexão ao FTP (evita minutos de novas tentativas quando o servidor está fora do ar)."""
    import socket
    for _ in range(2):
        try:
            with socket.create_connection((host, 21), timeout=tempo) as s_:
                s_.settimeout(tempo)
                return s_.recv(64).startswith(b"220")
        except OSError:
            time.sleep(3)
    return False


def criar_origem(cfg: Config):
    tipo = cfg["origem"]["tipo"]
    if tipo == "diretorio":
        return OrigemDiretorio(cfg)
    if tipo == "ftp":
        return OrigemFTP(cfg)
    raise ValueError(f"origem.tipo inválido: {tipo}")


def hash_diretorio_auxiliar(raiz: Path, arquivo_def: str) -> tuple[str, int]:
    """Hash do conteúdo de DEF + CNV/ + DBF/ (para detectar atualização do pacote auxiliar)."""
    h = hashlib.sha256()
    n = 0
    arquivos = []
    for p in sorted(raiz.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(raiz).as_posix()
        top = rel.split("/", 1)[0].lower()
        if top in ("cnv", "dbf") or rel.lower() == arquivo_def.lower():
            arquivos.append((rel, p))
    for rel, p in arquivos:
        h.update(rel.lower().encode())
        h.update(b"\0")
        h.update(p.read_bytes())
        n += 1
    return h.hexdigest(), n
