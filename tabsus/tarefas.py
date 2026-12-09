# SPDX-License-Identifier: AGPL-3.0-or-later
"""Carga de dados em segundo plano, iniciada pelo painel ("Gerenciar dados").

Roda `tabsus sync` num processo separado (prioridade baixa, limites do perfil da máquina), com a saída em
dados/log/tarefa.log. O painel acompanha o progresso pelas linhas do registro e pode cancelar. Uma carga por vez:
a trava do armazém impede duas sincronizações juntas (inclusive a do timer diário).
"""
from __future__ import annotations

import datetime as dt
import os
import re
import signal
import subprocess
import sys
import threading

from .config import DADOS

ARQ_LOG = DADOS / "log" / "tarefa.log"
_trava = threading.Lock()
_atual: dict = {}


def rodando() -> bool:
    t = _atual.get("fio")
    return t is not None and t.is_alive()


def _executar(cmds: list[list[str]]) -> None:
    extra = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    env = dict(os.environ, PYTHONUNBUFFERED="1")
    with open(ARQ_LOG, "a", encoding="utf-8") as saida:
        for cmd in cmds:
            if _atual.get("cancelada"):
                break
            saida.write(f"$ tabsus {' '.join(cmd[3:])}\n")
            saida.flush()
            proc = subprocess.Popen(cmd, stdout=saida, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env, **extra)
            _atual["proc"] = proc
            _atual["codigo"] = proc.wait()
            if _atual["codigo"] != 0:
                break
    _atual["fim"] = dt.datetime.now().astimezone().isoformat(timespec="seconds")


def iniciar(tabelas: list[str] | None = None) -> dict:
    """Sincroniza as tabelas escolhidas (todas as marcadas, se None) e, se der certo, regera o catálogo do painel."""
    with _trava:
        if rodando():
            raise RuntimeError("já há uma carga em andamento")
        ARQ_LOG.parent.mkdir(parents=True, exist_ok=True)
        ARQ_LOG.write_text("", encoding="utf-8")
        base = [sys.executable, "-m", "tabsus"]
        cmds = [base + ["sync"] + (["--tabelas", ",".join(tabelas)] if tabelas else []), base + ["web", "metadados"]]
        _atual.clear()
        _atual.update(inicio=dt.datetime.now().astimezone().isoformat(timespec="seconds"), tabelas=tabelas,
                      cancelada=False, codigo=None)
        _atual["fio"] = threading.Thread(target=_executar, args=(cmds,), daemon=True)
        _atual["fio"].start()
        return estado()


def cancelar() -> dict:
    p = _atual.get("proc")
    if p is not None and p.poll() is None:
        _atual["cancelada"] = True
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
            else:
                os.killpg(p.pid, signal.SIGTERM)
        except (OSError, ProcessLookupError):
            p.terminate()
    return estado()


_TABELA = re.compile(r"==== tabela (\w+)")
_PLANO = re.compile(r"plano: (\d+) novos, (\d+) possivelmente atualizados, (\d+) ausentes")
_PASSO = re.compile(r"\[(\d+)/(\d+)\] (\S+)")


def estado() -> dict:
    """Situação da última carga iniciada por este painel: andamento por tabela e as últimas linhas do registro."""
    if "inicio" not in _atual:
        return {"rodando": False}
    linhas = []
    try:
        linhas = ARQ_LOG.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        pass
    etapas, atual = {}, None
    for ln in linhas:
        if m := _TABELA.search(ln):
            atual = m.group(1)
            etapas[atual] = {"feitos": 0, "total": None}
        elif atual and (m := _PLANO.search(ln)):
            etapas[atual]["total"] = int(m.group(1)) + int(m.group(2))
        elif atual and (m := _PASSO.search(ln)):
            etapas[atual].update(feitos=int(m.group(1)), total=int(m.group(2)), ultimo=m.group(3))
    ativo = rodando()
    codigo = None if ativo else _atual.get("codigo")
    catalogo = any(ln.startswith("$ tabsus web metadados") for ln in linhas)
    return {"rodando": ativo, "inicio": _atual.get("inicio"), "fim": _atual.get("fim"), "tabelas": _atual.get("tabelas"),
            "etapas": etapas, "catalogo": catalogo, "codigo": codigo, "cancelada": _atual.get("cancelada", False),
            "outra_execucao": codigo == 75, "ultimas": [ln[-200:] for ln in linhas[-12:]]}
