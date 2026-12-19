# SPDX-License-Identifier: AGPL-3.0-or-later
"""Atenção Primária (SIAPS): baixa os arquivos publicados no repositório de dados do Tabulador SUS no GitHub.

O coletor (sync-tabsus) baixa as tabelas do acesso público do SIAPS (painel público "Práticas assistenciais") e as
publica como anexos de releases do repositório de dados, com um índice (aps/manifesto.json: endereço, tamanho e
SHA-256 de cada arquivo). Aqui se lê o índice e se baixa, para o período escolhido em "Gerenciar dados", o que
falta ou mudou, gravando no formato que tabsus/aps.py lê: <armazem>/fatos/aps_<tabela>/ano_arquivo=AAAA/AAAAMM.parquet,
mais o catálogo do SIAPS em <armazem>/siaps/catalogos.json.

Só se apaga o que foi baixado daqui (registro em <armazem>/siaps/pacote.json): os arquivos gravados por outro meio
nesta máquina (o próprio coletor, por exemplo) ficam como estão.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import os
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from . import aps
from .armazem import Armazem
from .config import DADOS

log = logging.getLogger("tabsus")

MANIFESTO = "https://raw.githubusercontent.com/michaeldianaoficial/tabulador-sus-dados/main/aps/manifesto.json"
USER_AGENT = "tabsus (dados abertos da atencao primaria)"
VALIDADE_CACHE_H = 6
PARALELO = 4


def _url_manifesto(cfg) -> str:
    return ((cfg or {}).get("aps") or {}).get("manifesto") or MANIFESTO


def _abrir(url: str, tempo: float = 60):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=tempo)


def manifesto(cfg=None, novo: bool = False) -> dict:
    """Índice publicado (guardado por algumas horas em dados/cache, para a estimativa do painel)."""
    arq = DADOS / "cache" / "manifesto_aps.json"
    if not novo:
        try:
            if time.time() - arq.stat().st_mtime < VALIDADE_CACHE_H * 3600:
                return json.loads(arq.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    with _abrir(_url_manifesto(cfg)) as r:
        dados = json.loads(r.read().decode("utf-8"))
    arq.parent.mkdir(parents=True, exist_ok=True)
    arq.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
    return dados


def _arq_registro(arm: Armazem) -> Path:
    return Path(arm.raiz) / "siaps" / "pacote.json"


def registro(arm: Armazem) -> dict:
    try:
        return json.loads(_arq_registro(arm).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"arquivos": {}, "catalogo": None}


def _gravar_registro(arm: Armazem, reg: dict) -> None:
    arq = _arq_registro(arm)
    arq.parent.mkdir(parents=True, exist_ok=True)
    tmp = arq.with_suffix(".tmp")
    tmp.write_text(json.dumps(reg, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, arq)


def _sha256(arq: Path) -> str:
    h = hashlib.sha256()
    with open(arq, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def destino(arm: Armazem, tabela: str, comp: str) -> Path:
    return Path(arm.dir_fato(f"aps_{tabela}")) / f"ano_arquivo={comp[:4]}" / f"{comp}.parquet"


def plano(arm: Armazem, man: dict, sel: dict) -> dict:
    """O que baixar (novos e atualizados) e o que remover, para a escolha `sel` (ativo, ano_inicial, ano_final)."""
    reg = registro(arm)["arquivos"]
    ativo = bool(sel.get("ativo"))
    ini = int(sel.get("ano_inicial") or 0)
    fim = int(sel.get("ano_final") or dt.date.today().year)
    conhecidas = set(aps.tabelas())
    novos, atualizados, locais, publicados = [], [], [], set()
    for a in man.get("arquivos", []):
        if a["tabela"] not in conhecidas:   # tabela que esta versão do Tabulador não lê
            continue
        chave = f"{a['tabela']}/{a['competencia']}"
        publicados.add(chave)
        if not (ativo and ini <= int(a["competencia"][:4]) <= fim):
            continue
        dest = destino(arm, a["tabela"], a["competencia"])
        if chave in reg:
            if reg[chave] != a["sha256"] or not dest.exists():
                atualizados.append(a)
        elif dest.exists():
            locais.append(a)       # gravado por outro meio: adotado só se for igual ao publicado
        else:
            novos.append(a)
    remover = [k for k in reg if k not in publicados or not (
        ativo and ini <= int(k.rsplit("/", 1)[1][:4]) <= fim)]
    return {"novos": novos, "atualizados": atualizados, "locais": locais, "remover": remover}


def estimar(arm: Armazem, cfg, sel: dict) -> dict:
    r = {"arquivos_novos": 0, "baixar_bytes": 0, "novo_bytes": 0, "remover_arquivos": 0, "remover_bytes": 0}
    try:
        p = plano(arm, manifesto(cfg), sel)
    except Exception as e:  # noqa: BLE001 - sem rede: estimativa indisponível
        r["erro"] = f"índice do repositório de dados indisponível: {e}"
        return r
    baixar = p["novos"] + p["atualizados"]
    r.update(arquivos_novos=len(baixar), baixar_bytes=sum(a["tamanho"] for a in baixar),
             novo_bytes=sum(a["tamanho"] for a in baixar), remover_arquivos=len(p["remover"]))
    for k in p["remover"]:
        t, comp = k.rsplit("/", 1)
        d = destino(arm, t, comp)
        r["remover_bytes"] += d.stat().st_size if d.exists() else 0
    return r


def _baixar(url: str, sha: str, dest: Path) -> int:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".baixando")
    h = hashlib.sha256()
    for tentativa in range(4):
        try:
            with _abrir(url, 300) as r, open(tmp, "wb") as f:
                for bloco in iter(lambda: r.read(1 << 20), b""):
                    h.update(bloco)
                    f.write(bloco)
            break
        except OSError:
            h = hashlib.sha256()
            if tentativa == 3:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(5 * (tentativa + 1))
    if h.hexdigest() != sha:
        tmp.unlink(missing_ok=True)
        raise ValueError(f"{dest.name}: SHA-256 diferente do índice")
    os.replace(tmp, dest)
    return dest.stat().st_size


def sincronizar(arm: Armazem, cfg, sel: dict) -> dict:
    """Baixa o que falta ou mudou no período escolhido e remove o que foi baixado daqui e ficou fora dele."""
    log.info("==== tabela aps (repositório de dados no GitHub, do acesso público do SIAPS) ====")
    man = manifesto(cfg, novo=True)
    p = plano(arm, man, sel)
    reg = registro(arm)
    for a in p["locais"]:   # ex.: a máquina do coletor; adota se for o mesmo arquivo
        if _sha256(destino(arm, a["tabela"], a["competencia"])) == a["sha256"]:
            reg["arquivos"][f"{a['tabela']}/{a['competencia']}"] = a["sha256"]
    baixar = p["novos"] + p["atualizados"]
    log.info("plano: %d novos, %d possivelmente atualizados, %d ausentes", len(p["novos"]), len(p["atualizados"]),
             len(p["remover"]))
    resumo = {"baixados": 0, "bytes": 0, "removidos": 0, "erros": [], "_houve_carga": False}
    for k in p["remover"]:
        t, comp = k.rsplit("/", 1)
        d = destino(arm, t, comp)
        d.unlink(missing_ok=True)
        try:
            d.parent.rmdir()   # pasta do ano vazia
        except OSError:
            pass
        reg["arquivos"].pop(k, None)
        resumo["removidos"] += 1
    with ThreadPoolExecutor(PARALELO) as ex:
        fut = {ex.submit(_baixar, a["url"], a["sha256"], destino(arm, a["tabela"], a["competencia"])): a for a in baixar}
        for i, f in enumerate(as_completed(fut), 1):
            a = fut[f]
            nome = f"{a['tabela']}_{a['competencia']}"
            try:
                resumo["bytes"] += f.result()
                reg["arquivos"][f"{a['tabela']}/{a['competencia']}"] = a["sha256"]
                resumo["baixados"] += 1
                log.info("[%d/%d] %s", i, len(baixar), nome)
            except Exception as e:  # noqa: BLE001 - os demais seguem; a próxima sincronização tenta de novo
                log.error("[%d/%d] %s: %s", i, len(baixar), nome, e)
                resumo["erros"].append({"arquivo": f"aps {nome}", "erro": str(e)})
            if i % 20 == 0:
                _gravar_registro(arm, reg)
    cat = man.get("catalogo")
    arq_cat = aps.arquivo_catalogo(arm)
    if sel.get("ativo") and cat and reg.get("catalogo") != cat["sha256"]:
        if arq_cat.exists() and reg.get("catalogo") is None and _sha256(arq_cat) != cat["sha256"]:
            log.info("catálogo do SIAPS: mantido o desta máquina (gravado por outro meio)")
        else:
            try:
                _baixar(cat["url"], cat["sha256"], arq_cat)
                reg["catalogo"] = cat["sha256"]
                resumo["_houve_carga"] = True
            except Exception as e:  # noqa: BLE001
                resumo["erros"].append({"arquivo": "aps catalogos.json", "erro": str(e)})
    _gravar_registro(arm, reg)
    resumo["_houve_carga"] = resumo["_houve_carga"] or bool(resumo["baixados"] or resumo["removidos"])
    log.info("aps: %d arquivo(s) baixados (%.1f MB), %d removido(s)", resumo["baixados"], resumo["bytes"] / 2**20,
             resumo["removidos"])
    return resumo
