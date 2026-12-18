# SPDX-License-Identifier: AGPL-3.0-or-later
"""Configuração do BI (dados/bi.toml) e banco de leitura: DuckDB em memória sobre o armazém em arquivos.

O banco não guarda dados: as tabelas de dados (sih.rd, sih.sp, sia.pa) são views sobre os Parquet do
armazém (um por DBC; a poda por ano e UF vem do caminho) e as auxiliares (sih_aux.*) são
carregadas dos Parquet de <armazem>/auxiliares (poucos MB). Cada consulta usa um cursor próprio;
vários processos podem ler ao mesmo tempo que a sincronização grava arquivos novos.
"""
from __future__ import annotations

import json
import threading
import tomllib
from pathlib import Path

import duckdb

from ..recursos import duckdb_conectar

from .. import config as tabsus_config
from ..armazem import Armazem
from ..config import DADOS
from .sql import literal

ARQ_CONFIG = DADOS / "bi.toml"
ARQ_MODELO = Path(__file__).with_name("modelo.toml")
ARQ_CATALOGO = DADOS / "bi_catalogo.json"
ARQ_SQLITE = DADOS / "bi.sqlite"

Erro = duckdb.Error
Interrompida = duckdb.InterruptException


class ArmazemIndisponivel(RuntimeError):
    """Sem Parquet ou sem auxiliares: o BI não tem o que consultar."""


def carregar_config() -> dict:
    try:
        cfg = tomllib.loads(ARQ_CONFIG.read_text(encoding="utf-8"))
    except FileNotFoundError:
        cfg = {}
    cfg.setdefault("web", {})
    cfg.setdefault("duckdb", {})
    return cfg


def carregar_modelo() -> dict:
    return tomllib.loads(ARQ_MODELO.read_text(encoding="utf-8"))


