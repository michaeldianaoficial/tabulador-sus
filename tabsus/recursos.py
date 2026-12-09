# SPDX-License-Identifier: AGPL-3.0-or-later
"""Perfis de uso da máquina: quanto do processador e da memória o Tabulador SUS pode usar.

O padrão é conservador (pensado para um computador de 8 GB de RAM: 1 núcleo, 2 GB para o DuckDB e um arquivo
por vez na carga). A escolha fica em preferencias.json (pasta de configuração) e vale para tudo: consultas do
painel, carga do DATASUS, tabelas auxiliares e ocupação. As cargas rodam com prioridade baixa no sistema, para
não disputar o computador com quem está usando.

O limite de uso do processador é dado pelo número de núcleos (threads): com 1 de 2 núcleos, o uso fica em
cerca de 50%.
"""
from __future__ import annotations

import ctypes
import functools
import os
import subprocess
import sys

PERFIS = [
    {"id": "economico", "rotulo": "Econômico", "para": "8 GB de RAM, 2 a 4 núcleos",
     "threads": 1, "memoria_gb": 2, "workers": 1, "ram_minima_gb": 0, "nucleos_minimos": 1},
    {"id": "moderado", "rotulo": "Moderado", "para": "16 GB de RAM, 4 a 6 núcleos",
     "threads": 3, "memoria_gb": 5, "workers": 2, "ram_minima_gb": 14, "nucleos_minimos": 4},
    {"id": "intermediario", "rotulo": "Intermediário", "para": "24 GB de RAM, 8 núcleos",
     "threads": 4, "memoria_gb": 8, "workers": 3, "ram_minima_gb": 22, "nucleos_minimos": 8},
    {"id": "avancado", "rotulo": "Avançado", "para": "32 GB de RAM, 10 a 12 núcleos",
     "threads": 6, "memoria_gb": 12, "workers": 4, "ram_minima_gb": 30, "nucleos_minimos": 10},
    {"id": "estacao", "rotulo": "Estação de trabalho", "para": "64 GB de RAM ou mais, 16 núcleos ou mais",
     "threads": 10, "memoria_gb": 24, "workers": 6, "ram_minima_gb": 60, "nucleos_minimos": 16},
]
POR_ID = {p["id"]: p for p in PERFIS}
PADRAO = "economico"


def ram_gb() -> float:
    """Memória física total, em GB (0 se não for possível saber)."""
    try:
        if sys.platform == "win32":
            class _Mem(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = _Mem()
            m.dwLength = ctypes.sizeof(_Mem)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return m.ullTotalPhys / 2**30
        if sys.platform == "darwin":
            return int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout) / 2**30
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    except (OSError, ValueError, AttributeError):
        return 0.0


def maquina() -> dict:
    return {"ram_gb": round(ram_gb(), 1), "nucleos": os.cpu_count() or 1}


def sugerido(m: dict | None = None) -> str:
    """Maior perfil que cabe na máquina (RAM e núcleos)."""
    m = m or maquina()
    ok = [p for p in PERFIS if m["ram_gb"] >= p["ram_minima_gb"] and m["nucleos"] >= p["nucleos_minimos"]]
    return ok[-1]["id"] if ok else PADRAO


def efetivo(prefs: dict | None = None) -> dict:
    """Limites em vigor: o perfil escolhido, com os ajustes do perfil "personalizado", se houver."""
    if prefs is None:
        from .config import preferencias
        prefs = preferencias()
    r = prefs.get("recursos") or {}
    base = dict(POR_ID.get(r.get("perfil"), POR_ID[PADRAO]))
    if r.get("perfil") == "personalizado":
        base.update(id="personalizado", rotulo="Personalizado", para="ajustado à mão")
        for k in ("threads", "memoria_gb", "workers"):
            if r.get(k):
                base[k] = max(1, int(r[k]))
    nucleos = os.cpu_count() or 1
    base["threads"] = min(base["threads"], nucleos)
    return base


@functools.lru_cache(maxsize=1)
def _limites() -> dict:
    return efetivo()


def duckdb_conectar(threads: int | None = None, memoria_gb: float | None = None, **config):
    """Conexão DuckDB dentro dos limites do perfil (pedido acima do perfil é reduzido ao perfil)."""
    import duckdb
    lim = _limites()
    t = min(threads or lim["threads"], lim["threads"])
    m = min(memoria_gb or lim["memoria_gb"], lim["memoria_gb"])
    return duckdb.connect(config={"threads": max(1, int(t)), "memory_limit": f"{m:g}GB", **config})


def prioridade_baixa() -> None:
    """Baixa a prioridade deste processo (cargas em segundo plano não disputam o computador)."""
    try:
        if sys.platform == "win32":
            BELOW_NORMAL = 0x4000
            ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), BELOW_NORMAL)
        else:
            os.nice(10)
    except (OSError, AttributeError):
        pass
