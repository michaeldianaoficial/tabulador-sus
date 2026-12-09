# SPDX-License-Identifier: AGPL-3.0-or-later
"""Taxa de ocupação de leitos SUS por estabelecimento, modalidade do leito e mês (fato sih.ocupacao).

Pedido do usuário em 2026-12-04: ocupação dos leitos SUS do CNES por modalidade (geral, obstetrícia,
pediatria, longa permanência, psiquiatria, UTI adulto/pediátrica/neonatal, cuidados intermediários,
unidade coronariana, hospital-dia). Em 2026-12-06 o usuário levou os leitos de queimado pediátrico para a
pediatria e criou a modalidade de suporte ventilatório pulmonar (covid-19): as modalidades da ocupação deixaram
de ser iguais aos grupos de leitos do cadastro do CNES (cnes.LEITOS).

Taxa de ocupação = pacientes-dia ÷ leitos-dia × 100, calculada depois de agregar (soma ÷ soma).

- Leitos: arquivos mensais de leitos do CNES do TabWin (FTP /dissemin/publicos/CNES/200508_/Dados/LT,
  LTUFAAMM.dbc: leitos existentes e SUS por estabelecimento e tipo de leito), guardados em
  fatos/cnes_leitos/ano_arquivo=AAAA/uf_arquivo=UF/LTUFAAMM.parquet. O mês de competência do CNES é o
  mesmo da competência da AIH (mês de processamento).
- Pacientes-dia das unidades intensivas e intermediárias: diárias cobradas no SP (grupo 08.02.01, campo
  SP_QT_PROC: cada diária tem uma linha por tipo de valor, e só a primeira traz a quantidade),
  por tipo de unidade.
- Pacientes-dia dos demais leitos: dias de permanência da AIH (RD.dias_perm, no mínimo 1), menos os dias
  em unidades intensivas e intermediárias dessa AIH, na modalidade dada pela especialidade do leito
  (RD.espec).
- Internações: AIH com dias na modalidade (as AIH de longa permanência, IDENT = 5, não contam como
  internação nos leitos comuns: são continuação de uma internação).

Ressalva: o SIH registra a AIH no mês de processamento; uma permanência longa conta inteira no mês em que
foi apresentada. A taxa anual é mais estável que a mensal.
"""
from __future__ import annotations

import calendar
import datetime as dt
import ftplib
import logging
import os
import tempfile
import time
from pathlib import Path

import duckdb

from .armazem import Armazem, agora
from .recursos import duckdb_conectar

log = logging.getLogger("tabsus.ocupacao")

ESQUEMA, NOME = "sih", "ocupacao"
TABELA_LEITOS = "cnes_leitos"
LT_FTP = "/dissemin/publicos/CNES/200508_/Dados/LT"
VERSAO = "2026-12-06.2"   # muda a regra de cálculo → todos os anos são refeitos
FONTE = "DATASUS — SIH/SUS (RD e SP) e CNES (leitos)"

# modalidades = grupos de leitos do CNES (mesma ordem de cnes.LEITOS); código, nome do grupo, descrição, tipo
MODALIDADES = [
    (1, "leitos", "Geral (clínica, cirúrgica e outras especialidades)", "Internação"),
    (2, "leitos_obstetricia", "Obstetrícia", "Internação"),
    (3, "leitos_pediatria", "Pediatria", "Internação"),
    (4, "leitos_longa_permanencia", "Longa permanência (crônicos e reabilitação)", "Internação"),
    (5, "leitos_psiquiatria", "Psiquiatria", "Internação"),
    (6, "uti_adulto", "UTI adulto", "Terapia intensiva"),
    (7, "uti_pediatrica", "UTI pediátrica", "Terapia intensiva"),
    (8, "uti_neonatal", "UTI neonatal", "Terapia intensiva"),
    (9, "unidade_intermediaria_adulto", "Cuidados intermediários adulto", "Cuidados intermediários"),
    (10, "unidade_intermediaria_pediatrica", "Cuidados intermediários pediátrico", "Cuidados intermediários"),
    (11, "unidade_intermediaria_neonatal", "Cuidados intermediários neonatal", "Cuidados intermediários"),
    (12, "unidade_coronariana", "Unidade coronariana", "Terapia intensiva"),
    (13, "leitos_hospital_dia", "Hospital-dia", "Hospital-dia"),
    (14, "suporte_ventilatorio", "Suporte ventilatório pulmonar (covid-19)", "Cuidados intermediários"),
]
INTENSIVAS = {6, 7, 8, 9, 10, 11, 12, 14}   # pacientes-dia pelas diárias do SP
HOSPITAL_DIA = 13

