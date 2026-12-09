# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cadastro de estabelecimentos a partir da base completa do CNES (substitui o cadastro do TabWin).

Fonte: base de dados completa publicada mensalmente ao término da competência
(estabelecimentos.saude.gov.br, Downloads > Base de Dados), a mesma do FTP do DATASUS:
ftp.datasus.gov.br/cnes/BASE_DE_DADOS_CNES_AAAAMM.ZIP (cerca de 750 MB, 109 CSV).

Só as tabelas usadas são lidas, direto de dentro do ZIP no FTP (o diretório central do ZIP fica no
fim do arquivo; cada tabela é lida a partir da sua posição com REST): cerca de 96 MB por competência.

Resultado, no armazém (<armazem>/cnes/):
  estabelecimentos.parquet   uma linha por CNES da competência mais recente (colunas escolhidas pelo
                             usuário em 2026-11-27, leitos agregados por grupo)
  recuperados.parquet        CNES presentes nos dados (RD, PA) e ausentes da base mais recente, com
                             os dados da base da competência do último registro deles nos dados
O controle (competência em uso e busca dos ausentes) fica em controle.sqlite.
"""
from __future__ import annotations

import codecs
import datetime as dt
import ftplib
import json
import logging
import os
import re
import shutil
import struct
import time
import zlib
from pathlib import Path

import duckdb

from .armazem import Armazem, agora
from .recursos import duckdb_conectar

log = logging.getLogger("tabsus")

DIRETORIO_FTP = "/cnes"
TABWIN_FTP = "/dissemin/publicos/CNES/200508_"   # arquivos do CNES do TabWin (ST, LT...) e TAB_CNES.zip
_RE_BASE = re.compile(r"^BASE_DE_DADOS_CNES_(\d{6})\.ZIP$", re.I)

CONTROLE_SQL = """
CREATE TABLE IF NOT EXISTS cnes_base (
    competencia  TEXT PRIMARY KEY,                 -- AAAAMM da base usada em estabelecimentos.parquet
    arquivo      TEXT NOT NULL,
    tamanho      INTEGER,
    linhas       INTEGER,
    carregado_em TEXT NOT NULL
);
-- CNES dos dados ausentes da base mais recente (regra do usuário, 2026-11-27): procurados na base completa
-- da competência do último registro deles nos dados; se não estiverem lá, nos arquivos do CNES do TabWin
-- da mesma competência (ST) e no cadastro do TabWin (CADGERBR, que mantém os excluídos)
CREATE TABLE IF NOT EXISTS cnes_procurado (
    codigo        INTEGER PRIMARY KEY,
    competencia   TEXT NOT NULL,                   -- AAAAMM do último arquivo (RD, PA) com registro do código
    origem        TEXT,                            -- base | tabwin | tabwin_cadastro | NULL (não encontrado)
    detalhe       TEXT,                            -- de onde vieram os dados ou por que não foram encontrados
    verificado_em TEXT NOT NULL
);
DROP TABLE IF EXISTS cnes_recuperado;
"""

# tabelas lidas de cada competência: nome no ZIP (sem AAAAMM.csv) -> colunas
TABELAS = {
    "tbEstabelecimento": ["CO_UNIDADE", "CO_CNES", "NU_CNPJ_MANTENEDORA", "TP_PFPJ", "NIVEL_DEP", "NO_RAZAO_SOCIAL",
                          "NO_FANTASIA", "NU_CPF", "NU_CNPJ", "CO_ATIVIDADE", "TP_UNIDADE", "CO_MOTIVO_DESAB",
                          "CO_NATUREZA_JUR", "TP_GESTAO", "CO_TIPO_ESTABELECIMENTO", "CO_ATIVIDADE_PRINCIPAL"],
    "tbMantenedora": ["NU_CNPJ_MANTENEDORA", "NO_RAZAO_SOCIAL"],
    "rlEstabSubTipo": ["CO_UNIDADE", "CO_TIPO_UNIDADE", "CO_SUB_TIPO_UNIDADE"],
    # domínios (as bases anteriores a 2023 não têm tbTipoEstabelecimento, tbAtividade nem tbTipoAbrangencia)
    "tbSubTipo": ["CO_TIPO_UNIDADE", "CO_SUB_TIPO", "DS_SUB_TIPO"],
    "tbTipoUnidade": ["CO_TIPO_UNIDADE", "DS_TIPO_UNIDADE"],
    "tbNaturezaJuridica": ["CO_NATUREZA_JUR", "DS_NATUREZA_JUR"],
    "tbAtividadeEnsino": ["CO_ATIVIDADE", "DS_ATIVIDADE"],
    "tbTipoEstabelecimento": ["CO_TIPO_ESTABELECIMENTO", "DS_TIPO_ESTABELECIMENTO"],
    "tbAtividade": ["CO_ATIVIDADE", "DS_ATIVIDADE"],
    # ocupações (CBO) com a marca de profissional de saúde (TP_CBO_SAUDE = S)
    "tbAtividadeProfissional": ["CO_CBO", "DS_ATIVIDADE_PROFISSIONAL", "TP_CBO_SAUDE"],
    "tbEstado": ["CO_UF", "CO_SIGLA"],
}
OBRIGATORIAS = {"tbEstabelecimento", "tbEstado", "tbTipoUnidade", "tbNaturezaJuridica"}



# ---------------------------------------------------------------- FTP e ZIP remoto


class _Fim(Exception):
    """O consumidor da transferência já recebeu tudo o que precisava."""


class _FTP:
    """Uma conexão de controle reaproveitada; leituras parciais com REST (o servidor do DATASUS
    limita conexões por endereço, e a carga do SIA usa várias ao mesmo tempo)."""

    def __init__(self, host: str, tempo_limite: int = 60, tentativas: int = 10):
        self.host, self.tempo_limite, self.tentativas = host, tempo_limite, tentativas
        self._f: ftplib.FTP | None = None

    def _con(self) -> ftplib.FTP:
        if self._f is not None:
            try:
                self._f.voidcmd("NOOP")
                return self._f
            except Exception:  # noqa: BLE001
                self._descartar()
        f = ftplib.FTP(self.host, timeout=self.tempo_limite)
        f.login()
        f.voidcmd("TYPE I")
        f.cwd(DIRETORIO_FTP)
        self._f = f
        return f

    def _descartar(self):
        if self._f is not None:
            try:
                self._f.close()
            except Exception:  # noqa: BLE001
                pass
        self._f = None

    def fechar(self):
        if self._f is not None:
            try:
                self._f.quit()
            except Exception:  # noqa: BLE001
                pass
        self._f = None

    def listar(self) -> dict[str, int]:
        """{AAAAMM: tamanho} das bases completas publicadas."""
        linhas: list[str] = []
        for t in range(self.tentativas):
            try:
                linhas = []
                self._con().retrlines("LIST", linhas.append)
                break
            except (OSError, EOFError, ftplib.Error):
                self._descartar()
                if t == self.tentativas - 1:
                    raise
                time.sleep(15 * (t + 1))
        out = {}
        for ln in linhas:
            p = ln.split()
            m = _RE_BASE.match(p[-1]) if p else None
            if m and p[2].isdigit():
                out[m.group(1)] = int(p[2])
        return out

    def transferir(self, nome: str, inicio: int, preparar):
        """Lê `nome` a partir de `inicio`, entregando os blocos a consumidor = preparar() (chamado de novo a
        cada tentativa, para recomeçar do zero). O consumidor levanta _Fim quando recebeu o suficiente."""
        for t in range(self.tentativas):
            consumidor = preparar()
            try:
                f = self._con()
                conn = f.transfercmd(f"RETR {nome}", rest=inicio)
                completo = False
                try:
                    while True:
                        b = conn.recv(1 << 20)
                        if not b:
                            completo = True
                            break
                        consumidor(b)
                except _Fim:
                    pass
                finally:
                    conn.close()
                if completo:
                    f.voidresp()      # 226: a conexão de controle continua válida
                    consumidor(b"")   # fim do arquivo: o consumidor confere se recebeu tudo
                else:
                    # interrompida por nós: ABOR encerra a transferência no servidor (sem ele, a sessão
                    # antiga continua ocupando o servidor até o tempo dela esgotar)
                    try:
                        f.sock.settimeout(10)
                        f.abort()
                    except Exception:  # noqa: BLE001
                        pass
                    self._descartar()   # a conexão de controle fica com respostas pendentes: nova a cada leitura
                return
            except _Fim:
                return
            except (OSError, EOFError, ftplib.Error, ValueError) as e:
                self._descartar()
                if t == self.tentativas - 1:
                    raise
                log.info("CNES: leitura de %s falhou (%s); nova tentativa em %ss", nome, e, 15 * (t + 1))
                time.sleep(15 * (t + 1))

    def ler(self, nome: str, inicio: int, n: int) -> bytes:
        caixa: list[bytearray] = []

        def preparar():
            buf = bytearray()
            caixa[:] = [buf]

            def consumir(b):
                if not b:
                    if len(buf) < n:
                        raise ValueError(f"{nome}: {len(buf)} de {n} bytes")
                    return
                buf.extend(b)
                if len(buf) >= n:
                    raise _Fim
            return consumir
        self.transferir(nome, inicio, preparar)
        return bytes(caixa[0][:n])


def _diretorio_zip(ftp: _FTP, nome: str, tamanho: int) -> dict[str, tuple[int, int, int, int]]:
    """{arquivo: (método, tamanho comprimido, posição do cabeçalho local, tamanho do nome)} lido do fim do ZIP."""
    ini = max(0, tamanho - (1 << 20))   # o diretório central (109 arquivos) cabe no último 1 MB
    cauda = ftp.ler(nome, ini, tamanho - ini)
    i = cauda.rfind(b"PK\x05\x06")
    if i < 0:
        raise ValueError(f"{nome}: fim do diretório central do ZIP não encontrado")
    _sig, _d, _dcd, _n1, n, tam_cd, pos_cd, _c = struct.unpack("<IHHHHIIH", cauda[i:i + 22])
    if pos_cd == 0xFFFFFFFF:
        raise ValueError(f"{nome}: ZIP64 não suportado")
    cd = cauda[pos_cd - ini:pos_cd - ini + tam_cd] if pos_cd >= ini else ftp.ler(nome, pos_cd, tam_cd)
    out, p = {}, 0
    for _ in range(n):
        (_sig, _v1, _v2, _fl, metodo, _t, _d, _crc, comp, _unc, ln, le, lc, _dn, _ia, _ea,
         pos) = struct.unpack("<IHHHHHHIIIHHHHHII", cd[p:p + 46])
        arq = cd[p + 46:p + 46 + ln].decode("cp437")
        out[arq] = (metodo, comp, pos, ln)
        p += 46 + ln + le + lc
    return out


def _extrair(ftp: _FTP, nome: str, entrada: tuple[int, int, int, int], destino: Path) -> None:
    """Uma única leitura a partir do cabeçalho local: cabeçalho, nome, extra e dados comprimidos.
    O texto é gravado em UTF-8 (as bases antigas não são todas ISO-8859-1)."""
    metodo, comp, pos, _ln = entrada
    if metodo not in (0, 8):
        raise ValueError(f"{nome}: método de compressão {metodo} não suportado")
    tmp = destino.with_suffix(".parte")

    def preparar():
        out = open(tmp, "wb")
        dec = zlib.decompressobj(-15) if metodo == 8 else None
        st = {"cab": bytearray(), "dados": None, "resta": comp}

        def consumir(b):
            if not b:
                out.close()
                if st["resta"] > 0:
                    raise ValueError(f"{nome}: arquivo terminou antes do fim de {destino.name}")
                return
            if st["dados"] is None:
                st["cab"].extend(b)
                if len(st["cab"]) < 30:
                    return
                ln, le = struct.unpack("<HH", st["cab"][26:30])
                if len(st["cab"]) < 30 + ln + le:
                    return
                st["dados"] = True
                b = bytes(st["cab"][30 + ln + le:])
            parte = b[:st["resta"]]
            st["resta"] -= len(parte)
            out.write(dec.decompress(parte) if dec else parte)
            if st["resta"] == 0:
                if dec:
                    out.write(dec.flush())
                out.close()
                raise _Fim
        return consumir
    ftp.transferir(nome, pos, preparar)
    _para_utf8(tmp)
    os.replace(tmp, destino)


def _para_utf8(p: Path) -> None:
    """Mantém o arquivo se já for UTF-8 válido; senão regrava de ISO-8859-1 para UTF-8."""
    dec = codecs.getincrementaldecoder("utf-8")()
    try:
        with open(p, "rb") as f:
            for bloco in iter(lambda: f.read(1 << 22), b""):
                dec.decode(bloco)
            dec.decode(b"", final=True)
        return
    except UnicodeDecodeError:
        pass
    novo = p.with_suffix(".utf8")
    with open(p, "rb") as f, open(novo, "w", encoding="utf-8", newline="") as o:
        for bloco in iter(lambda: f.read(1 << 22), b""):
            o.write(bloco.decode("latin-1"))
    os.replace(novo, p)


def baixar_competencia(ftp: _FTP, comp: str, tamanho: int, destino: Path, tabelas=None) -> Path:
    """Extrai as tabelas usadas da base AAAAMM para destino/<tabela>.csv (UTF-8)."""
    nome = f"BASE_DE_DADOS_CNES_{comp}.ZIP"
    destino.mkdir(parents=True, exist_ok=True)
    ent = {Path(k).name.lower(): v for k, v in _diretorio_zip(ftp, nome, tamanho).items()}
    for t in tabelas or TABELAS:
        e = ent.get(f"{t}{comp}.csv".lower())
        if e is None:
            log.info("CNES %s: %s não existe nesta competência", comp, t)
            continue
        _extrair(ftp, nome, e, destino / f"{t}.csv")
    return destino


# ---------------------------------------------------------------- montagem


def _csv(d: Path, t: str, colunas: list[str]) -> str | None:
    """SELECT das colunas pedidas; as que a competência não tem (bases antigas) vêm nulas."""
    p = d / f"{t}.csv"
    if not p.exists():
        return None
    with open(p, encoding="utf-8") as f:
        cab = {c.strip().strip('"') for c in f.readline().rstrip("\r\n").split(";")}
    sel = ", ".join(f'"{c}"' if c in cab else f'NULL::VARCHAR AS "{c}"' for c in colunas)
    # separada por ';', com todos os campos entre aspas (já convertida para UTF-8 na extração)
    return (f"(SELECT {sel} FROM read_csv('{p}', delim = ';', quote = '\"', escape = '\"', header = true, "
            f"all_varchar = true, ignore_errors = false))")


def _nn(c: str) -> str:
    return f"nullif(trim({c}), '')"


def montar(d: Path, comp: str, so_codigos: set[int] | None = None) -> duckdb.DuckDBPyConnection:
    """Tabela `estab` (uma linha por CNES) a partir das tabelas extraídas de uma competência."""
    con = duckdb_conectar(4, 3)
    vazio = lambda cols: "(SELECT " + ", ".join(f"NULL::VARCHAR AS \"{c}\"" for c in cols) + " WHERE false)"
    for t in OBRIGATORIAS:
        if not (d / f"{t}.csv").exists():
            raise FileNotFoundError(f"CNES {comp}: tabela {t} ausente")
    T = {t: _csv(d, t, c) or vazio(c) for t, c in TABELAS.items()}
    filtro = ""
    if so_codigos is not None:
        filtro = f"WHERE try_cast(CO_CNES AS INTEGER) IN ({', '.join(map(str, sorted(so_codigos))) or 'NULL'})"
    con.execute(f"CREATE TABLE e AS SELECT * FROM {T['tbEstabelecimento']} {filtro}")
    con.execute(f"""
        CREATE TABLE estab AS
        WITH st AS (SELECT r.CO_UNIDADE, any_value(r.CO_SUB_TIPO_UNIDADE) AS co_sub_tipo, any_value(s.DS_SUB_TIPO) AS ds_sub_tipo
                    FROM {T['rlEstabSubTipo']} r LEFT JOIN {T['tbSubTipo']} s
                      ON s.CO_TIPO_UNIDADE = r.CO_TIPO_UNIDADE AND s.CO_SUB_TIPO = r.CO_SUB_TIPO_UNIDADE
                    GROUP BY 1)
        SELECT CAST(e.CO_CNES AS INTEGER) AS codigo,
               {_nn('e.NO_FANTASIA')} AS nome,
               {_nn('e.NO_RAZAO_SOCIAL')} AS no_razao_social,
               try_cast(substr(e.CO_UNIDADE, 1, 6) AS INTEGER) AS co_municipio,
               try_cast(substr(e.CO_UNIDADE, 1, 2) AS SMALLINT) AS uf_codigo,
               uf.CO_SIGLA AS uf_sigla,
               {_nn('e.TP_PFPJ')} AS tp_pfpj,
               CASE trim(e.TP_PFPJ) WHEN '1' THEN 'Pessoa física' WHEN '3' THEN 'Pessoa jurídica' END AS ds_pfpj,
               {_nn('e.NIVEL_DEP')} AS nivel_dep,
               CASE trim(e.NIVEL_DEP) WHEN '1' THEN 'Individual' WHEN '3' THEN 'Mantida' END AS ds_nivel_dep,
               coalesce({_nn('e.NU_CNPJ')}, {_nn('e.NU_CPF')}, {_nn('e.NU_CNPJ_MANTENEDORA')}) AS nu_proprietario,
               -- nome do responsável pela mesma regra do documento: razão social do estabelecimento (CNPJ ou CPF
               -- próprios) ou da mantenedora (quando o documento é o CNPJ dela)
               CASE WHEN {_nn('e.NU_CNPJ')} IS NOT NULL OR {_nn('e.NU_CPF')} IS NOT NULL THEN {_nn('e.NO_RAZAO_SOCIAL')}
                    WHEN {_nn('e.NU_CNPJ_MANTENEDORA')} IS NOT NULL THEN {_nn('m.NO_RAZAO_SOCIAL')} END AS no_proprietario,
               {_nn('m.NO_RAZAO_SOCIAL')} AS no_mantenedora,
               {_nn('e.CO_NATUREZA_JUR')} AS co_natureza_jur, nj.DS_NATUREZA_JUR AS ds_natureza_jur,
               {_nn('e.TP_UNIDADE')} AS tp_unidade, tu.DS_TIPO_UNIDADE AS ds_tipo_unidade,
               st.co_sub_tipo, st.ds_sub_tipo,
               {_nn('e.CO_TIPO_ESTABELECIMENTO')} AS co_tipo_estabelecimento, te.DS_TIPO_ESTABELECIMENTO AS ds_tipo_estabelecimento,
               {_nn('e.CO_ATIVIDADE_PRINCIPAL')} AS co_atividade_principal, ap.DS_ATIVIDADE AS ds_atividade_principal,
               {_nn('e.CO_ATIVIDADE')} AS co_atividade_ensino, ae.DS_ATIVIDADE AS ds_atividade_ensino,
               {_nn('e.TP_GESTAO')} AS tp_gestao,
               CASE trim(e.TP_GESTAO) WHEN 'M' THEN 'Municipal' WHEN 'E' THEN 'Estadual' WHEN 'D' THEN 'Dupla'
                                      WHEN 'S' THEN 'Sem gestão' END AS ds_gestao,
               {_nn('e.CO_MOTIVO_DESAB')} IS NULL AS ativo,
               make_date({int(comp[:4])}, {int(comp[4:])}, 1) AS competencia_cnes
        FROM e
        LEFT JOIN {T['tbMantenedora']} m ON m.NU_CNPJ_MANTENEDORA = e.NU_CNPJ_MANTENEDORA AND {_nn('e.NU_CNPJ_MANTENEDORA')} IS NOT NULL
        LEFT JOIN st ON st.CO_UNIDADE = e.CO_UNIDADE
        LEFT JOIN {T['tbEstado']} uf ON uf.CO_UF = substr(e.CO_UNIDADE, 1, 2)
        LEFT JOIN {T['tbNaturezaJuridica']} nj ON nj.CO_NATUREZA_JUR = e.CO_NATUREZA_JUR
        LEFT JOIN {T['tbTipoUnidade']} tu ON tu.CO_TIPO_UNIDADE = e.TP_UNIDADE
        LEFT JOIN {T['tbTipoEstabelecimento']} te ON te.CO_TIPO_ESTABELECIMENTO = e.CO_TIPO_ESTABELECIMENTO
        LEFT JOIN {T['tbAtividade']} ap ON ap.CO_ATIVIDADE = e.CO_ATIVIDADE_PRINCIPAL
        LEFT JOIN {T['tbAtividadeEnsino']} ae ON ae.CO_ATIVIDADE = e.CO_ATIVIDADE""")
    con.execute(f"""CREATE TABLE ocup AS SELECT DISTINCT upper(trim(CO_CBO)) AS codigo,
                    {_nn('DS_ATIVIDADE_PROFISSIONAL')} AS descricao, trim(TP_CBO_SAUDE) = 'S' AS saude
                    FROM {T['tbAtividadeProfissional']} WHERE {_nn('CO_CBO')} IS NOT NULL""")
    dup = con.execute("SELECT count(*) - count(DISTINCT codigo), count(*) FILTER (WHERE codigo IS NULL) FROM estab").fetchone()
    if dup != (0, 0):
        raise RuntimeError(f"CNES {comp}: código repetido ou nulo {dup}")
    return con


# ---------------------------------------------------------------- orquestração


def _anterior(comp: str) -> str:
    """AAAAMM da competência imediatamente anterior."""
    a, m = int(comp[:4]), int(comp[4:])
    return f"{a - 1}12" if m == 1 else f"{a}{m - 1:02d}"


class Cnes:
    def __init__(self, arm: Armazem, cfg):
        self.arm = arm
        self.cfg = cfg
        self.dir = arm.raiz / "cnes"
        self.ftp = _FTP(cfg["ftp"]["host"])
        self.trabalho = cfg.trabalho / "cnes"

    @property
    def arquivo_atual(self) -> Path:
        return self.dir / "estabelecimentos.parquet"

    @property
    def arquivo_ocupacoes(self) -> Path:
        """Ocupações (CBO) da base completa, com a marca de profissional de saúde."""
        return self.dir / "ocupacoes.parquet"

    @property
    def arquivo_recuperados(self) -> Path:
        return self.dir / "recuperados.parquet"

    def competencia_atual(self, c) -> str | None:
        c.executescript(CONTROLE_SQL)
        r = c.execute("SELECT max(competencia) FROM cnes_base").fetchone()
        return r[0] if r and r[0] and self.arquivo_atual.exists() else None

    def _gravar(self, con, destino: Path, onde: str = "") -> int:
        destino.parent.mkdir(parents=True, exist_ok=True)
        tmp = destino.with_suffix(".tmp")
        con.execute(f"COPY (SELECT * FROM estab {onde} ORDER BY codigo) TO '{tmp}' (FORMAT parquet, COMPRESSION zstd)")
        os.replace(tmp, destino)
        return con.execute(f"SELECT count(*) FROM estab {onde}").fetchone()[0]

    def atualizar(self, c, forcar: bool = False) -> dict:
        """Usa a base mais recente publicada (só baixa quando sai competência nova)."""
        try:
            return self._atualizar(c, forcar)
        finally:
            self.ftp.fechar()

    def _atualizar(self, c, forcar: bool) -> dict:
        c.executescript(CONTROLE_SQL)
        bases = self.ftp.listar()
        if not bases:
            raise RuntimeError("nenhuma BASE_DE_DADOS_CNES_*.ZIP no FTP")
        comp = max(bases)
        atual = self.competencia_atual(c)
        if atual == comp and not forcar:
            log.info("CNES: base %s já em uso", comp)
            return {"competencia": comp, "atualizado": False, "bases": bases}
        t0 = time.time()
        d = self.trabalho / comp
        try:
            baixar_competencia(self.ftp, comp, bases[comp], d)
            con = montar(d, comp)
            n = self._gravar(con, self.arquivo_atual)
            if con.execute("SELECT count(*) FROM ocup").fetchone()[0]:
                tmp = self.arquivo_ocupacoes.with_suffix(".tmp")
                con.execute(f"COPY (SELECT * FROM ocup ORDER BY codigo) TO '{tmp}' (FORMAT parquet)")
                os.replace(tmp, self.arquivo_ocupacoes)
            con.close()
        finally:
            shutil.rmtree(d, ignore_errors=True)
        with self.arm.transacao(c):
            c.execute("INSERT OR REPLACE INTO cnes_base VALUES (?, ?, ?, ?, ?)",
                      (comp, f"BASE_DE_DADOS_CNES_{comp}.ZIP", bases[comp], n, agora()))
            # quem estava ausente pode ter voltado: refaz a busca com a base nova
            c.execute("DELETE FROM cnes_procurado")
        if self.arquivo_recuperados.exists():
            self.arquivo_recuperados.unlink()
        log.info("CNES: base %s carregada (%s estabelecimentos) em %.0fs", comp, n, time.time() - t0)
        return {"competencia": comp, "atualizado": True, "estabelecimentos": n, "bases": bases}

    def recuperar(self, c, ultimas: dict[int, tuple[str, str | None]]) -> dict:
        """CNES dos dados ausentes da base atual. `ultimas`: {código: (AAAAMM do último arquivo com registro
        dele nos dados, sigla da UF)}. Ordem: base completa do CNES daquela competência; arquivos do CNES do
        TabWin da mesma competência (ST: atributos) com nomes do cadastro do TabWin (CADGERBR);
        só o cadastro do TabWin. Cada código é procurado uma vez por competência."""
        try:
            return self._recuperar(c, ultimas)
        finally:
            self.ftp.fechar()

    def _recuperar(self, c, ultimas: dict[int, tuple[str, str | None]]) -> dict:
        cols = {r[1] for r in c.execute("PRAGMA table_info(cnes_procurado)")}
        if cols and "origem" not in cols:   # versão anterior da tabela (sem a etapa do TabWin)
            c.execute("DROP TABLE cnes_procurado")
        c.executescript(CONTROLE_SQL)
        atuais = {r[0] for r in duckdb.sql(f"SELECT codigo FROM '{self.arquivo_atual}'").fetchall()}
        # o resultado de cada base é gravado logo (a busca pode ser interrompida e retomada): "pendente_tabwin"
        # marca quem não está na base completa e ainda espera a etapa do TabWin
        ja = {r[0]: (r[1], r[2], r[3]) for r in c.execute("SELECT codigo, competencia, origem, detalhe FROM cnes_procurado")}
        ufs = {k: v[1] for k, v in ultimas.items()}
        faltam = {k: v[0] for k, v in ultimas.items() if k is not None and k not in atuais
                  and (ja.get(k, (None,))[0] != v[0] or ja[k][1] == "pendente_tabwin")}
        if not faltam:
            return {"procurados": 0}
        bases = self.ftp.listar()
        achados: dict[int, str] = {}
        motivo: dict[int, str] = {}
        danificada: set[int] = set()
        por_comp: dict[str, set[int]] = {}
        for k, v in faltam.items():
            if ja.get(k, (None,))[0] == v and ja[k][1] == "pendente_tabwin":
                motivo[k] = ja[k][2]
                if "danificada" in (ja[k][2] or ""):
                    danificada.add(k)
            else:
                por_comp.setdefault(v, set()).add(k)
        partes = []

        def gravar_base(comp, cods, presentes, parte):
            if parte:
                self._acrescentar_recuperados([parte], cods)
                parte.unlink(missing_ok=True)
            with self.arm.transacao(c):
                for k in cods:
                    if k in presentes:
                        c.execute("INSERT OR REPLACE INTO cnes_procurado VALUES (?, ?, ?, ?, ?)",
                                  (k, comp, "base", f"base completa do CNES de {comp[4:]}/{comp[:4]}", agora()))
                    else:
                        c.execute("INSERT OR REPLACE INTO cnes_procurado VALUES (?, ?, ?, ?, ?)",
                                  (k, comp, "pendente_tabwin", motivo[k], agora()))
        for comp in sorted(por_comp):
            cods = por_comp[comp]
            if comp not in bases:
                for k in cods:
                    motivo[k] = f"não há base completa do CNES publicada para {comp[4:]}/{comp[:4]}"
                gravar_base(comp, cods, set(), None)
                continue
            d = self.trabalho / f"rec_{comp}"
            try:
                baixar_competencia(self.ftp, comp, bases[comp], d)
                con = montar(d, comp, cods)
                presentes = {r[0] for r in con.execute("SELECT codigo FROM estab").fetchall()}
                parte = None
                if presentes:
                    parte = self.trabalho / f"rec_{comp}.parquet"
                    con.execute(f"COPY estab TO '{parte}' (FORMAT parquet)")
                con.close()
                for k in cods:
                    if k in presentes:
                        achados[k] = comp
                    else:
                        motivo[k] = f"ausente da base completa do CNES de {comp[4:]}/{comp[:4]}"
                gravar_base(comp, cods, presentes, parte)
                log.info("CNES: base %s: %s de %s encontrados", comp, len(presentes & cods), len(cods))
            except (ValueError, zlib.error, struct.error, FileNotFoundError) as e:
                log.warning("CNES: base %s danificada ou incompleta no FTP (%s)", comp, e)
                for k in cods:
                    motivo[k] = f"base completa do CNES de {comp[4:]}/{comp[:4]} danificada no FTP"
                    danificada.add(k)
                gravar_base(comp, cods, set(), None)
            finally:
                shutil.rmtree(d, ignore_errors=True)
        # não estão na base completa: arquivos do CNES do TabWin da mesma competência
        tw_origem: dict[int, tuple[str, str]] = {}
        # base da competência danificada: arquivos do TabWin da competência imediatamente anterior (regra do
        # usuário, 2026-11-27); base inexistente ou estabelecimento ausente dela: TabWin da mesma competência
        nao = {k: (_anterior(faltam[k]) if k in danificada else faltam[k]) for k in motivo}
        if nao:
            try:
                parte, tw_origem = self._tabwin(nao, ufs)
                if parte:
                    partes.append(parte)
            except Exception as e:  # noqa: BLE001 - sem o TabWin, ficam com o cadastro do TAB_SIH
                log.warning("CNES: consulta aos arquivos do TabWin falhou: %s", e)
        if partes:
            self._acrescentar_recuperados(partes, set(tw_origem))
            for p_ in partes:
                p_.unlink(missing_ok=True)
        with self.arm.transacao(c):
            for k, comp in faltam.items():
                if k in achados:
                    continue   # já gravado ao terminar a base
                if k in tw_origem:
                    org, det = tw_origem[k][0], f"{motivo[k]}; {tw_origem[k][1]}"
                else:
                    org, det = None, motivo.get(k)
                c.execute("INSERT OR REPLACE INTO cnes_procurado VALUES (?, ?, ?, ?, ?)", (k, comp, org, det, agora()))
        n_tw = sum(1 for o in tw_origem.values() if o[0] == "tabwin")
        n_cad = sum(1 for o in tw_origem.values() if o[0] == "tabwin_cadastro")
        log.info("CNES: %s ausentes da base atual: %s na base completa da competência do último registro, %s nos "
                 "arquivos do TabWin da mesma competência, %s só no cadastro do TabWin, %s em nenhum",
                 len(faltam), len(achados), n_tw, n_cad, len(faltam) - len(achados) - n_tw - n_cad)
        return {"procurados": len(faltam), "base": len(achados), "tabwin": n_tw, "tabwin_cadastro": n_cad,
                "nenhum": len(faltam) - len(achados) - n_tw - n_cad, "competencias": len(por_comp)}

    def _acrescentar_recuperados(self, partes: list[Path], substituir: set[int]) -> None:
        """Junta as linhas novas ao recuperados.parquet (troca as dos códigos em `substituir`)."""
        con = duckdb_conectar(4, 2)
        sel = []
        if self.arquivo_recuperados.exists():
            fora = ", ".join(map(str, substituir)) or "NULL"
            sel.append(f"SELECT * FROM read_parquet('{self.arquivo_recuperados}') WHERE codigo NOT IN ({fora})")
        sel += [f"SELECT * FROM read_parquet('{p}')" for p in partes]
        con.execute("CREATE TABLE estab AS " + " UNION ALL BY NAME ".join(sel))
        self._gravar(con, self.arquivo_recuperados)
        con.close()

    # ------------------------------------------------------------ arquivos do CNES do TabWin

    def _ftp_tabwin(self, caminho: str, destino: Path) -> bool:
        """Baixa um arquivo do FTP do CNES do TabWin; False se não existe."""
        f = ftplib.FTP(self.cfg["ftp"]["host"], timeout=120)
        try:
            f.login()
            d, nome = caminho.rsplit("/", 1)
            f.cwd(d)
            if nome not in f.nlst():
                return False
            destino.parent.mkdir(parents=True, exist_ok=True)
            tmp = destino.with_suffix(".parte")
            with open(tmp, "wb") as o:
                f.retrbinary(f"RETR {nome}", o.write, blocksize=1 << 20)
            os.replace(tmp, destino)
            return True
        finally:
            try:
                f.quit()
            except Exception:  # noqa: BLE001
                pass

    def _cadastro_tabwin(self, codigos: set[int]) -> dict[int, dict]:
        """Registros do CADGERBR.dbf (cadastro do TabWin, com os excluídos) dos códigos pedidos."""
        from .dbf import LeitorDBF
        d = self.trabalho / "tab_cnes"
        zipp = d / "TAB_CNES.zip"
        if not zipp.exists():
            if not self._ftp_tabwin(f"{TABWIN_FTP}/Auxiliar/TAB_CNES.zip", zipp):
                raise FileNotFoundError("TAB_CNES.zip não encontrado no FTP")
        alvo = d / "CADGERBR.dbf"
        if not alvo.exists():
            import zipfile
            with zipfile.ZipFile(zipp) as z:
                nome = next(n for n in z.namelist() if n.replace("\\", "/").lower().endswith("dbf/cadgerbr.dbf"))
                with z.open(nome) as src, open(alvo, "wb") as out:
                    shutil.copyfileobj(src, out)
        # o CADGERBR tem ~300 MB: lido em fluxo, só os registros dos códigos pedidos viram dicts
        out = {}
        with LeitorDBF(alvo) as lr:
            cab = lr.cabecalho
            cod, tam = cab.codificacao("cp850"), cab.tamanho_registro
            cn = next(c for c in cab.campos if c.nome == "CNES")
            for bloco, n in lr.registros():
                for i in range(n):
                    rec = bloco[i * tam:(i + 1) * tam]
                    if rec[:1] == b"*":
                        continue
                    v = rec[cn.deslocamento:cn.deslocamento + cn.tamanho].strip()
                    k = int(v) if v.isdigit() else None
                    if k in codigos:
                        s = rec.decode(cod, "replace")
                        out[k] = {c.nome: s[c.deslocamento:c.deslocamento + c.tamanho].strip() for c in cab.campos}
        return out

    def _ficha_tabwin(self, tipo: str, uf: str, comp: str, codigos: set[str] | None = None) -> list[dict]:
        """Registros de STUFAAMM ou LTUFAAMM (arquivos do CNES do TabWin) como dicts; com `codigos`
        (CNES com 7 dígitos), só os desses estabelecimentos (os arquivos inteiros não cabem na memória)."""
        from . import dbc as dbc_mod
        nome = f"{tipo}{uf}{comp[2:]}.dbc"
        p = self.trabalho / "tabwin" / nome
        if not p.exists() and not self._ftp_tabwin(f"{TABWIN_FTP}/Dados/{tipo}/{nome}", p):
            return []
        campos = [c[0] for c in dbc_mod.campos(p)[1]]
        tsv = p.with_suffix(".tsv")
        try:
            dbc_mod.para_tsv(p, tsv, None, "cp850")
            txt = tsv.read_text(encoding="utf-8")
        finally:
            tsv.unlink(missing_ok=True)
        i = campos.index("CNES") if codigos is not None and "CNES" in campos else None
        return [dict(zip(campos, (None if v == "\\N" else v.strip() for v in ln.split("\t"))))
                for ln in txt.splitlines() if ln and (i is None or ln.split("\t")[i].strip() in codigos)]

    def _tabwin(self, faltam: dict[int, str], ufs: dict[int, str | None]) -> tuple[Path | None, dict[int, tuple[str, str]]]:
        """Monta as linhas dos estabelecimentos ausentes da base completa a partir dos arquivos do TabWin."""
        cad = self._cadastro_tabwin(set(faltam))
        from .dominios import UF_SIGLA as sigla   # código IBGE da UF -> sigla
        # descrições dos códigos: as da base atual do CNES (mesmas tabelas de domínio)
        con = duckdb_conectar(4, 2)
        cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM '{self.arquivo_atual}'").fetchall()]
        def mapa(cod, ds):
            return dict(con.execute(f"SELECT DISTINCT {cod}, {ds} FROM '{self.arquivo_atual}' WHERE {cod} IS NOT NULL "
                                    f"AND {ds} IS NOT NULL").fetchall())
        m_tu, m_nj = mapa("tp_unidade", "ds_tipo_unidade"), mapa("co_natureza_jur", "ds_natureza_jur")
        m_ae, m_ge = mapa("co_atividade_ensino", "ds_atividade_ensino"), mapa("tp_gestao", "ds_gestao")
        fichas: dict[tuple[str, str], dict] = {}
        quer = {f"{k:07d}" for k in faltam}
        linhas, origem = [], {}
        for k, comp in sorted(faltam.items()):
            r = cad.get(k)
            uf = ufs.get(k) or (sigla.get(int(r["CODUFMUN"][:2])) if r and (r.get("CODUFMUN") or "")[:2].isdigit() else None)
            st = None
            if uf:
                if (uf, comp) not in fichas:
                    fichas[(uf, comp)] = {x["CNES"]: x for x in self._ficha_tabwin("ST", uf, comp, quer)}
                    log.info("CNES: arquivo do TabWin ST %s %s lido (%s dos procurados)", uf, comp, len(fichas[(uf, comp)]))
                st = fichas[(uf, comp)].get(f"{k:07d}")
            if st is None and r is None:
                continue
            nn = lambda v: v if v not in (None, "", "00000000000000") else None
            mun = (st or {}).get("CODUFMUN") or (r or {}).get("CODUFMUN")
            raz = re.sub(r"^(CNPJ|CPF) [\d./-]+-", "", (r or {}).get("RAZ_SOCI") or "") or None
            linha = {c_: None for c_ in cols}
            linha.update(codigo=k, nome=(r or {}).get("FANTASIA") or None, no_razao_social=raz,
                         co_municipio=int(mun) if mun and mun.isdigit() else None,
                         no_mantenedora=(r or {}).get("RSOC_MAN") or None,
                         competencia_cnes=dt.date(int(comp[:4]), int(comp[4:]), 1), ativo=False)
            if mun and mun[:2].isdigit():
                linha.update(uf_codigo=int(mun[:2]), uf_sigla=sigla.get(int(mun[:2])))
            if st:
                st = {k_: (v or None) for k_, v in st.items()}
                pf = st.get("PF_PJ")
                linha.update(tp_pfpj=pf, ds_pfpj={"1": "Pessoa física", "3": "Pessoa jurídica"}.get(pf),
                             nivel_dep=st.get("NIV_DEP"), ds_nivel_dep={"1": "Individual", "3": "Mantida"}.get(st.get("NIV_DEP")),
                             nu_proprietario=nn(st.get("CPF_CNPJ")) or nn(st.get("CNPJ_MAN")),
                             no_proprietario=raz if nn(st.get("CPF_CNPJ")) else
                             ((r or {}).get("RSOC_MAN") or None) if nn(st.get("CNPJ_MAN")) else None,
                             co_natureza_jur=st.get("NAT_JUR"), ds_natureza_jur=m_nj.get(st.get("NAT_JUR")),
                             tp_unidade=st.get("TP_UNID"), ds_tipo_unidade=m_tu.get(st.get("TP_UNID")),
                             co_atividade_ensino=st.get("ATIVIDAD"), ds_atividade_ensino=m_ae.get(st.get("ATIVIDAD")),
                             tp_gestao=st.get("TPGESTAO"), ds_gestao=m_ge.get(st.get("TPGESTAO")))
                origem[k] = ("tabwin", f"arquivo do CNES do TabWin (ST) de {comp[4:]}/{comp[:4]} e cadastro CADGERBR")
                linha["origem_cadastro"] = f"CNES, arquivo do TabWin (ST) de {comp[4:]}/{comp[:4]}"
            else:
                origem[k] = ("tabwin_cadastro", f"só no cadastro do TabWin (CADGERBR); sem ficha ST de {comp[4:]}/{comp[:4]}")
                linha["origem_cadastro"] = "CNES, cadastro do TabWin (CADGERBR)"
            linhas.append(linha)
        if not linhas:
            return None, origem
        con.execute(f"CREATE TABLE tw AS SELECT *, NULL::VARCHAR AS origem_cadastro FROM '{self.arquivo_atual}' LIMIT 0")
        nomes = cols + ["origem_cadastro"]
        con.executemany(f"INSERT INTO tw VALUES ({', '.join('?' * len(nomes))})", [[l[n] for n in nomes] for l in linhas])
        parte = self.trabalho / "rec_tabwin.parquet"
        con.execute(f"COPY tw TO '{parte}' (FORMAT parquet)")
        con.close()
        return parte, origem
