# SPDX-License-Identifier: AGPL-3.0-or-later
"""Armazém em arquivos: fatos em Parquet (um arquivo por DBC de origem) e controle em SQLite.

Estrutura do diretório (armazem.diretorio):
    fatos/<tabela>/ano_arquivo=<AAAA>/uf_arquivo=<UF>/<NOME>.parquet   um arquivo por DBC
    controle.sqlite                                                     arquivos, execuções, eventos, campos
    .trava                                                              uma sincronização por vez

Cada Parquet tem as colunas de dados na ordem da tabela `campo` (todas, mesmo as que o DBC não
traz: ficam nulas), de modo que todos os arquivos de uma tabela têm o mesmo esquema e podem ser
lidos juntos pelo DuckDB sem conciliar esquemas. ano_arquivo e uf_arquivo vêm do caminho (hive).
O controle fica em SQLite porque o DuckDB só deixa um processo abrir o banco: o BI precisa ler o
controle enquanto a sincronização grava.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .config import DADOS, Config
from .dbf import Campo

# tipo da regra de tipos (schema.tipo_pg) -> tipo no Parquet/DuckDB
TIPOS_DUCKDB = {"smallint": "SMALLINT", "integer": "INTEGER", "bigint": "BIGINT", "date": "DATE",
                "boolean": "BOOLEAN", "text": "VARCHAR", "char(2)": "VARCHAR"}

CONTROLE_SQL = """
CREATE TABLE IF NOT EXISTS arquivo (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    nome               TEXT NOT NULL UNIQUE,           -- nome do arquivo na origem (RDSP2501.dbc, PASP2501a.dbc)
    prefixo            TEXT NOT NULL,                  -- RD, SP, PA
    uf                 TEXT NOT NULL,
    competencia        TEXT NOT NULL,                  -- AAAA-MM-01
    situacao           TEXT NOT NULL DEFAULT 'pendente'
                       CHECK (situacao IN ('pendente', 'carregado', 'erro', 'removido', 'expurgado')),
    origem_tamanho     INTEGER,
    origem_modificado  TEXT,                           -- ISO 8601 com fuso
    sha256             TEXT,
    linhas             INTEGER,
    versao             INTEGER NOT NULL DEFAULT 0,
    primeira_carga     TEXT,
    ultima_carga       TEXT,
    ultima_verificacao TEXT,
    erro               TEXT
);
CREATE INDEX IF NOT EXISTS arquivo_competencia_idx ON arquivo (prefixo, uf, competencia);
CREATE TABLE IF NOT EXISTS execucao (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    comando    TEXT NOT NULL,
    parametros TEXT,                                   -- JSON
    inicio     TEXT NOT NULL,
    fim        TEXT,
    situacao   TEXT NOT NULL DEFAULT 'executando'
               CHECK (situacao IN ('executando', 'sucesso', 'parcial', 'erro')),
    resumo     TEXT                                    -- JSON
);
CREATE TABLE IF NOT EXISTS evento (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    execucao_id      INTEGER REFERENCES execucao (id) ON DELETE SET NULL,
    arquivo_id       INTEGER REFERENCES arquivo (id) ON DELETE CASCADE,
    acao             TEXT NOT NULL CHECK (acao IN ('inclusao', 'atualizacao', 'sem_alteracao', 'remocao',
                                                   'expurgo', 'erro', 'auxiliares', 'uniformizacao')),
    linhas_removidas INTEGER NOT NULL DEFAULT 0,
    linhas_inseridas INTEGER NOT NULL DEFAULT 0,
    inicio           TEXT NOT NULL,
    fim              TEXT,
    mensagem         TEXT,
    detalhes         TEXT                              -- JSON
);
CREATE INDEX IF NOT EXISTS evento_arquivo_idx ON evento (arquivo_id, inicio);
CREATE INDEX IF NOT EXISTS evento_execucao_idx ON evento (execucao_id);
-- Dicionário dos campos de cada tabela de dados; `ordem` é a posição da coluna nos Parquet
CREATE TABLE IF NOT EXISTS campo (
    tabela           TEXT NOT NULL,
    nome             TEXT NOT NULL,
    ordem            INTEGER NOT NULL,
    campo_dbf        TEXT,
    tipo_dbf         TEXT NOT NULL,
    tamanho          INTEGER NOT NULL,
    decimais         INTEGER NOT NULL,
    tipo             TEXT NOT NULL,                    -- tipo no Parquet (DuckDB)
    descricao        TEXT,
    posicao          INTEGER,
    primeiro_arquivo TEXT,
    adicionado_em    TEXT NOT NULL,
    PRIMARY KEY (tabela, nome)
);
-- Pacotes auxiliares (TAB_SIH) já usados para construir as auxiliares: sha256 = "<sha do pacote>|<VERSAO>"
CREATE TABLE IF NOT EXISTS pacote_auxiliar (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    origem    TEXT,
    sha256    TEXT NOT NULL,
    arquivos  INTEGER,
    tabelas   INTEGER,
    criado_em TEXT NOT NULL
);
-- Cache permanente de consultas a APIs públicas (nomes de CNES que o DATASUS não traz)
CREATE TABLE IF NOT EXISTS consulta_externa (
    tipo          TEXT NOT NULL,                     -- cnes | cnpj
    codigo        INTEGER NOT NULL,
    encontrado    BOOLEAN NOT NULL,
    razao_social  TEXT,
    nome_fantasia TEXT,
    uf_sigla      TEXT,
    municipio     TEXT,
    situacao      TEXT,
    atividade     TEXT,
    fonte         TEXT,
    consultado_em TEXT NOT NULL,
    resposta      TEXT,                              -- JSON
    PRIMARY KEY (tipo, codigo)
);
"""


def agora() -> str:
    return dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds")


def tipo_duckdb(tipo_pg: str, campo: Campo | None = None) -> str:
    """Tipo no Parquet para o tipo da regra (schema.tipo_pg). Numérico com decimais vira DECIMAL
    com a precisão do DBF (guardado como inteiro escalado: exato e compacto)."""
    if tipo_pg == "numeric":
        if campo is not None and campo.decimais > 0:
            return f"DECIMAL({min(18, max(campo.tamanho, campo.decimais + 1))},{campo.decimais})"
        return "DOUBLE"
    return TIPOS_DUCKDB[tipo_pg]


def _travar(f) -> None:
    """Trava exclusiva sem espera no arquivo aberto: flock no Linux e no macOS, msvcrt.locking no Windows.
    Falha com OSError se outro processo já tem a trava."""
    if sys.platform == "win32":
        import msvcrt
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)   # 1 byte no início do arquivo basta como trava
    else:
        import fcntl
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)


class Armazem:
    def __init__(self, cfg: Config):
        p = Path(os.path.expanduser(cfg["armazem"]["diretorio"]))
        self.raiz = p if p.is_absolute() else DADOS / p
        self.raiz.mkdir(parents=True, exist_ok=True)
        self.arquivo_controle = self.raiz / "controle.sqlite"

    # ------------------------------------------------------------ caminhos

    def dir_fato(self, tabela: str) -> Path:
        return self.raiz / "fatos" / tabela

    def caminho(self, tabela: str, ano: int, uf: str, nome_dbc: str) -> Path:
        return self.dir_fato(tabela) / f"ano_arquivo={ano}" / f"uf_arquivo={uf.upper()}" / (Path(nome_dbc).stem.upper() + ".parquet")

    def padrao(self, tabela: str) -> str:
        """Glob de leitura de todos os Parquet de uma tabela (para read_parquet)."""
        return str(self.dir_fato(tabela) / "*" / "*" / "*.parquet")

    def arquivos_parquet(self, tabela: str) -> list[Path]:
        d = self.dir_fato(tabela)
        return sorted(d.glob("ano_arquivo=*/uf_arquivo=*/*.parquet")) if d.is_dir() else []

    # ------------------------------------------------------------ controle

    def conectar(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.arquivo_controle, timeout=60, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode = WAL")
        c.execute("PRAGMA synchronous = NORMAL")
        c.execute("PRAGMA foreign_keys = ON")
        c.execute("PRAGMA busy_timeout = 60000")
        return c

    def criar_controle(self) -> None:
        with self.conectar() as c:
            self._migrar_arquivo(c)
            c.executescript(CONTROLE_SQL)

    @staticmethod
    def _migrar_arquivo(c: sqlite3.Connection) -> None:
        """Controles antigos tinham UNIQUE (prefixo, uf, competencia); o PA tem várias partes por UF e
        mês (PASP2501a.dbc, PASP2501b.dbc...). A tabela é refeita sem a restrição, mantendo os ids
        (os eventos continuam ligados aos mesmos arquivos)."""
        r = c.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'arquivo'").fetchone()
        if not r or "UNIQUE (prefixo, uf, competencia)" not in r[0]:
            return
        c.execute("PRAGMA foreign_keys = OFF")
        try:
            c.execute("BEGIN IMMEDIATE")
            nova = r[0].replace("CREATE TABLE arquivo", "CREATE TABLE arquivo_novo", 1)
            nova = nova.replace(",\n    UNIQUE (prefixo, uf, competencia)", "")
            c.execute(nova)
            c.execute("INSERT INTO arquivo_novo SELECT * FROM arquivo")
            c.execute("DROP TABLE arquivo")
            c.execute("ALTER TABLE arquivo_novo RENAME TO arquivo")
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise
        finally:
            c.execute("PRAGMA foreign_keys = ON")

    @contextmanager
    def transacao(self, c: sqlite3.Connection):
        c.execute("BEGIN IMMEDIATE")
        try:
            yield c
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise

    @contextmanager
    def trava(self):
        """Uma sincronização por vez (trava de arquivo, liberada se o processo morrer)."""
        f = open(self.raiz / ".trava", "a+")
        try:
            try:
                _travar(f)
            except OSError:
                raise EmExecucao("já existe outra execução do tabsus em andamento") from None
            f.seek(0)
            f.truncate()
            f.write(str(os.getpid()))
            f.flush()
            yield
        finally:
            f.close()   # fechar libera a trava (também se o processo morrer)

    # ------------------------------------------------------------ campos

    def campos(self, c: sqlite3.Connection, tabela: str) -> list[sqlite3.Row]:
        return c.execute("SELECT * FROM campo WHERE tabela = ? ORDER BY ordem", (tabela,)).fetchall()

    def adicionar_campos(self, c: sqlite3.Connection, tabela: str, novos: list[tuple[str, Campo, str, str | None]],
                         primeiro_arquivo: str | None = None) -> list[str]:
        """novos: [(coluna, Campo DBF, tipo_pg, descrição)]. Acrescenta ao fim (ordem crescente)."""
        existentes = {r["nome"] for r in self.campos(c, tabela)}
        ordem = c.execute("SELECT coalesce(max(ordem), 0) FROM campo WHERE tabela = ?", (tabela,)).fetchone()[0]
        criados = []
        for col, cp, tp, desc in novos:
            if col in existentes:
                continue
            ordem += 1
            c.execute("""INSERT INTO campo (tabela, nome, ordem, campo_dbf, tipo_dbf, tamanho, decimais, tipo,
                                            descricao, posicao, primeiro_arquivo, adicionado_em)
                         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                      (tabela, col, ordem, cp.nome, cp.tipo, cp.tamanho, cp.decimais, tipo_duckdb(tp, cp),
                       desc, cp.deslocamento, primeiro_arquivo, agora()))
            existentes.add(col)
            criados.append(col)
        return criados

    # ------------------------------------------------------------ execuções e eventos

    def iniciar_execucao(self, c, comando: str, params: dict) -> int:
        return c.execute("INSERT INTO execucao (comando, parametros, inicio) VALUES (?, ?, ?)",
                         (comando, json.dumps(params, default=str, ensure_ascii=False), agora())).lastrowid

    def finalizar_execucao(self, c, eid: int, situacao: str, resumo: dict) -> None:
        c.execute("UPDATE execucao SET fim = ?, situacao = ?, resumo = ? WHERE id = ?",
                  (agora(), situacao, json.dumps(resumo, default=str, ensure_ascii=False), eid))

    def evento(self, c, execucao_id, arquivo_id, acao: str, inicio: str, removidas=0, inseridas=0,
               mensagem=None, detalhes=None) -> None:
        c.execute("""INSERT INTO evento (execucao_id, arquivo_id, acao, linhas_removidas, linhas_inseridas,
                                         inicio, fim, mensagem, detalhes) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                  (execucao_id, arquivo_id, acao, removidas, inseridas, inicio, agora(), mensagem,
                   json.dumps(detalhes, default=str, ensure_ascii=False) if detalhes is not None else None))

    def ultima_sincronizacao(self) -> str | None:
        if not self.arquivo_controle.exists():
            return None
        with self.conectar() as c:
            r = c.execute("""SELECT max(fim) FROM execucao WHERE comando IN ('sync', 'recarregar')
                              AND situacao IN ('sucesso', 'parcial')""").fetchone()
        return r[0] if r else None


    # ------------------------------------------------------------ leitura (BI)

    @property
    def dir_auxiliares(self) -> Path:
        return self.raiz / "auxiliares"

    @property
    def arquivo_dicionario(self) -> Path:
        """Estrutura das auxiliares (colunas, tipos, comentários, chaves), como o catálogo do BI espera."""
        return self.dir_auxiliares / "dicionario.json"

    def tabelas(self, c: sqlite3.Connection) -> list[str]:
        return [r[0] for r in c.execute("SELECT DISTINCT tabela FROM campo ORDER BY 1")]

    def colunas_fato(self, c: sqlite3.Connection, tabela: str) -> list[dict]:
        """Colunas da view de leitura: técnicas, de dados (ordem da tabela campo) e virtuais.
        {"nome", "tipo" (Parquet/DuckDB), "comentario", "expr" (só nas virtuais)}."""
        tec = {n: com for n, _t, com in COLUNAS_TECNICAS}
        cols = [{"nome": "arquivo_id", "tipo": "INTEGER", "comentario": tec["arquivo_id"]},
                {"nome": "ano_arquivo", "tipo": "SMALLINT", "comentario": tec["ano_arquivo"]},
                {"nome": "uf_arquivo", "tipo": "VARCHAR", "comentario": tec["uf_arquivo"]}]
        dados = self.campos(c, tabela)
        cols += [{"nome": r["nome"], "tipo": r["tipo"], "comentario": r["descricao"]} for r in dados]
        nomes = {r["nome"] for r in dados}
        for nome, tipo, expr, precisa, com in VIRTUAIS:
            if precisa <= nomes:
                cols.append({"nome": nome, "tipo": tipo, "comentario": com, "expr": expr})
        return cols

    def sql_visao(self, c: sqlite3.Connection, tabela: str, esquema: str) -> str | None:
        """CREATE VIEW esquema.tabela sobre todos os Parquet da tabela (poda por ano/UF pelo caminho)."""
        if not self.arquivos_parquet(tabela):
            return None
        sel = []
        for col in self.colunas_fato(c, tabela):
            nome = '"' + col["nome"] + '"'
            sel.append(f"{col['expr']} AS {nome}" if col.get("expr") else nome)
        origem = (f"read_parquet('{self.padrao(tabela)}', hive_partitioning = true, "
                  "hive_types = {'ano_arquivo': SMALLINT, 'uf_arquivo': VARCHAR})")
        return f'CREATE OR REPLACE VIEW "{esquema}"."{tabela}" AS SELECT {", ".join(sel)} FROM {origem}'

    def atualizacoes(self, c: sqlite3.Connection) -> dict[str, tuple[str, str]]:
        """{"rd": (última carga ISO, última competência AAAA-MM-01)} dos arquivos carregados."""
        return {p.lower(): (em, ate) for p, em, ate in c.execute(
            "SELECT prefixo, max(ultima_carga), max(competencia) FROM arquivo WHERE situacao = 'carregado' GROUP BY 1")}

    def contagens(self, c: sqlite3.Connection) -> dict[str, dict[str, int]]:
        """Linhas carregadas por tabela e partição: {"rd": {"2025/AC": n, ...}}."""
        out: dict[str, dict[str, int]] = {}
        for p, ano, uf, n in c.execute("""SELECT lower(prefixo), substr(competencia, 1, 4), uf, sum(linhas) FROM arquivo
                                          WHERE situacao = 'carregado' GROUP BY 1, 2, 3"""):
            out.setdefault(p, {})[f"{ano}/{uf}"] = int(n or 0)
        return out


# colunas técnicas (vêm do caminho do Parquet, salvo arquivo_id) e virtuais (calculadas na leitura)
COLUNAS_TECNICAS = [
    ("arquivo_id", "integer", "Arquivo de origem (controle.sqlite, tabela arquivo)."),
    ("ano_arquivo", "smallint", "Ano da competência do arquivo (partição nível 1)."),
    ("uf_arquivo", "char(2)", "UF do arquivo = UF do estabelecimento (partição nível 2). "
                              "Ver sih_aux.uf_arquivo_unidades_federacao"),
]
VIRTUAIS = [
    ("competencia", "DATE", "make_date(ano_cmpt::INTEGER, mes_cmpt::INTEGER, 1)", {"ano_cmpt", "mes_cmpt"},
     "Competência (1º dia do mês de processamento da AIH)."),
    ("idade_anos", "DECIMAL(12,6)",
     "CAST(CASE cod_idade WHEN 4 THEN idade WHEN 5 THEN idade + 100 WHEN 3 THEN round(idade / 12.0, 4) "
     "WHEN 2 THEN round(idade / 365.25, 4) WHEN 1 THEN round(idade / 8766.0, 6) END AS DECIMAL(12,6))",
     {"cod_idade", "idade"},
     "Idade convertida para anos (fracionária abaixo de 1 ano; NULL se ignorada). "
     "Faixas da pirâmide etária do IBGE em sih_aux.idade_anos_faixas."),
    # PA: AAAAMM inteiros; valores fora de 1..12 no mês (zerados) viram NULL
    ("competencia", "DATE", "CASE WHEN pa_cmp % 100 BETWEEN 1 AND 12 THEN make_date((pa_cmp // 100)::INTEGER, "
     "(pa_cmp % 100)::INTEGER, 1) END", {"pa_cmp"},
     "Competência de atendimento (1º dia do mês em que o procedimento foi realizado)."),
    ("processamento", "DATE", "CASE WHEN pa_mvm % 100 BETWEEN 1 AND 12 THEN make_date((pa_mvm // 100)::INTEGER, "
     "(pa_mvm % 100)::INTEGER, 1) END", {"pa_mvm"},
     "Mês de processamento (1º dia do mês em que a produção foi processada)."),
    ("idade_anos", "DECIMAL(12,6)", "CAST(CASE WHEN pa_idade BETWEEN 0 AND 130 THEN pa_idade END AS DECIMAL(12,6))",
     {"pa_idade"},
     "Idade do paciente em anos (NULL se sem informação, como no boletim consolidado). "
     "Faixas da pirâmide etária do IBGE em sih_aux.idade_anos_faixas."),
    ("pa_financ_subtipo", "INTEGER", "pa_tpfin::INTEGER * 10000 + pa_subfin::INTEGER", {"pa_tpfin", "pa_subfin"},
     "Tipo e subtipo de financiamento combinados (tipo × 10000 + subtipo, como no TP_FINAN.CNV). "
     "Ver sih_aux.pa_financ_subtipo_subtipos."),
]


def tipo_catalogo(tipo_duckdb: str) -> str:
    """Tipo do Parquet/DuckDB → nome usado pelo catálogo do BI (nomes SQL padrão: smallint, integer, text...)."""
    t = tipo_duckdb.upper()
    if t.startswith("DECIMAL"):
        return "numeric"
    return {"SMALLINT": "smallint", "INTEGER": "integer", "BIGINT": "bigint", "DATE": "date", "BOOLEAN": "boolean",
            "VARCHAR": "text", "DOUBLE": "double precision"}.get(t, t.lower())


class EmExecucao(RuntimeError):
    pass