# tipo de leito do CNES (CODLEITO) → modalidade
_LEITOS_MODALIDADE = {
    1: "01 02 03 04 05 06 08 09 11 12 13 14 15 16 67 90 31 32 33 35 36 37 38 40 41 42 44 46 66 87 88 49 84",
    2: "10 43",
    3: "45 68 89 91",                       # pediatria clínica e cirúrgica, queimado pediátrico clínico e cirúrgico
    4: "34 48",
    5: "47",
    6: "51 74 75 76 83",
    7: "52 77 78 79",
    8: "80 81 82",
    9: "64 95",
    10: "94",
    11: "65 92 93",
    12: "85 86",
    13: "07 69 70 71 72 73",
    14: "96",
}
CODLEITO = {int(c): m for m, cods in _LEITOS_MODALIDADE.items() for c in cods.split()}

# especialidade do leito da AIH (RD.espec, LEITOS.CNV do TAB_SIH) → modalidade; sem correspondência → geral
ESPEC = {
    1: 1, 3: 1, 6: 1, 84: 1, 87: 1, 88: 1, 90: 1,   # cirúrgico, clínico, tisiologia, acolhimento noturno,
    2: 2,                                            # saúde mental clínico, queimado adulto
    7: 3, 89: 3, 91: 3,                              # pediátrico, queimado pediátrico clínico e cirúrgico
    4: 4, 8: 4,                                      # crônicos, reabilitação
    5: 5,
    9: 13, 10: 13, 11: 13, 12: 13, 13: 13, 14: 13,   # leito-dia
    51: 6, 74: 6, 75: 6, 76: 6, 83: 6, 52: 7, 77: 7, 78: 7, 79: 7, 80: 8, 81: 8, 82: 8,
    64: 9, 95: 9, 94: 10, 65: 11, 92: 11, 93: 11, 85: 12, 86: 12, 96: 14,
    17: 6,   # UTI em hospital de campanha (covid-19, 2020–2022; informado pelo usuário): diárias 08.02.01.029-6/030-0
}

# diárias do SP (SIGTAP 08.02.01) → modalidade intensiva ou intermediária
DIARIAS = {
    802010083: 6, 802010091: 6, 802010105: 6, 802010113: 6, 802010296: 6, 802010350: 6,   # UTI adulto I/II/III,
    802010075: 7, 802010148: 7, 802010156: 7, 802010300: 7,                                 # queimados, SRAG, pós-cirúrgica
    802010121: 8, 802010130: 8, 802010164: 8,
    802010369: 9,                                                   # intermediário adulto
    802010288: 10,                                                  # intermediário pediátrico
    802010067: 11, 802010237: 11, 802010245: 11,                    # intermediário neonatal, UCINCo, UCINCa
    802010210: 12, 802010229: 12,
    802010318: 14, 802010326: 14,                                   # suporte ventilatório pulmonar adulto e pediátrico
}

# tipos de leito do CNES (Esp_leit.CNV do TAB_CNES, por extenso; 51, 52 e 96 do cadastro do CNES): nome e tipo
TIPOS_LEITO = {
    1: ("Bucomaxilofacial", "Cirúrgico"), 2: ("Cardiologia", "Cirúrgico"), 3: ("Cirurgia geral", "Cirúrgico"),
    4: ("Endocrinologia", "Cirúrgico"), 5: ("Gastroenterologia", "Cirúrgico"), 6: ("Ginecologia", "Cirúrgico"),
    7: ("Cirúrgico, diagnóstico ou terapêutico", "Hospital-dia"), 8: ("Nefrologia e urologia", "Cirúrgico"),
    9: ("Neurocirurgia", "Cirúrgico"), 10: ("Obstetrícia cirúrgica", "Obstétrico"), 11: ("Oftalmologia", "Cirúrgico"),
    12: ("Oncologia", "Cirúrgico"), 13: ("Ortopedia e traumatologia", "Cirúrgico"),
    14: ("Otorrinolaringologia", "Cirúrgico"), 15: ("Plástica", "Cirúrgico"), 16: ("Torácica", "Cirúrgico"),
    31: ("Aids", "Clínico"), 32: ("Cardiologia", "Clínico"), 33: ("Clínica geral", "Clínico"),
    34: ("Crônicos", "Outras especialidades"), 35: ("Dermatologia", "Clínico"), 36: ("Geriatria", "Clínico"),
    37: ("Hansenologia", "Clínico"), 38: ("Hematologia", "Clínico"), 40: ("Nefrologia e urologia", "Clínico"),
    41: ("Neonatologia", "Clínico"), 42: ("Neurologia", "Clínico"), 43: ("Obstetrícia clínica", "Obstétrico"),
    44: ("Oncologia", "Clínico"), 45: ("Pediatria clínica", "Pediátrico"), 46: ("Pneumologia", "Clínico"),
    47: ("Psiquiatria", "Outras especialidades"), 48: ("Reabilitação", "Outras especialidades"),
    49: ("Pneumologia sanitária", "Outras especialidades"),
    51: ("UTI tipo II adulto: síndrome respiratória aguda grave (covid-19)", "Complementar"),
    52: ("UTI tipo II pediátrica: síndrome respiratória aguda grave (covid-19)", "Complementar"),
    64: ("Unidade intermediária", "Complementar"), 65: ("Unidade intermediária neonatal", "Complementar"),
    66: ("Unidade de isolamento", "Complementar"), 67: ("Transplante", "Cirúrgico"),
    68: ("Pediatria cirúrgica", "Pediátrico"), 69: ("Aids", "Hospital-dia"), 70: ("Fibrose cística", "Hospital-dia"),
    71: ("Intercorrência pós-transplante", "Hospital-dia"), 72: ("Geriatria", "Hospital-dia"),
    73: ("Saúde mental", "Hospital-dia"), 74: ("UTI adulto tipo I", "Complementar"),
    75: ("UTI adulto tipo II", "Complementar"), 76: ("UTI adulto tipo III", "Complementar"),
    77: ("UTI pediátrica tipo I", "Complementar"), 78: ("UTI pediátrica tipo II", "Complementar"),
    79: ("UTI pediátrica tipo III", "Complementar"), 80: ("UTI neonatal tipo I", "Complementar"),
    81: ("UTI neonatal tipo II", "Complementar"), 82: ("UTI neonatal tipo III", "Complementar"),
    83: ("UTI de queimados", "Complementar"), 84: ("Acolhimento noturno", "Outras especialidades"),
    85: ("Unidade coronariana tipo II", "Complementar"), 86: ("Unidade coronariana tipo III", "Complementar"),
    87: ("Saúde mental", "Clínico"), 88: ("Queimado adulto", "Clínico"), 89: ("Queimado pediátrico", "Clínico"),
    90: ("Queimado adulto", "Cirúrgico"), 91: ("Queimado pediátrico", "Cirúrgico"),
    92: ("Unidade de cuidados intermediários neonatal convencional", "Complementar"),
    93: ("Unidade de cuidados intermediários neonatal canguru", "Complementar"),
    94: ("Unidade de cuidados intermediários pediátrico", "Complementar"),
    95: ("Unidade de cuidados intermediários adulto", "Complementar"),
    96: ("Suporte ventilatório pulmonar (covid-19)", "Complementar"),
}
assert set(TIPOS_LEITO) == set(CODLEITO), "tipo de leito do CNES sem nome"