class Banco:
    """DuckDB em memória com as views dos fatos e as auxiliares. Uma instância por processo."""

    def __init__(self, cfg: dict):
        self.cfg_tabsus = tabsus_config.carregar()
        self.arm = Armazem(self.cfg_tabsus)
        # threads e memória: as do perfil de uso da máquina ([duckdb] em bi.toml pode reduzir)
        d = cfg.get("duckdb", {})
        mem = d.get("memoria")
        (DADOS / "tmp").mkdir(parents=True, exist_ok=True)   # o DuckDB só cria o último nível da pasta temporária
        self.con = duckdb_conectar(int(d["threads"]) if d.get("threads") else None,
                                   float(str(mem).upper().removesuffix("GB")) if mem else None,
                                   temp_directory=str(DADOS / "tmp" / "duckdb"), preserve_insertion_order=False)
        self.esquema_fatos = self.cfg_tabsus["tabela"]["schema_dados"]
        # esquema de cada tabela de dados (sih.rd, sih.sp, sia.pa), pela configuração dos conjuntos
        self._esquemas = {}
        for n in self.cfg_tabsus.get("conjuntos", {}):
            t = self.cfg_tabsus.conjunto(n)["tabela"]
            self._esquemas[t["nome"]] = t["schema_dados"]
        self.esquema_aux = self.cfg_tabsus["tabela"]["schema_auxiliar"]
        self._lock = threading.Lock()
        self._versao_aux = None
        self.dicionario: dict = {}
        self.preparar()

    # -------------------------------------------------- estrutura
    def preparar(self) -> None:
        """(Re)cria as views dos fatos e recarrega as auxiliares se o dicionário mudou."""
        with self._lock:
            c = self.con
            for e in {self.esquema_fatos, *self._esquemas.values()}:
                c.execute(f'CREATE SCHEMA IF NOT EXISTS "{e}"')
            c.execute(f'CREATE SCHEMA IF NOT EXISTS "{self.esquema_aux}"')
            if not self.arm.arquivo_controle.exists():
                raise ArmazemIndisponivel(f"armazém sem controle: {self.arm.arquivo_controle}")
            with self.arm.conectar() as s:
                for t in self.arm.tabelas(s):
                    e = self.esquema(t)
                    q = self.arm.sql_visao(s, t, e)
                    if q:
                        c.execute(q)
                        for col in self.arm.colunas_fato(s, t):
                            if col["comentario"]:
                                c.execute(f'COMMENT ON COLUMN "{e}"."{t}"."{col["nome"]}" IS '
                                          f'{literal(col["comentario"])}')
            self._carregar_auxiliares()
            self._visoes_aps()       # a view da ocupação usa o cadastro do CNES (auxiliar)

    def _visoes_aps(self) -> None:
        """Atenção Primária (SIAPS): uma view por tabela agregada já carregada. A carga é contínua (outro
        processo), então tabelas novas aparecem com o servidor no ar: chamada também a cada catálogo novo."""
        from .. import aps
        c = self.con
        ts = aps.tabelas_carregadas(self.arm)
        if ts:
            c.execute(f'CREATE SCHEMA IF NOT EXISTS "{aps.ESQUEMA}"')
        for t in ts:
            c.execute(aps.sql_visao(self.arm, t))
            for col in aps.colunas_fato(t):
                if col["comentario"]:
                    c.execute(f'COMMENT ON COLUMN "{aps.ESQUEMA}"."{t.nome}"."{col["nome"]}" IS '
                              f'{literal(col["comentario"])}')
        # ocupação de leitos (tabsus/ocupacao.py): gerada na sincronização, pode surgir com o servidor no ar
        from .. import ocupacao
        if ocupacao.disponivel(self.arm):
            c.execute(f'CREATE SCHEMA IF NOT EXISTS "{ocupacao.ESQUEMA}"')
            c.execute(ocupacao.sql_visao(self.arm, self.esquema_aux))
            for col in ocupacao.colunas_fato():
                c.execute(f'COMMENT ON COLUMN "{ocupacao.ESQUEMA}"."{ocupacao.NOME}"."{col["nome"]}" IS '
                          f'{literal(col["comentario"])}')

    def esquema(self, tabela: str) -> str:
        """Esquema da view de uma tabela de dados (sih para RD e SP, sia para o PA)."""
        return self._esquemas.get(tabela, self.esquema_fatos)

    def _carregar_auxiliares(self) -> None:
        arq = self.arm.arquivo_dicionario
        try:
            versao = arq.stat().st_mtime
        except OSError:
            raise ArmazemIndisponivel(f"auxiliares ausentes: {arq} (tabsus web auxiliares)") from None
        if versao == self._versao_aux:
            return
        dic = json.loads(arq.read_text(encoding="utf-8"))
        for q in dic["relacoes"]:
            nome = q.split(".", 1)[1]
            pq = self.arm.dir_auxiliares / f"{nome}.parquet"
            self.con.execute(f'CREATE OR REPLACE TABLE "{self.esquema_aux}"."{nome}" AS SELECT * FROM read_parquet({literal(str(pq))})')
            r = dic["relacoes"][q]
            if r.get("comentario"):
                self.con.execute(f'COMMENT ON TABLE "{self.esquema_aux}"."{nome}" IS {literal(r["comentario"])}')
            for col, info in r["colunas"].items():
                if info.get("comentario"):
                    self.con.execute(f'COMMENT ON COLUMN "{self.esquema_aux}"."{nome}"."{col}" IS {literal(info["comentario"])}')
        self.dicionario, self._versao_aux = dic, versao

    def carregar_controle(self, esquema: str = "sih_ctl") -> None:
        """Cópia (somente leitura) das tabelas do controle.sqlite no esquema `esquema`, para consultas
        à mão (tabsus sql). O BI não usa."""
        import csv
        import sqlite3
        import tempfile
        self.con.execute(f'CREATE SCHEMA IF NOT EXISTS "{esquema}"')
        with sqlite3.connect(f"file:{self.arm.arquivo_controle}?mode=ro", uri=True) as s, \
                tempfile.TemporaryDirectory(dir=DADOS) as tmp:
            for (t,) in s.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"):
                cur = s.execute(f'SELECT * FROM "{t}"')
                cols = [d[0] for d in cur.description]
                arq = Path(tmp) / f"{t}.csv"
                with open(arq, "w", newline="", encoding="utf-8") as f:
                    w = csv.writer(f)
                    w.writerow(cols)
                    w.writerows(["\\N" if v is None else v for v in row] for row in cur)
                self.con.execute(f'CREATE OR REPLACE TABLE "{esquema}"."{t}" AS SELECT * FROM read_csv({literal(str(arq))}, '
                                 "header = true, nullstr = '\\N', all_varchar = false)")
        self.con.execute(f"""CREATE OR REPLACE VIEW "{esquema}".vw_situacao AS
            SELECT prefixo, year(competencia) AS ano, uf, count(*) AS arquivos,
                   count(*) FILTER (WHERE situacao = 'carregado') AS carregados,
                   count(*) FILTER (WHERE situacao = 'erro' OR erro IS NOT NULL) AS erros,
                   sum(linhas) FILTER (WHERE situacao = 'carregado') AS linhas, max(ultima_carga) AS ultima_carga
            FROM "{esquema}".arquivo WHERE situacao <> 'expurgado' GROUP BY ALL""")
        self.con.execute(f"""CREATE OR REPLACE VIEW "{esquema}".vw_eventos AS
            SELECT e.inicio, e.acao, a.nome AS arquivo, e.linhas_removidas, e.linhas_inseridas, e.mensagem
            FROM "{esquema}".evento e LEFT JOIN "{esquema}".arquivo a ON a.id = e.arquivo_id ORDER BY e.id DESC""")

    def versao_auxiliares(self) -> str:
        return str(self._versao_aux or "")

    def atualizar_se_mudou(self) -> None:
        with self._lock:
            self._carregar_auxiliares()
            self._visoes_aps()       # a view da ocupação usa o cadastro do CNES (auxiliar)

    # -------------------------------------------------- consultas
    def cursor(self) -> duckdb.DuckDBPyConnection:
        return self.con.cursor()

    def consultar(self, q, params: dict | None = None) -> tuple[list[str], list[tuple]]:
        cur = self.cursor()
        try:
            texto = q if isinstance(q, str) else q.as_string()
            cur.execute(texto, params or None)
            return [d[0] for d in cur.description], cur.fetchall()
        finally:
            cur.close()

    def disponivel(self) -> bool:
        try:
            return bool(self.arm.arquivos_parquet("rd")) and self.arm.arquivo_dicionario.exists()
        except OSError:
            return False


