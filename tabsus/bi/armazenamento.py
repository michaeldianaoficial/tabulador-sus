# SPDX-License-Identifier: AGPL-3.0-or-later
"""Persistência auxiliar do BI em SQLite (dados/bi.sqlite): análises salvas, histórico e
classificações corrigidas pelo usuário. O banco de dados de origem nunca é escrito."""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
import threading

from .conexao import ARQ_SQLITE

ESQUEMA = """
CREATE TABLE IF NOT EXISTS analise (
    id INTEGER PRIMARY KEY,
    nome TEXT NOT NULL,
    pasta TEXT NOT NULL DEFAULT '',
    spec TEXT NOT NULL,
    criada TEXT NOT NULL,
    alterada TEXT NOT NULL,
    UNIQUE (pasta, nome)
);
CREATE TABLE IF NOT EXISTS historico (
    id INTEGER PRIMARY KEY,
    quando TEXT NOT NULL,
    fato TEXT,
    resumo TEXT,
    spec TEXT NOT NULL,
    sql TEXT,
    linhas INTEGER,
    ms INTEGER,
    cache INTEGER NOT NULL DEFAULT 0,
    erro TEXT
);
CREATE INDEX IF NOT EXISTS historico_quando ON historico (quando DESC);
CREATE TABLE IF NOT EXISTS classe_manual (
    var TEXT PRIMARY KEY,
    classe TEXT NOT NULL,
    alterada TEXT NOT NULL
);
"""

MAX_HISTORICO = 2000


def _agora() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


class Armazenamento:
    def __init__(self, caminho=ARQ_SQLITE):
        caminho.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(caminho, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._db.executescript("PRAGMA journal_mode=WAL;" + ESQUEMA)

    def _q(self, sql: str, params=()) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, params).fetchall()

    # -------------------------------------------------- análises
    def listar(self) -> list[dict]:
        return [dict(r) for r in self._q("SELECT id, nome, pasta, criada, alterada, json_extract(spec, '$.fato') AS fato "
                                         "FROM analise ORDER BY pasta, nome")]

    def abrir(self, aid: int) -> dict | None:
        r = self._q("SELECT * FROM analise WHERE id = ?", (aid,))
        if not r:
            return None
        d = dict(r[0])
        d["spec"] = json.loads(d["spec"])
        return d

    def salvar(self, nome: str, pasta: str, spec: dict, aid: int | None = None) -> int:
        nome, pasta = nome.strip(), pasta.strip()
        if not nome:
            raise ValueError("dê um nome à análise")
        agora = _agora()
        with self._lock:
            if aid is not None:
                cur = self._db.execute("UPDATE analise SET nome = ?, pasta = ?, spec = ?, alterada = ? WHERE id = ?",
                                       (nome, pasta, json.dumps(spec), agora, aid))
                if cur.rowcount:
                    return aid
            cur = self._db.execute(
                "INSERT INTO analise (nome, pasta, spec, criada, alterada) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT (pasta, nome) DO UPDATE SET spec = excluded.spec, alterada = excluded.alterada RETURNING id",
                (nome, pasta, json.dumps(spec), agora, agora))
            return cur.fetchone()[0]

    def excluir(self, aid: int) -> None:
        self._q("DELETE FROM analise WHERE id = ?", (aid,))

    # -------------------------------------------------- histórico
    def registrar(self, spec: dict, resumo: str, sql: str | None, linhas: int | None, ms: int | None,
                  cache: bool = False, erro: str | None = None) -> None:
        with self._lock:
            self._db.execute("INSERT INTO historico (quando, fato, resumo, spec, sql, linhas, ms, cache, erro) "
                             "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                             (_agora(), spec.get("fato"), resumo, json.dumps(spec), sql, linhas, ms, int(cache), erro))
            self._db.execute("DELETE FROM historico WHERE id <= (SELECT max(id) FROM historico) - ?", (MAX_HISTORICO,))

    def historico(self, n: int = 100) -> list[dict]:
        out = []
        for r in self._q("SELECT * FROM historico ORDER BY id DESC LIMIT ?", (n,)):
            d = dict(r)
            d["spec"] = json.loads(d["spec"])
            d.pop("sql")
            out.append(d)
        return out

    # -------------------------------------------------- classificação manual
    def classes(self) -> dict[str, str]:
        return {r["var"]: r["classe"] for r in self._q("SELECT var, classe FROM classe_manual")}

    def classificar(self, var: str, classe: str | None) -> None:
        if classe:
            self._q("INSERT INTO classe_manual (var, classe, alterada) VALUES (?, ?, ?) "
                    "ON CONFLICT (var) DO UPDATE SET classe = excluded.classe, alterada = excluded.alterada",
                    (var, classe, _agora()))
        else:
            self._q("DELETE FROM classe_manual WHERE var = ?", (var,))