CONTROLE_SQL = """
CREATE TABLE IF NOT EXISTS leitos_carga (
    arquivo TEXT PRIMARY KEY, uf TEXT NOT NULL, competencia TEXT NOT NULL,
    tamanho INTEGER, data_ftp TEXT, linhas INTEGER, carregado_em TEXT
);
CREATE TABLE IF NOT EXISTS ocupacao_carga (
    ano INTEGER PRIMARY KEY, assinatura TEXT, linhas INTEGER, gerado_em TEXT, segundos REAL
);
"""

COMENTARIOS = {
    "ano_arquivo": "Ano da competência (mês de processamento da AIH e do cadastro do CNES).",
    "uf_arquivo": "UF do estabelecimento. Ver sih_aux.uf_arquivo_unidades_federacao",
    "competencia": "Mês de competência: processamento da AIH (SIH) e cadastro dos leitos (CNES).",
    "cnes": "Estabelecimento de saúde. Ver sih_aux.cnes_estabelecimentos",
    "munic_mov": "Município do estabelecimento (IBGE 6 dígitos). Ver sih_aux.munic_mov_municipios",
    "modalidade": "Modalidade do leito (grupos de tipos de leito do CNES). Ver sih_aux.ocupacao_modalidades",
    "pacientes_dia": "Pacientes-dia: dias de internação na modalidade (diárias do SP nas unidades intensivas e "
                     "intermediárias; nos demais leitos, dias de permanência da AIH menos esses dias).",
    "internacoes": "Internações (AIH) com dias na modalidade; AIH de longa permanência não contam nos leitos comuns.",
    "leitos_sus": "Leitos SUS da modalidade no CNES no mês.",
    "leitos_existentes": "Leitos existentes (SUS e não SUS) da modalidade no CNES no mês.",
    "dias_mes": "Dias do mês de competência.",
    "leitos_dia_sus": "Leitos-dia SUS: leitos SUS × dias do mês.",
    "leitos_dia_existentes": "Leitos-dia existentes: leitos existentes × dias do mês.",
}
TIPOS = {"ano_arquivo": "smallint", "uf_arquivo": "character", "competencia": "date", "cnes": "integer",
         "munic_mov": "integer", "modalidade": "smallint", "pacientes_dia": "bigint", "internacoes": "bigint",
         "leitos_sus": "integer", "leitos_existentes": "integer", "dias_mes": "smallint",
         "leitos_dia_sus": "bigint", "leitos_dia_existentes": "bigint"}


def _duck(threads: int = 6, memoria_gb: float = 4) -> duckdb.DuckDBPyConnection:
    from .config import DADOS
    tmp = DADOS / "tmp" / "duckdb"
    tmp.mkdir(parents=True, exist_ok=True)
    return duckdb_conectar(threads, memoria_gb, temp_directory=str(tmp), preserve_insertion_order=False)


# ------------------------------------------------------------------ leitos do CNES (LT)