_banco: Banco | None = None
_banco_lock = threading.Lock()


def banco(cfg: dict) -> Banco:
    global _banco
    with _banco_lock:
        if _banco is None:
            _banco = Banco(cfg)
        return _banco


class Execucoes:
    """Cursores com consulta em andamento, por 'vaga' (aba do navegador), para cancelar."""

    def __init__(self):
        self._lock = threading.Lock()
        self._ativas: dict[str, duckdb.DuckDBPyConnection] = {}
        self._canceladas: set[int] = set()   # id() dos cursores cancelados e ainda não liberados

    def registrar(self, vaga: str, cur) -> None:
        with self._lock:
            antiga = self._ativas.get(vaga)
            self._ativas[vaga] = cur
            trocar = antiga is not None and antiga is not cur
            if trocar:
                self._canceladas.add(id(antiga))
        if trocar:
            _cancelar(antiga)

    def cancelada(self, cur) -> bool:
        """Para trabalhos que continuam depois da consulta (gravação de arquivos), que o interrupt() não alcança."""
        with self._lock:
            return id(cur) in self._canceladas

    def liberar(self, vaga: str, cur) -> None:
        with self._lock:
            self._canceladas.discard(id(cur))
            if self._ativas.get(vaga) is cur:
                del self._ativas[vaga]

    def cancelar(self, vaga: str | None = None) -> int:
        with self._lock:
            alvos = [c for v, c in self._ativas.items() if vaga is None or v == vaga]
            self._canceladas.update(id(c) for c in alvos)
        for c in alvos:
            _cancelar(c)
        return len(alvos)


def _cancelar(cur) -> None:
    try:
        cur.interrupt()
    except Exception:  # noqa: BLE001 - a consulta pode já ter terminado
        pass