class _Ftp:
    """Uma conexão reaproveitada, refeita a cada falha."""

    def __init__(self, host: str):
        self.host, self.f = host, None

    def con(self) -> ftplib.FTP:
        if self.f is None:
            self.f = ftplib.FTP(self.host, timeout=120)
            self.f.login()
            self.f.cwd(LT_FTP)
        return self.f

    def descartar(self):
        try:
            if self.f:
                self.f.close()
        except Exception:  # noqa: BLE001
            pass
        self.f = None

    def listar(self) -> dict[str, tuple[int, str]]:
        for tent in range(6):
            try:
                linhas: list[str] = []
                self.con().retrlines("LIST", linhas.append)
                out = {}
                for ln in linhas:
                    p = ln.split()
                    if len(p) >= 4 and p[-1].upper().startswith("LT") and p[-1].lower().endswith(".dbc"):
                        out[p[-1]] = (int(p[2]), f"{p[0]} {p[1]}")
                return out
            except Exception as e:  # noqa: BLE001
                log.info("LT: listagem falhou (%s); nova tentativa", e)
                self.descartar()
                time.sleep(10 * (tent + 1))
        raise RuntimeError("não foi possível listar os arquivos de leitos do CNES no FTP")

    def baixar(self, nome: str, destino: Path) -> None:
        for tent in range(6):
            try:
                tmp = destino.with_suffix(".parte")
                with open(tmp, "wb") as o:
                    self.con().retrbinary(f"RETR {nome}", o.write, blocksize=1 << 20)
                os.replace(tmp, destino)
                return
            except Exception as e:  # noqa: BLE001
                log.info("LT: %s falhou (%s); nova tentativa", nome, e)
                self.descartar()
                time.sleep(10 * (tent + 1))
        raise RuntimeError(f"não foi possível baixar {nome}")


def _competencias(ano_min: int, ano_max: int) -> set[str]:
    return {f"{a % 100:02d}{m:02d}" for a in range(ano_min, ano_max + 1) for m in range(1, 13)}


def atualizar_leitos(arm: Armazem, cfg, ano_min: int, ano_max: int) -> dict:
    """Baixa e converte os LTUFAAMM.dbc novos ou alterados no FTP (mesmo tamanho e data = já carregado)."""
    from . import dbc as dbc_mod
    ftp = _Ftp(cfg["ftp"]["host"])
    comps = _competencias(ano_min, ano_max)
    with arm.conectar() as c:
        c.executescript(CONTROLE_SQL)
        feitos = {r["arquivo"]: (r["tamanho"], r["data_ftp"]) for r in c.execute("SELECT * FROM leitos_carga")}
    lista = {n: v for n, v in ftp.listar().items() if len(n) == 12 and n[4:8] in comps}
    fila = sorted((n for n, v in lista.items() if feitos.get(n) != v), key=lambda n: (n[6:8], n[4:6]), reverse=True)
    log.info("LT: %d arquivo(s) de leitos no FTP em %d–%d; %d novo(s) ou alterado(s)", len(lista), ano_min, ano_max, len(fila))
    con = _duck(threads=2, memoria_gb=1)
    n_ok = 0
    with tempfile.TemporaryDirectory(dir=arm.raiz) as tmpd:
        for i, nome in enumerate(fila, 1):
            uf, aa, mm = nome[2:4].upper(), int(nome[4:6]), int(nome[6:8])
            ano = 2000 + aa
            dbc = Path(tmpd) / nome
            ftp.baixar(nome, dbc)
            tsv = Path(tmpd) / "lt.tsv"
            dbc_mod.para_tsv(dbc, tsv, None, "cp850", cabecalho=True)
            destino = arm.dir_fato(TABELA_LEITOS) / f"ano_arquivo={ano}" / f"uf_arquivo={uf}" / f"{nome[:-4].upper()}.parquet"
            destino.parent.mkdir(parents=True, exist_ok=True)
            parte = destino.with_suffix(".parte")
            con.execute(f"""COPY (
                SELECT make_date({ano}, {mm}, 1) AS competencia, try_cast(CNES AS INTEGER) AS cnes,
                       try_cast(CODUFMUN AS INTEGER) AS munic, try_cast(TP_LEITO AS SMALLINT) AS tp_leito,
                       try_cast(CODLEITO AS SMALLINT) AS codleito, try_cast(QT_EXIST AS INTEGER) AS qt_exist,
                       try_cast(QT_SUS AS INTEGER) AS qt_sus
                FROM read_csv('{tsv}', delim = '\t', header = true, all_varchar = true, nullstr = '\\N', quote = '')
                WHERE try_cast(CNES AS INTEGER) IS NOT NULL
            ) TO '{parte}' (FORMAT parquet, COMPRESSION zstd)""")
            os.replace(parte, destino)
            linhas = con.execute(f"SELECT count(*) FROM read_parquet('{destino}')").fetchone()[0]
            dbc.unlink()
            with arm.conectar() as c:
                c.execute("INSERT OR REPLACE INTO leitos_carga VALUES (?, ?, ?, ?, ?, ?, ?)",
                          (nome, uf, f"{ano}{mm:02d}", lista[nome][0], lista[nome][1], linhas, agora()))
            n_ok += 1
            if i % 100 == 0:
                log.info("LT: %d de %d arquivos", i, len(fila))
    ftp.descartar()
    return {"arquivos_ftp": len(lista), "carregados": n_ok}


# ------------------------------------------------------------------ fato de ocupação

def _assinatura(arm: Armazem, ano: int) -> str:
    """Muda se algum Parquet do ano (RD, SP, leitos) mudou ou se a regra de cálculo mudou."""
    partes = [VERSAO]
    for t in ("rd", "sp", TABELA_LEITOS):
        d = arm.dir_fato(t) / f"ano_arquivo={ano}"
        arqs = sorted(d.glob("uf_arquivo=*/*.parquet")) if d.is_dir() else []
        partes.append(f"{t}:{len(arqs)}:{max((p.stat().st_mtime_ns for p in arqs), default=0)}")
    return "|".join(partes)


def _valores(d: dict) -> str:
    return ", ".join(f"({k}, {v})" for k, v in d.items())


def construir_ano(arm: Armazem, ano: int, con: duckdb.DuckDBPyConnection) -> int:
    """Refaz fatos/ocupacao/ano_arquivo=AAAA/ocupacao.parquet a partir do RD, do SP e dos leitos do CNES."""
    rd = arm.dir_fato("rd") / f"ano_arquivo={ano}"
    if not rd.is_dir():
        return 0
    sp = arm.dir_fato("sp") / f"ano_arquivo={ano}"
    lt = arm.dir_fato(TABELA_LEITOS) / f"ano_arquivo={ano}"
    hive = "hive_partitioning = true, hive_types = {'ano_arquivo': SMALLINT, 'uf_arquivo': VARCHAR}"
    sp_sql = (f"SELECT s.uf_arquivo, s.n_aih, s.dt_saida, d.modalidade, sum(s.sp_qt_proc)::BIGINT AS dias "
              f"FROM read_parquet('{sp}/*/*.parquet', {hive}) s JOIN diarias d ON d.proc = s.sp_atoprof "
              f"WHERE s.sp_atoprof BETWEEN 802010000 AND 802019999 GROUP BY ALL") if sp.is_dir() else \
             "SELECT NULL::VARCHAR AS uf_arquivo, NULL::BIGINT AS n_aih, NULL::DATE AS dt_saida, NULL::SMALLINT AS modalidade, 0::BIGINT AS dias WHERE false"
    lt_sql = (f"SELECT l.uf_arquivo, l.competencia, l.cnes, any_value(l.munic) AS munic, c.modalidade, "
              f"sum(l.qt_sus)::INTEGER AS leitos_sus, sum(l.qt_exist)::INTEGER AS leitos_existentes "
              f"FROM read_parquet('{lt}/*/*.parquet', {hive}) l JOIN codleito c ON c.cod = l.codleito GROUP BY ALL") \
        if lt.is_dir() else \
        "SELECT NULL::VARCHAR AS uf_arquivo, NULL::DATE AS competencia, NULL::INTEGER AS cnes, NULL::INTEGER AS munic, " \
        "NULL::SMALLINT AS modalidade, 0 AS leitos_sus, 0 AS leitos_existentes WHERE false"
    con.execute(f"CREATE OR REPLACE TEMP TABLE diarias AS SELECT * FROM (VALUES {_valores(DIARIAS)}) t(proc, modalidade)")
    con.execute(f"CREATE OR REPLACE TEMP TABLE codleito AS SELECT * FROM (VALUES {_valores(CODLEITO)}) t(cod, modalidade)")
    con.execute(f"CREATE OR REPLACE TEMP TABLE espec AS SELECT * FROM (VALUES {_valores(ESPEC)}) t(espec, modalidade)")
    destino = arm.dir_fato(NOME) / f"ano_arquivo={ano}" / "ocupacao.parquet"
    destino.parent.mkdir(parents=True, exist_ok=True)
    parte = destino.with_suffix(".parte")
    con.execute(f"""COPY (
        WITH rd AS (
            SELECT r.uf_arquivo, r.n_aih, r.dt_saida, make_date(r.ano_cmpt, r.mes_cmpt, 1) AS competencia, r.cnes,
                   r.munic_mov, coalesce(e.modalidade, 1) AS modalidade, r.ident,
                   greatest(coalesce(r.dias_perm, 0), 1) AS dias
            FROM read_parquet('{rd}/*/*.parquet', {hive}) r LEFT JOIN espec e ON e.espec = r.espec
        ),
        sp AS ({sp_sql}),
        intens AS (SELECT uf_arquivo, n_aih, dt_saida, sum(dias) AS dias FROM sp GROUP BY ALL),
        uso AS (
            -- leitos comuns: permanência menos os dias em unidades intensivas e intermediárias
            SELECT r.uf_arquivo, r.competencia, r.cnes, r.munic_mov, r.modalidade,
                   greatest(r.dias - coalesce(i.dias, 0), 0) AS pacientes_dia,
                   (r.ident IS DISTINCT FROM 5 AND r.dias - coalesce(i.dias, 0) > 0)::INTEGER AS internacoes
            FROM rd r LEFT JOIN intens i USING (uf_arquivo, n_aih, dt_saida)
            UNION ALL
            SELECT r.uf_arquivo, r.competencia, r.cnes, r.munic_mov, s.modalidade, s.dias, 1
            FROM sp s JOIN rd r USING (uf_arquivo, n_aih, dt_saida)
        ),
        pac AS (
            SELECT uf_arquivo, competencia, cnes, any_value(munic_mov) AS munic_mov, modalidade,
                   sum(pacientes_dia)::BIGINT AS pacientes_dia, sum(internacoes)::BIGINT AS internacoes
            FROM uso GROUP BY uf_arquivo, competencia, cnes, modalidade
        ),
        lt AS ({lt_sql}),
        meses AS (SELECT DISTINCT uf_arquivo, competencia FROM rd),
        junto AS (
            SELECT coalesce(p.uf_arquivo, l.uf_arquivo) AS uf_arquivo, coalesce(p.competencia, l.competencia) AS competencia,
                   coalesce(p.cnes, l.cnes) AS cnes, coalesce(l.munic, p.munic_mov) AS munic_mov,
                   coalesce(p.modalidade, l.modalidade) AS modalidade,
                   coalesce(p.pacientes_dia, 0) AS pacientes_dia, coalesce(p.internacoes, 0) AS internacoes,
                   coalesce(l.leitos_sus, 0) AS leitos_sus, coalesce(l.leitos_existentes, 0) AS leitos_existentes
            FROM pac p FULL JOIN lt l ON l.uf_arquivo = p.uf_arquivo AND l.competencia = p.competencia
                                     AND l.cnes = p.cnes AND l.modalidade = p.modalidade
        )
        SELECT j.uf_arquivo, j.competencia, j.cnes::INTEGER AS cnes, j.munic_mov::INTEGER AS munic_mov,
               j.modalidade::SMALLINT AS modalidade, j.pacientes_dia::BIGINT AS pacientes_dia,
               j.internacoes::BIGINT AS internacoes, j.leitos_sus::INTEGER AS leitos_sus,
               j.leitos_existentes::INTEGER AS leitos_existentes, day(last_day(j.competencia))::SMALLINT AS dias_mes,
               (j.leitos_sus * day(last_day(j.competencia)))::BIGINT AS leitos_dia_sus,
               (j.leitos_existentes * day(last_day(j.competencia)))::BIGINT AS leitos_dia_existentes
        FROM junto j SEMI JOIN meses m ON m.uf_arquivo = j.uf_arquivo AND m.competencia = j.competencia
        WHERE j.pacientes_dia > 0 OR j.leitos_existentes > 0
        ORDER BY j.uf_arquivo, j.competencia, j.cnes, j.modalidade
    ) TO '{parte}' (FORMAT parquet, COMPRESSION zstd)""")
    os.replace(parte, destino)
    return con.execute(f"SELECT count(*) FROM read_parquet('{destino}')").fetchone()[0]


def atualizar(arm: Armazem, cfg, leitos: bool = True, forcar: bool = False) -> dict:
    """Atualiza os leitos do CNES (LT) e refaz os anos do fato de ocupação cujas entradas mudaram."""
    rd = cfg.conjunto("rd") if "rd" in cfg.get("conjuntos", {}) else cfg   # a ocupação acompanha o período do RD
    ano_min, ano_max = rd.ano_minimo, min(rd.ano_maximo, dt.date.today().year)
    res: dict = {}
    if leitos:
        try:
            res["leitos"] = atualizar_leitos(arm, cfg, ano_min, ano_max)
        except Exception as e:  # noqa: BLE001 - sem o FTP, refaz com os leitos já baixados
            log.warning("LT: leitos do CNES não atualizados (%s)", e)
            res["leitos_erro"] = str(e)
    with arm.conectar() as c:
        c.executescript(CONTROLE_SQL)
        feitas = {r["ano"]: r["assinatura"] for r in c.execute("SELECT ano, assinatura FROM ocupacao_carga")}
    con = _duck()
    refeitos = []
    for ano in range(ano_max, ano_min - 1, -1):
        ass = _assinatura(arm, ano)
        if not forcar and feitas.get(ano) == ass:
            continue
        t0 = time.time()
        n = construir_ano(arm, ano, con)
        seg = round(time.time() - t0, 1)
        log.info("ocupação %d: %d linhas em %.0f s", ano, n, seg)
        with arm.conectar() as c:
            c.execute("INSERT OR REPLACE INTO ocupacao_carga VALUES (?, ?, ?, ?, ?)", (ano, ass, n, agora(), seg))
        refeitos.append(ano)
    res["anos_refeitos"] = refeitos
    return res


# ------------------------------------------------------------------ BI

def disponivel(arm: Armazem) -> bool:
    return any(arm.dir_fato(NOME).glob("ano_arquivo=*/*.parquet"))


# colunas da view vindas do cadastro do CNES (as mesmas variáveis de estabelecimento do RD)
EXTRAS = {
    "nat_jur": ("smallint", "TRY_CAST(e.co_natureza_jur AS SMALLINT)",
                "Natureza jurídica do estabelecimento (cadastro do CNES). Ver sih_aux.nat_jur_naturezas"),
    "gestao": ("smallint", "CASE e.tp_gestao WHEN 'M' THEN 1 WHEN 'E' THEN 2 END",
               "Tipo de gestão do estabelecimento (cadastro do CNES: municipal ou estadual; a gestão dupla fica sem "
               "informação). Ver sih_aux.gestao_tipos"),
}


def colunas_fato() -> list[dict]:
    return ([{"nome": c, "tipo": t, "comentario": COMENTARIOS.get(c, ""), "expr": None} for c, t in TIPOS.items()]
            + [{"nome": c, "tipo": t, "comentario": com, "expr": None} for c, (t, _e, com) in EXTRAS.items()])


def sql_visao(arm: Armazem, esquema_aux: str = "sih_aux") -> str:
    padrao = arm.dir_fato(NOME) / "ano_arquivo=*" / "*.parquet"
    cols = ", ".join(f"o.{c}" for c in TIPOS if c != "ano_arquivo")
    extras = ", ".join(f"{e} AS {c}" for c, (_t, e, _com) in EXTRAS.items())
    return (f'CREATE OR REPLACE VIEW "{ESQUEMA}"."{NOME}" AS SELECT o.ano_arquivo, {cols}, {extras} FROM '
            f"read_parquet('{padrao}', hive_partitioning = true, hive_types = {{'ano_arquivo': SMALLINT}}) o "
            f'LEFT JOIN "{esquema_aux}".cnes_estabelecimentos e ON e.codigo = o.cnes')


def contagens(arm: Armazem) -> dict[str, int]:
    """{"2025/BR": linhas} a partir do controle."""
    with arm.conectar() as c:
        c.executescript(CONTROLE_SQL)
        return {f"{a}/BR": int(n or 0) for a, n in c.execute("SELECT ano, linhas FROM ocupacao_carga WHERE linhas > 0")}


def atualizacao(arm: Armazem) -> tuple[str, str] | None:
    """(última geração ISO, última competência AAAA-MM-01)."""
    with arm.conectar() as c:
        c.executescript(CONTROLE_SQL)
        em = c.execute("SELECT max(gerado_em) FROM ocupacao_carga WHERE linhas > 0").fetchone()[0]
    if not em:
        return None
    ate = duckdb.connect().execute(f"SELECT max(competencia)::VARCHAR FROM read_parquet('{arm.dir_fato(NOME)}/ano_arquivo=*/*.parquet')").fetchone()[0]
    return em, ate


def modelo_bi(arm: Armazem) -> dict:
    if not disponivel(arm):
        return {"fatos": {}, "metricas": [], "derivadas": []}
    f = f"{ESQUEMA}.{NOME}"
    fatos = {f: {
        "sistema": "SIH", "fonte": FONTE, "rotulo": "Ocupação de leitos SUS (SIH × CNES)",
        "rotulo_curto": "Ocupação de leitos SUS (SIH × CNES)", "ocultar_registros": True,
        "registro": "Linhas (estabelecimento × modalidade × mês)",
        "descricao_registro": "Número de linhas da tabela de ocupação (estabelecimento × modalidade do leito × mês): "
                              "não é número de internações nem de leitos.",
        "valor_padrao": "taxa_ocupacao_sus", "linhas_por_segundo": 300_000_000,
        "equivalencias": {"competencia": "ano_arquivo"},
        "esconder": ["uf_arquivo", "competencia", "pacientes_dia", "internacoes", "leitos_sus", "leitos_existentes",
                     "dias_mes", "leitos_dia_sus", "leitos_dia_existentes"],
        # cadastro do CNES um nível acima (direto na pasta), como no RD e no PA
        "elevar": ["cnes"],
        # Estabelecimento e Local iguais aos do RD (natureza jurídica e gestão vêm do cadastro do CNES)
        "pastas": {"Leito": ["modalidade"], "Estabelecimento": ["cnes", "nat_jur", "gestao"], "Local": ["munic_mov"],
                   "Período": ["ano_arquivo", "competencia_mes"]},
        "rotulos": {"modalidade": "Modalidade do leito", "cnes": "Estabelecimento de saúde (CNES)",
                    "munic_mov": "Município do estabelecimento", "nat_jur": "Natureza jurídica",
                    "gestao": "Tipo de gestão do hospital", "ano_arquivo": "Ano da competência/processamento"},
    }}
    M = lambda i, r, t, d, **k: {"fato": f, "id": i, "rotulo": r, "tipo": t, "descricao": d, **k}  # noqa: E731
    # Portaria SAS/MS 312/2002: leito de hospital-dia é leito de observação, não de internação → fica fora das
    # taxas de internação e tem taxa própria (pedido do usuário em 2026-12-06)
    sem_hd = {"var": "modalidade", "op": "nao_em", "valores": [HOSPITAL_DIA]}
    so_hd = {"var": "modalidade", "op": "em", "valores": [HOSPITAL_DIA]}
    nota_hd = " Sem o hospital-dia, que tem taxa própria (Portaria SAS/MS 312/2002: leito de observação)."
    metricas = [
        M("taxa_ocupacao_sus", "Taxa de ocupação dos leitos SUS de internação (%)", "razao",
          "Pacientes-dia ÷ leitos-dia SUS × 100 (soma ÷ soma no recorte)." + nota_hd + " Acima de 100% indica leitos "
          "extras ou cadastro do CNES desatualizado. O SIH registra a AIH no mês de processamento: a taxa anual é "
          "mais estável.", numerador="pacientes_dia_internacao", denominador="leitos_dia_sus_internacao", fator=100),
        M("taxa_ocupacao_existentes", "Taxa de ocupação dos leitos existentes de internação por pacientes SUS (%)",
          "razao", "Pacientes-dia SUS ÷ leitos-dia existentes (SUS e não SUS) × 100." + nota_hd,
          numerador="pacientes_dia_internacao", denominador="leitos_dia_existentes_internacao", fator=100),
        M("taxa_ocupacao_hospital_dia", "Taxa de ocupação dos leitos SUS de hospital-dia (%)", "razao",
          "Pacientes-dia ÷ leitos-dia SUS × 100, só nos leitos de hospital-dia.",
          numerador="pacientes_dia_hospital_dia", denominador="leitos_dia_sus_hospital_dia", fator=100),
        M("pacientes_dia_internacao", "Pacientes-dia em leitos de internação", "soma",
          "Pacientes-dia sem o hospital-dia.", var="pacientes_dia", condicao=sem_hd),
        M("leitos_dia_sus_internacao", "Leitos-dia SUS de internação", "soma", "Leitos-dia SUS sem o hospital-dia.",
          var="leitos_dia_sus", condicao=sem_hd),
        M("leitos_dia_existentes_internacao", "Leitos-dia existentes de internação", "soma",
          "Leitos-dia existentes sem o hospital-dia.", var="leitos_dia_existentes", condicao=sem_hd),
        M("pacientes_dia_hospital_dia", "Pacientes-dia em hospital-dia", "soma", "Pacientes-dia nos leitos de hospital-dia.",
          var="pacientes_dia", condicao=so_hd),
        M("leitos_dia_sus_hospital_dia", "Leitos-dia SUS de hospital-dia", "soma", "Leitos-dia SUS de hospital-dia.",
          var="leitos_dia_sus", condicao=so_hd),
        M("pacientes_dia", "Pacientes-dia", "soma", COMENTARIOS["pacientes_dia"], var="pacientes_dia"),
        M("internacoes", "Internações (AIH) com dias na modalidade", "soma", COMENTARIOS["internacoes"], var="internacoes"),
        M("media_permanencia", "Média de permanência (dias)", "razao", "Pacientes-dia ÷ internações na modalidade.",
          numerador="pacientes_dia", denominador="internacoes"),
        M("leitos_dia_sus", "Leitos-dia SUS", "soma", COMENTARIOS["leitos_dia_sus"], var="leitos_dia_sus"),
        M("leitos_dia_existentes", "Leitos-dia existentes", "soma", COMENTARIOS["leitos_dia_existentes"], var="leitos_dia_existentes"),
        M("leitos_sus_medio", "Leitos SUS no CNES", "razao",
          "Leitos SUS cadastrados no CNES na modalidade. Num mês, é a quantidade do mês; em vários meses, a média "
          "mensal (soma dos meses ÷ meses do recorte).", numerador="soma_leitos_sus", denominador="meses"),
        M("leitos_existentes_medio", "Leitos existentes no CNES", "razao",
          "Leitos existentes (SUS e não SUS) cadastrados no CNES na modalidade. Num mês, é a quantidade do mês; em "
          "vários meses, a média mensal.", numerador="soma_leitos_existentes", denominador="meses"),
        M("soma_leitos_sus", "Leitos SUS somados mês a mês", "soma",
          "Leitos SUS do CNES somados mês a mês (base da média mensal).", var="leitos_sus"),
        M("soma_leitos_existentes", "Leitos existentes somados mês a mês", "soma",
          "Leitos existentes do CNES somados mês a mês (base da média mensal).", var="leitos_existentes"),
        M("meses", "Meses no recorte", "distintos", "Número de meses de competência distintos.", colunas=["competencia"]),
    ]
    derivadas = [{"fato": f, "id": "competencia_mes", "base": "competencia", "grao": "mes",
                  "rotulo": "Mês/Ano da competência/processamento", "descricao": "Mês de processamento da AIH e do cadastro dos leitos."}]
    return {"fatos": fatos, "metricas": metricas, "derivadas": derivadas}
