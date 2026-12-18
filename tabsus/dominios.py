# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tabelas auxiliares ("de domínio") construídas a partir dos arquivos DEF/CNV/DBF do TabWin.

Convenção de nomes: <coluna_da_tabela_de_dados>_<assunto>, ex.: munic_res_municipios.
Quando várias colunas compartilham o mesmo domínio, há UMA tabela física e as
demais colunas ganham VIEWS com o nome da convenção (ex.: munic_mov_municipios).

Princípios (não é uma cópia literal dos arquivos):
  * Uma linha por código, com as várias classificações como COLUNAS
    (ex.: o município traz UF, região, região de saúde, macrorregião, Amazônia
    Legal...; o CID traz capítulo, grupo, categoria, agravos, ICSAP...).
  * Faixas/agrupamentos do TabWin que são função de um número viram colunas
    calculadas ou tabelas de intervalo (idade -> idade_anos + idade_anos_faixas).
  * Chaves no MESMO tipo da coluna de dados (smallint/integer/bigint/text).
  * Todos os códigos efetivamente presentes nos dados entram na tabela (mesmo
    os não documentados, com descrição NULL), garantindo JOIN sem perdas.
"""
from __future__ import annotations

import copy
import csv
import datetime as dt
import json
import logging
import os
import re
import tempfile
import unicodedata
from pathlib import Path

import duckdb

from . import complementos, expansoes, referencias, schema
from .cnv import CnvIndex, parse_cnv, split_code_desc
from .dbf import LeitorDBF
from .textenc import melhor_codificacao
from .recursos import duckdb_conectar

log = logging.getLogger("tabsus")

# muda quando a lógica de construção muda (força a reconstrução na próxima sincronização)
VERSAO = "2026-12-07.2"   # CBO na estrutura oficial (5 níveis) e profissional de saúde do CNES; responsável pelo estabelecimento; cadastro do CNES sem leitos, abrangência e motivo da desativação; natureza jurídica acentuada; APS: atributos da CID-10; antes: SIGTAP: complexidade, financiamento, valores e exclusão; de-para dos tipos de leito da ocupação; APS: diagnóstico com a classificação, faixa etária e equipe; antes: especialidade do leito e modalidades da ocupação

UFS = {  # sigla -> código IBGE
    "RO": 11, "AC": 12, "AM": 13, "RR": 14, "PA": 15, "AP": 16, "TO": 17,
    "MA": 21, "PI": 22, "CE": 23, "RN": 24, "PB": 25, "PE": 26, "AL": 27, "SE": 28, "BA": 29,
    "MG": 31, "ES": 32, "RJ": 33, "SP": 35,
    "PR": 41, "SC": 42, "RS": 43,
    "MS": 50, "MT": 51, "GO": 52, "DF": 53,
}
UF_SIGLA = {v: k for k, v in UFS.items()}
# grandes grupos da Tabela de Natureza Jurídica (CONCLA/IBGE)
GRUPOS_CONCLA = {1: "Administração Pública", 2: "Entidades Empresariais", 3: "Entidades sem Fins Lucrativos",
                 4: "Pessoas Físicas", 5: "Organizações Internacionais e Outras Instituições Extraterritoriais"}

# ---------------------------------------------------------------- leitura


class Aux:
    """Arquivos do pacote TAB_SIH (DEF/CNV/DBF), com busca sem diferenciar maiúsculas."""

    def __init__(self, base: Path):
        self.base = base
        self.files = {p.name.lower(): p for p in base.rglob("*") if p.is_file()}
        self._cnv: dict[str, CnvIndex] = {}
        self._dbf: dict[str, list[dict]] = {}
        self.usados: set[str] = set()

    def path(self, name: str) -> Path | None:
        return self.files.get(name.lower())

    def cnv(self, name: str) -> CnvIndex | None:
        key = name.lower()
        if key not in self._cnv:
            p = self.path(name)
            self._cnv[key] = CnvIndex(parse_cnv(p)) if p else None
            if p:
                self.usados.add(p.name)
        return self._cnv[key]

    def dbf(self, name: str) -> list[dict]:
        """Registros do DBF como dicts {CAMPO: texto sem espaços | None}. A codificação é detectada
        pelo conteúdo (o TAB_SIH mistura CP850 e CP1252)."""
        key = name.lower()
        if key not in self._dbf:
            p = self.path(name)
            if not p:
                self._dbf[key] = []
                return []
            self.usados.add(p.name)
            with LeitorDBF(p) as lr:
                cab = lr.cabecalho
                r = cab.tamanho_registro
                brutos = [rec for bloco, n in lr.registros() for k in range(n)
                          if (rec := bloco[k * r:(k + 1) * r])[:1] != b"*"]
            enc = melhor_codificacao(b"".join(brutos))
            rows = []
            for rec in brutos:
                d = {}
                for c in cab.campos:
                    v = rec[c.deslocamento:c.deslocamento + c.tamanho].decode(enc, "replace").replace("\x00", "").strip()
                    d[c.nome] = v or None
                rows.append(d)
            self._dbf[key] = rows
        return self._dbf[key]


def _num(code, tipo):
    """Converte o código para o tipo da coluna; None se não couber."""
    if code is None:
        return None
    c = str(code).strip()
    if tipo == "text":
        return c or None
    if not c.isdigit():
        return None
    v = int(c)
    lim = {"smallint": 32767, "integer": 2147483647, "bigint": 9223372036854775807}[tipo]
    return v if v <= lim else None


def _limpa(desc: str | None, code: str) -> str | None:
    """Remove o código repetido no início da descrição ('01 Eletivo' -> 'Eletivo')."""
    if not desc:
        return None
    for pref in (code, code.lstrip("0") or "0"):
        if desc.startswith(pref) and len(desc) > len(pref) and desc[len(pref)] in " -.":
            return desc[len(pref):].lstrip(" -.").strip() or desc
    return desc


def _semcodigo(desc: str | None) -> str | None:
    return split_code_desc(desc)[1] if desc else desc


_ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50}


def _roman(s: str) -> int | None:
    s = s.strip(". ").upper()
    if not s or any(ch not in _ROMAN for ch in s):
        return None
    tot = 0
    for i, ch in enumerate(s):
        v = _ROMAN[ch]
        tot += -v if i + 1 < len(s) and _ROMAN[s[i + 1]] > v else v
    return tot


# especialidade do leito (LEITOS.CNV): grafia corrigida (acentos, maiúsculas, siglas por extenso)
ESPEC_DESCRICOES = {
    1: "Cirúrgico", 2: "Obstétrico", 3: "Clínico", 4: "Crônicos", 5: "Psiquiatria",
    6: "Pneumologia sanitária (tisiologia)", 7: "Pediátrico", 8: "Reabilitação",
    17: "UTI em hospital de campanha (covid-19)",   # sem descrição no LEITOS.CNV; informado pelo usuário em 2026-12-06
    9: "Leito-dia cirúrgico", 10: "Leito-dia aids", 11: "Leito-dia fibrose cística",
    12: "Leito-dia intercorrência pós-transplante", 13: "Leito-dia geriatria", 14: "Leito-dia saúde mental",
    51: "UTI adulto tipo II COVID-19", 52: "UTI pediátrica tipo II COVID-19", 64: "Unidade intermediária",
    65: "Unidade intermediária neonatal", 74: "UTI tipo I", 75: "UTI adulto tipo II", 76: "UTI adulto tipo III",
    77: "UTI infantil tipo I", 78: "UTI infantil tipo II", 79: "UTI infantil tipo III", 80: "UTI neonatal tipo I",
    81: "UTI neonatal tipo II", 82: "UTI neonatal tipo III", 83: "UTI de queimados", 84: "Acolhimento noturno",
    85: "Unidade coronariana tipo II", 86: "Unidade coronariana tipo III", 87: "Saúde mental (clínico)",
    88: "Queimado adulto (clínico)", 89: "Queimado pediátrico (clínico)", 90: "Queimado adulto (cirúrgico)",
    91: "Queimado pediátrico (cirúrgico)", 92: "Unidade de cuidados intermediários neonatal convencional",
    93: "Unidade de cuidados intermediários neonatal canguru", 94: "Unidade de cuidados intermediários pediátrico",
    95: "Unidade de cuidados intermediários adulto", 96: "Suporte ventilatório pulmonar COVID-19",
}


# ---------------------------------------------------------------- valores observados

# coluna_de_dados -> nome lógico do domínio (para unir colunas que compartilham domínio)
OBS = {
    "ident": "ident", "car_int": "car_int", "cobranca": "cobranca", "gestao": "gestao",
    "sexo": "sexo", "raca_cor": "raca_cor", "etnia": "etnia", "nacional": "nacional",
    "complex": "complex", "financ": "financ", "fonte_orc": "fonte_orc",
    "faec_tp": "faec_tp", "espec": "espec", "nat_jur": "nat_jur", "cod_idade": "cod_idade", "munic_res": "munic", "munic_mov": "munic",
    "cnes": "cnes", "proc_rea": "proc", "proc_solic": "proc",
    "pa_coduni": "cnes",
    "diag_princ": "cid", "cid_asso": "cid", "cid_morte": "cid", "cid_notif": "cid",
    **{f"diagsec{i}": "cid" for i in range(1, 10)},
    # SP
    "sp_atoprof": "proc", "sp_financ": "financ", "sp_co_faec": "faec_tp", "in_tp_val": "in_tp_val",
    "sp_pf_cbo": "cbo",
    # PA (SIASUS): domínios compartilhados com o SIH e próprios do SIA (pacote TAB_SIA)
    "pa_ufmun": "munic", "pa_munpcn": "munic", "pa_nat_jur": "nat_jur", "pa_proc_id": "proc",
    "pa_tpfin": "financ", "pa_financ_subtipo": "faec_tp", "pa_fntorc": "fonte_orc", "pa_cbocod": "cbo",
    "pa_cidpri": "cid", "pa_cidsec": "cid", "pa_cidcas": "cid", "pa_etnia": "etnia",
    "pa_nivcpl": "pa_nivcpl", "pa_docorig": "pa_docorig", "pa_catend": "pa_catend",
    "pa_motsai": "pa_motsai", "pa_sexo": "pa_sexo", "pa_racacor": "pa_racacor", "pa_ufdif": "pa_ufdif",
    "pa_mndif": "pa_mndif",
}


# ---------------------------------------------------------------- gravação

NULO = "\\N"


def tipo_duckdb(tipo: str) -> str:
    t = tipo.strip().lower()
    if t.startswith(("char", "character", "varchar")) or t == "text":
        return "VARCHAR"
    m = re.fullmatch(r"numeric\((\d+)\s*,\s*(\d+)\)", t)
    if m:
        return f"DECIMAL({m.group(1)},{m.group(2)})"
    return {"smallint": "SMALLINT", "integer": "INTEGER", "bigint": "BIGINT", "boolean": "BOOLEAN", "date": "DATE",
            "numeric": "DOUBLE", "real": "DOUBLE", "double precision": "DOUBLE"}[t]


def tipo_dicionario(tipo: str) -> str:
    """Nome do tipo no dicionário (nome SQL padrão, sem modificadores)."""
    t = tipo.strip().lower()
    if t.startswith("char") or t.startswith("character"):
        return "character"
    if t.startswith("numeric"):
        return "numeric"
    return t


def _csv_valor(v):
    if v is None:
        return NULO
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat()
    return v


# CIAP2 (catálogo do SIAPS, em maiúsculas e com abreviações): frase em caixa normal, siglas preservadas
_SIGLAS_CIAP = {"HIV", "AIDS", "SIDA", "VIH", "DST", "DPOC", "DIU", "TB", "AVC", "SNC", "IST", "HPV", "ECG", "TDAH"}
_CIAP_TROCAS = [(r"\bMOV\.", "MOVIMENTOS"), (r"\bC/\s*", "COM "), (r"\bS/\s*", "SEM "), (r"\bP/\s*", "PARA "),
                (r"\bNE\b", "SEM OUTRA ESPECIFICAÇÃO"), (r"\s*/\s*", " / ")]


def _ciap_texto(t: str | None) -> str | None:
    if not t:
        return t
    t = expansoes.CIAP2.get(t.strip(), t.strip())
    for a, b in _CIAP_TROCAS:
        t = re.sub(a, b, t)
    t = re.sub(r"\s{2,}", " ", t).strip(" /")
    if t.upper() != t:          # já em caixa normal (texto revisado)
        return t
    palavras = []
    for i, w in enumerate(t.split(" ")):
        palavras.append(w if w.strip("()[],.;:") in _SIGLAS_CIAP else w.lower())
    out = " ".join(palavras)
    return out[:1].upper() + out[1:]


# ---------------------------------------------------------------- construção


class Construtor:
    """Monta cada auxiliar como tabela num DuckDB em memória (gravada depois em Parquet por
    auxiliares.construir) e guarda a estrutura no formato do dicionario.json."""

    def __init__(self, duck: duckdb.DuckDBPyConnection, esquema: str, aux: Aux, obs: dict[str, set[str]], tmp: Path,
                 cnes: list[Path] | None = None, aux_sia: Aux | None = None):
        self.duck, self.s, self.aux, self.obs, self.tmp = duck, esquema, aux, obs, tmp
        self.aux_sia = aux_sia   # pacote TAB_SIA (domínios próprios do PA)
        self.cnes = [p for p in (cnes or []) if p.exists()]   # base completa do CNES (cnes.py): atual, recuperados
        self.criadas: list[tuple[str, int]] = []
        self.views: list[tuple[str, str, str]] = []
        self.rels: dict[str, dict] = {}

    # ---- utilitários

    def tabela(self, nome, colunas, linhas, comentario, pk="codigo"):
        self.drop(nome)
        tipos = {n: tipo_duckdb(t) for n, t, _ in colunas}
        with tempfile.NamedTemporaryFile("w", dir=self.tmp, suffix=".csv", delete=False, newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            for row in linhas:
                w.writerow([_csv_valor(v) for v in row])
            arq = f.name
        try:
            spec = "{" + ", ".join(f"'{n}': '{t}'" for n, t in tipos.items()) + "}"
            self.duck.execute(f"""CREATE TABLE "{nome}" AS SELECT * FROM read_csv('{arq}', header = false, columns = {spec},
                                  nullstr = '{NULO}', quote = '"', escape = '"', auto_detect = false)""")
        finally:
            os.unlink(arq)
        n = self.duck.execute(f'SELECT count(*) FROM "{nome}"').fetchone()[0]
        if n != len(linhas):
            raise RuntimeError(f"{nome}: {len(linhas)} linhas montadas, {n} gravadas")
        chave = [c.strip() for c in pk.split(",")] if pk else []
        if chave:
            ids = ", ".join(f'"{c}"' for c in chave)
            nulos = " OR ".join(f'"{c}" IS NULL' for c in chave)
            dup, nul = self.duck.execute(f'SELECT count(*) - count(DISTINCT ({ids})), count(*) FILTER (WHERE {nulos}) '
                                         f'FROM "{nome}"').fetchone()
            if dup or nul:
                raise RuntimeError(f"{nome}: chave ({pk}) com {dup} repetição(ões) e {nul} nulo(s)")
        self.rels[f"{self.s}.{nome}"] = {
            "tipo": "tabela", "comentario": comentario, "linhas": float(n), "pk": chave, "indices": [], "base": None,
            "particoes": 0,
            "colunas": {c: {"tipo": tipo_dicionario(t), "gerada": "", "comentario": com, "num": i, "not_null": c in chave}
                        for i, (c, t, com) in enumerate(colunas, start=1)}}
        self.criadas.append((nome, len(linhas)))

    def drop(self, nome):
        self.duck.execute(f'DROP TABLE IF EXISTS "{nome}"')
        self.rels.pop(f"{self.s}.{nome}", None)

    def criar_views(self):
        """Domínios compartilhados (ex.: munic_mov_municipios = munic_res_municipios): cópias (poucos KB),
        marcadas como view no dicionário, com base = tabela de origem."""
        for nome, alvo, coluna in self.views:
            origem = f"{self.s}.{alvo}"
            if origem not in self.rels:
                continue
            self.drop(nome)
            self.duck.execute(f'CREATE TABLE "{nome}" AS SELECT * FROM "{alvo}"')
            r = copy.deepcopy(self.rels[origem])
            r.update(tipo="view", comentario=f"Domínio da coluna {coluna} (mesmo conteúdo de {alvo}).", pk=[], base=origem)
            for c in r["colunas"].values():   # colunas de view sem comentário próprio
                c.update(not_null=False, comentario=None)
            self.rels[f"{self.s}.{nome}"] = r

    def view(self, nome, alvo, coluna, tabela="rd"):
        self.views.append((nome, alvo, f"{tabela}.{coluna}"))

    def codigos(self, ix: CnvIndex | None, dominio: str, tipo: str, extra=()) -> list:
        """Códigos documentados no CNV + presentes nos dados, já no tipo da coluna."""
        brutos = set(extra) | self.obs.get(dominio, set())
        if ix:
            brutos |= ix.cnv.explicit_codes(max_span=0)
        out = {}
        for b in brutos:
            k = _num(b, tipo)
            if k is not None:
                out[k] = True
        return sorted(out)

    @staticmethod
    def chave(ix: CnvIndex | None, k, tipo):
        if tipo == "text" or ix is None:
            return str(k)
        return str(k).zfill(ix.cnv.codelen)

    # ---- domínio simples: código -> descrição
    def simples(self, nome, cnv, dominio, tipo, comentario, coluna=None, aux=None, fato="rd", extras=None):
        ix = (aux or self.aux).cnv(cnv)
        if ix is None:
            return
        linhas = []
        for k in self.codigos(ix, dominio, tipo):
            ch = self.chave(ix, k, tipo)
            d = (extras or {}).get(k) or _limpa(ix.desc(ch), ch)
            linhas.append((k, expansoes.aplicar(nome, "descricao", d)))
        self.tabela(nome, [("codigo", tipo, f"Código (mesmo tipo de {fato}.{coluna or dominio})."),
                           ("descricao", "text", "Descrição (NULL = código não documentado pelo DATASUS).")],
                    linhas, f"{comentario} Fonte: {ix.cnv.path.name}.")

    # ============================================================ domínios
    def construir(self):
        S = self.simples
        S("ident_tipos_aih", "IDENT.CNV", "ident", "smallint", "Tipo de AIH.", "ident")
        S("car_int_carater", "CARATEND.CNV", "car_int", "smallint", "Caráter do atendimento/internação.", "car_int")
        S("cobranca_motivos", "SAIDAPERM.CNV", "cobranca", "smallint", "Motivo de saída/permanência.", "cobranca")
        self.tabela("gestao_tipos", [("codigo", "smallint", "Código (mesmo tipo de rd.gestao)."), ("descricao", "text", None)],
                    [(1, "Municipal"), (2, "Estadual")], "Tipo de gestão do hospital: municipal ou estadual. Fonte: GESTAO.CNV "
                    "(1 = municipal plena da assistência; 2 = estadual plena).")
        S("sexo_sexos", "SEXO.CNV", "sexo", "smallint", "Sexo do paciente (3 = código antigo de feminino).", "sexo")
        S("raca_cor_racas", "RACACOR.CNV", "raca_cor", "smallint", "Raça/cor.", "raca_cor")
        S("etnia_etnias", "ETNIA.CNV", "etnia", "text", "Etnia indígena.", "etnia")
        S("nacional_nacionalidades", "NACION3D.CNV", "nacional", "smallint", "Nacionalidade (país).", "nacional")
        S("complex_complexidades", "COMPLEX2.CNV", "complex", "smallint", "Complexidade.", "complex")
        S("financ_financiamentos", "FINANC.CNV", "financ", "smallint", "Tipo de financiamento.", "financ")
        S("fonte_orc_fontes", "FONTEREM.CNV", "fonte_orc", "smallint", "Fonte orçamentária.", "fonte_orc")
        S("faec_tp_subtipos", "TP_FINAN.CNV", "faec_tp", "integer", "Subtipo de financiamento FAEC.", "faec_tp")
        S("espec_especialidades", "LEITOS.CNV", "espec", "smallint", "Especialidade do leito da AIH.", "espec",
          extras=ESPEC_DESCRICOES)
        self.nat_jur()
        self.idade()
        self.uf()
        self.municipios()
        self.estabelecimentos()
        self.procedimentos()
        self.cid10()
        # SP: reaproveita os domínios do RD e acrescenta os próprios
        self.view("sp_atoprof_procedimentos", "proc_rea_procedimentos", "sp_atoprof", "sp")
        self.view("sp_financ_financiamentos", "financ_financiamentos", "sp_financ", "sp")
        self.view("sp_co_faec_subtipos", "faec_tp_subtipos", "sp_co_faec", "sp")
        self.tipos_valor()
        self.ocupacoes()
        if self.aux_sia:
            self.producao_ambulatorial()
        self.atencao_primaria()
        self.ocupacao_modalidades()
        self.criar_views()

    def ocupacao_modalidades(self):
        from .ocupacao import CODLEITO, DIARIAS, ESPEC, INTENSIVAS, MODALIDADES, TIPOS_LEITO
        self.tabela("ocupacao_modalidades",
                    [("codigo", "smallint", "Código (mesmo tipo de ocupacao.modalidade)."),
                     ("descricao", "text", "Modalidade do leito.")],
                    [(c, d) for c, _n, d, _t in MODALIDADES],
                    "Modalidades do leito na taxa de ocupação: grupos de tipos de leito do CNES definidos pelo usuário "
                    "em 2026-11-27 (de-para em ocupacao_tipos_leito). Fonte: CNES (tipos de leito).")
        # de-para: tipo de leito do CNES → modalidade → de onde vêm os pacientes-dia no SIH
        proc = {r[0]: r[1] for r in self.duck.execute(
            "SELECT codigo, nome FROM proc_rea_procedimentos").fetchall()} if f"{self.s}.proc_rea_procedimentos" in self.rels else {}
        espec = dict(self.duck.execute("SELECT codigo, descricao FROM espec_especialidades").fetchall()) \
            if f"{self.s}.espec_especialidades" in self.rels else {}
        nome_mod = {c: d for c, _n, d, _t in MODALIDADES}
        sih = {}
        for m in nome_mod:
            if m in INTENSIVAS:
                cods = sorted(k for k, v in DIARIAS.items() if v == m)
                sih[m] = ("Diárias cobradas no SP (quantidade do procedimento)",
                          "; ".join(f"0{c} {proc.get(c, '')}".strip() for c in cods))
            else:
                cods = sorted(k for k, v in ESPEC.items() if v == m)
                sih[m] = ("Dias de permanência da AIH no RD (mínimo 1), menos os dias de UTI e de cuidados intermediários",
                          "; ".join(f"{c:02d} {espec.get(c, '')}".strip() for c in cods))
        self.tabela("ocupacao_tipos_leito",
                    [("codigo", "smallint", "Tipo de leito do CNES (CODLEITO)."),
                     ("descricao", "text", "Tipo de leito no CNES."),
                     ("tipo_cnes", "text", "Grupo do tipo de leito no CNES (cirúrgico, clínico, complementar etc.)."),
                     ("modalidade_codigo", "smallint", "Modalidade do leito na taxa de ocupação."),
                     ("modalidade_descricao", "text", None),
                     ("pacientes_dia_sih", "text", "De onde vêm os pacientes-dia no SIH."),
                     ("codigos_sih", "text", "Diárias (procedimentos SIGTAP) do SP ou especialidades do leito (RD.espec) "
                                             "que somam os pacientes-dia da modalidade.")],
                    [(c, TIPOS_LEITO[c][0], TIPOS_LEITO[c][1], m, nome_mod[m], *sih[m]) for c, m in sorted(CODLEITO.items())],
                    "De-para da ocupação de leitos: tipo de leito do CNES, modalidade e métrica do SIH usada nos "
                    "pacientes-dia. Fontes: CNES (Esp_leit.CNV do TAB_CNES), SIGTAP e especialidades do leito do SIH.")

    # ---- Atenção Primária (SIAPS): domínios das tabelas agregadas (tabsus/aps.py)
    def atencao_primaria(self):
        from . import aps
        arq = aps.arquivo_catalogo()
        if not arq.exists():
            return
        cat = json.loads(arq.read_text(encoding="utf-8"))
        fonte = " Fonte: SIAPS, painel público Práticas assistenciais (Ministério da Saúde)."
        T = self.tabela
        T("aps_faixas_etarias", [("codigo", "smallint", "Código (ordem da faixa; 99 = sem informação)."),
                                 ("descricao", "text", None)],
          [(i, r) for i, (_, r, _mi, _ma) in enumerate(aps.FAIXAS, start=1)] + [(99, "Sem informação")],
          "Faixas etárias das tabelas da Atenção Primária (as da fonte; não há idade em anos)." + fonte)
        T("aps_nacionalidades", [("codigo", "smallint", None), ("descricao", "text", None)],
          [(k, d) for _, k, d in aps.NACIONALIDADES], "Nacionalidade da pessoa atendida (cadastro do e-SUS APS)." + fonte)
        cats = {int(k): aps.CATEGORIAS.get(int(k)) for k in cat.get("categorias", {})}
        cats.update({k: v for k, v in aps.CATEGORIAS.items()})
        cats[29] = None
        cats[99] = "Sem informação"
        T("aps_categorias_profissionais", [("codigo", "smallint", None),
                                           ("descricao", "text", "Descrição (NULL = categoria sem nome no catálogo do SIAPS).")],
          sorted(cats.items()), "Categoria profissional (agrupamento das ocupações CBO feito pelo SIAPS)." + fonte)
        T("aps_tipos_equipe", [("codigo", "text", None), ("descricao", "text", None)],
          [(c, d) for c, d, _sigla in [*aps.TIPOS_EQUIPE, aps.SEM_EQUIPE]], "Tipo de equipe da Atenção Primária." + fonte)
        T("aps_motivos_visita", [("codigo", "smallint", None), ("descricao", "text", None)],
          sorted(aps.MOTIVOS.items()), "Motivo da visita domiciliar (uma visita pode ter vários motivos)." + fonte)
        T("aps_desfechos_visita", [("codigo", "smallint", None), ("descricao", "text", None)],
          sorted({**aps.DESFECHOS, 9: "Sem informação"}.items()), "Desfecho da visita domiciliar." + fonte)
        T("aps_tipos_atividade", [("codigo", "smallint", None), ("descricao", "text", None)],
          sorted({**aps.TIPOS_ATIVIDADE, 98: "Dado inconsistente", 99: "Sem informação"}.items()), "Tipo de atividade coletiva." + fonte)
        # diagnósticos: CID-10 com as descrições oficiais já revisadas (diag_princ_cid10); CIAP2 do catálogo do SIAPS
        cid = {r[0]: r[1:] for r in self.duck.execute(
            "SELECT codigo, descricao, categoria_codigo, categoria_descricao, capitulo_numero, capitulo, grupo_codigo, "
            "grupo_nome, agravo_notificacao, agravo_bloqueio, icsap_grupo_numero, icsap_grupo, icsap_condicao "
            "FROM diag_princ_cid10").fetchall()} \
            if f"{self.s}.diag_princ_cid10" in self.rels else {}
        caps_ciap = {c[2]: c[3] for c in cat["capitulos"] if c[1] == "CIAP"}
        linhas = []
        for info in cat["codigos"].values():
            orig = info["codigo"]
            if info["classificacao"] == "CID":
                k = orig.replace(".", "")
                d, cc, cd, cn, cnome, *resto = cid.get(k, (None,) * 12)
                titulo = d or _ciap_texto(info["descricao"])
                cc = cc or orig[:3]
                cd = cd or (titulo if len(k) == 3 else None)
                linhas.append((f"CID10:{k}", "CID-10", orig, f"{titulo} (CID-10)", titulo, cc,
                               f"{cd} (CID-10)" if cd else None, f"CID-10 {cn:02d}" if cn else None, cnome, *resto))
            else:
                # a CIAP2 não tem categoria de três caracteres: cada código é a própria categoria
                cap = orig[:1]
                titulo = _ciap_texto(info["descricao"])
                linhas.append((f"CIAP2:{orig}", "CIAP2", orig, f"{titulo} (CIAP2)", titulo, orig, f"{titulo} (CIAP2)",
                               f"CIAP2 {cap}", f"{cap} — {caps_ciap.get(cap, '')}", *(None,) * 7))
        linhas = sorted({ln[0]: ln for ln in linhas}.values())
        T("aps_diagnosticos", [
            ("codigo", "text", "CID10:<código sem ponto> ou CIAP2:<código>."),
            ("classificacao", "text", "CID-10 ou CIAP2."),
            ("original_codigo", "text", "Código como registrado (com ponto na CID-10)."),
            ("original_descricao", "text", "Título original na CID-10 ou na CIAP2, seguido da classificação."),
            ("descricao", "text", "Título original na CID-10 ou na CIAP2."),
            ("categoria_codigo", "text", "CID-10: categoria de três caracteres; CIAP2: o próprio código "
                                         "(a CIAP2 não tem categorias)."),
            ("categoria_descricao", "text", "Título da categoria, seguido da classificação."),
            ("capitulo_codigo", "text", None),
            ("capitulo", "text", "Capítulo da CID-10 ou da CIAP2."),
            # mesmos atributos da CID-10 dos outros conjuntos (vazios na CIAP2)
            ("grupo_codigo", "text", "Grupo da CID-10 (vazio na CIAP2)."), ("grupo_nome", "text", None),
            ("agravo_notificacao", "text", "Agravo de notificação compulsória (CID-10)."),
            ("agravo_bloqueio", "text", "Agravo que exige bloqueio (CID-10)."),
            ("icsap_grupo_numero", "smallint", "Grupo da lista de internações por condições sensíveis à atenção primária."),
            ("icsap_grupo", "text", None),
            ("icsap_condicao", "text", "Condição da lista de internações por condições sensíveis à atenção primária.")],
          linhas, "Diagnóstico ou problema avaliado nos atendimentos individuais: CID-10 (descrições oficiais do DATASUS) "
                  "e CIAP2 (Classificação Internacional de Atenção Primária, 2ª edição)." + fonte)

    # ---- PA (SIASUS): domínios compartilhados com o SIH (visões) e próprios do SIA (TAB_SIA)
    def producao_ambulatorial(self):
        V = lambda nome, alvo, col: self.view(nome, alvo, col, "pa")   # noqa: E731
        V("pa_coduni_estabelecimentos", "cnes_estabelecimentos", "pa_coduni")
        V("pa_ufmun_municipios", "munic_res_municipios", "pa_ufmun")
        V("pa_munpcn_municipios", "munic_res_municipios", "pa_munpcn")
        V("pa_nat_jur_naturezas", "nat_jur_naturezas", "pa_nat_jur")
        V("pa_proc_id_procedimentos", "proc_rea_procedimentos", "pa_proc_id")
        V("pa_tpfin_financiamentos", "financ_financiamentos", "pa_tpfin")
        V("pa_financ_subtipo_subtipos", "faec_tp_subtipos", "pa_financ_subtipo")
        V("pa_fntorc_fontes", "fonte_orc_fontes", "pa_fntorc")
        V("pa_cbocod_ocupacoes", "sp_pf_cbo_ocupacoes", "pa_cbocod")
        V("pa_cidpri_cid10", "diag_princ_cid10", "pa_cidpri")
        V("pa_cidsec_cid10", "diag_princ_cid10", "pa_cidsec")
        V("pa_cidcas_cid10", "diag_princ_cid10", "pa_cidcas")
        V("pa_etnia_etnias", "etnia_etnias", "pa_etnia")
        A = self.aux_sia
        S = lambda *a, **k: self.simples(*a, aux=A, fato="pa", **k)   # noqa: E731
        S("pa_nivcpl_complexidades", "COMPLEX.CNV", "pa_nivcpl", "smallint", "Complexidade do procedimento.", "pa_nivcpl",
          extras={0: "Não se aplica", 2: "Média complexidade", 3: "Alta complexidade"})
        S("pa_sexo_sexos", "SEXO.CNV", "pa_sexo", "text", "Sexo do paciente.", "pa_sexo")
        # mesmos códigos do SIH (descrições oficiais já revisadas) e os próprios do SIA; os CNV do TAB_SIA
        # trazem esses textos truncados e abreviados
        def do_sih(nome, base, col, comentario, proprios, outros):
            sih = dict(self.duck.execute(f'SELECT codigo, descricao FROM "{base}"').fetchall())
            obs = {_num(v, "smallint") for v in self.obs.get(col, ())} - {None}
            linhas = [(k, proprios.get(k) or sih.get(k) or outros) for k in sorted(set(sih) | set(proprios) | obs)]
            self.tabela(nome, [("codigo", "smallint", f"Código (mesmo tipo de pa.{col})."), ("descricao", "text", None)],
                        linhas, comentario)
        do_sih("pa_catend_carater", "car_int_carater", "pa_catend",
               "Caráter de atendimento (mesmos códigos do caráter da internação no SIH). Fonte: CARAT_AT.CNV (TAB_SIA).",
               {0: "Não informado", 99: "Sem informação (boletim consolidado)"}, "Código inválido")
        do_sih("pa_motsai_motivos", "cobranca_motivos", "pa_motsai",
               "Motivo de saída da Autorização de Procedimento Ambulatorial (APAC); mesmos códigos do motivo de "
               "saída da internação no SIH. Fonte: MOTSAIPE.CNV (TAB_SIA).", {0: "Sem motivo de saída"}, None)
        do_sih("pa_racacor_racas", "raca_cor_racas", "pa_racacor",
               "Raça/cor do paciente. Fonte: RACA_COR.CNV (TAB_SIA).",
               {0: "Não exigido (boletim consolidado)"}, "Código inválido")
        # instrumento de registro, com o grupo (BPA, APAC, RAAS) como atributo (DOCORIG.CNV)
        inst = {"C": ("Boletim de Produção Ambulatorial consolidado (BPA-C)", "Boletim de Produção Ambulatorial"),
                "I": ("Boletim de Produção Ambulatorial individualizado (BPA-I)", "Boletim de Produção Ambulatorial"),
                "P": ("Autorização de Procedimento Ambulatorial (APAC): procedimento principal",
                      "Autorização de Procedimento Ambulatorial"),
                "S": ("Autorização de Procedimento Ambulatorial (APAC): procedimento secundário",
                      "Autorização de Procedimento Ambulatorial"),
                "A": ("Registro das Ações Ambulatoriais de Saúde (RAAS): atenção domiciliar",
                      "Registro das Ações Ambulatoriais de Saúde"),
                "B": ("Registro das Ações Ambulatoriais de Saúde (RAAS): psicossocial",
                      "Registro das Ações Ambulatoriais de Saúde")}
        cods = sorted(set(inst) | {str(v).strip() for v in self.obs.get("pa_docorig", ()) if str(v).strip()})
        self.tabela("pa_docorig_instrumentos", [
            ("codigo", "text", "Código (mesmo tipo de pa.pa_docorig)."), ("descricao", "text", None),
            ("grupo", "text", "Grupo do instrumento: boletim, autorização ou registro das ações ambulatoriais.")],
            [(c, *inst.get(c, (None, None))) for c in cods],
            "Instrumento de registro da produção ambulatorial. Fonte: DOCORIG.CNV (TAB_SIA).")
        # residência em outra UF/município (Informe Técnico SIASUS; INVASAO.CNV)
        for col, nome, unid in (("pa_ufdif", "pa_ufdif_residencia", "UF"), ("pa_mndif", "pa_mndif_residencia", "município")):
            fem = unid == "UF"
            self.tabela(nome, [("codigo", "smallint", f"Código (mesmo tipo de pa.{col})."), ("descricao", "text", None)],
                        [(0, f"Residente {'na mesma' if fem else 'no mesmo'} {unid} do estabelecimento"),
                         (1, f"Residente em {'outra' if fem else 'outro'} {unid}"),
                         (9, "Sem informação (boletim consolidado, que não identifica o paciente)")],
                        f"Residência do paciente em {'outra' if fem else 'outro'} {unid} que a do estabelecimento "
                        "(invasão). Fonte: Informe Técnico SIASUS e INVASAO.CNV (TAB_SIA).")

    # ---- SP: tipo de valor, com componente (SH/SP) e origem como atributos
    def tipos_valor(self):
        ix = self.aux.cnv("TP_VAL.CNV")
        origem = {1: "SUS", 2: "SUS", 3: "Complemento federal", 4: "Complemento federal",
                  5: "Complemento local", 6: "Complemento local"}
        linhas = []
        for k in self.codigos(ix, "in_tp_val", "smallint", extra=[str(i) for i in range(1, 7)]):
            ch = self.chave(ix, k, "smallint")
            linhas.append((k, _limpa(ix.desc(ch), ch) if ix else None,
                           ("SH" if k % 2 else "SP") if 1 <= k <= 6 else None, origem.get(k)))
        self.tabela("in_tp_val_tipos", [
            ("codigo", "smallint", "Código (mesmo tipo de sp.in_tp_val)."),
            ("descricao", "text", None),
            ("componente", "text", "SH = serviços hospitalares; SP = serviços profissionais."),
            ("origem", "text", "SUS (valor da tabela) ou complemento federal/local.")],
            linhas, "Tipo de valor do item da AIH (SP). Fonte: TP_VAL.CNV; componente e origem derivados do código.")

    # ---- ocupação (CBO 2002) do profissional: estrutura oficial do MTE e marca de profissional de saúde do CNES
    def ocupacoes(self):
        A = self.aux
        tabwin = {}
        ix = A.cnv("CBO2002.CNV")
        if ix:
            for c in ix.cnv.explicit_codes(max_span=0):
                d = _limpa(ix.desc(c), c)
                if d:
                    tabwin[c.strip().upper()] = d
        for r in A.dbf("CBO.DBF"):
            if r.get("CBO"):
                tabwin[r["CBO"].strip().upper()] = r.get("DS_CBO")
        sigtap = {r["codigo"]: r["nome"] for r in referencias.ler("sigtap_ocupacoes")}
        # estrutura oficial (tabsus referencias cbo ARQUIVO.zip): {nível: {código: título}}
        mte: dict[str, dict[str, str]] = {}
        for r in referencias.ler("mte_cbo"):
            mte.setdefault(r["nivel"], {})[r["codigo"]] = r["titulo"]
        oficiais = mte.get("ocupacao", {})
        # CNES: ocupações com a marca de profissional de saúde (TP_CBO_SAUDE)
        cnes_ocup: dict[str, tuple[str | None, bool]] = {}
        arq = next((Path(p_).parent / "ocupacoes.parquet" for p_ in self.cnes or [] if (Path(p_).parent / "ocupacoes.parquet").exists()), None)
        if arq:
            con = duckdb_conectar(1, 1)
            cnes_ocup = {c: (d, sd) for c, d, sd in con.execute(f"SELECT codigo, descricao, saude FROM '{arq}'").fetchall()}
            con.close()
        codigos = (set(tabwin) | set(sigtap) | set(oficiais) | set(cnes_ocup)
                   | {v.strip().upper() for v in self.obs.get("cbo", ())}) - {""}
        gg = {"0": "Membros das forças armadas, policiais e bombeiros militares",
              "1": "Membros superiores do poder público, dirigentes de organizações de interesse público "
                   "e de empresas, gerentes",
              "2": "Profissionais das ciências e das artes", "3": "Técnicos de nível médio",
              "4": "Trabalhadores de serviços administrativos",
              "5": "Trabalhadores dos serviços, vendedores do comércio em lojas e mercados",
              "6": "Trabalhadores agropecuários, florestais e da pesca",
              "7": "Trabalhadores da produção de bens e serviços industriais",
              "8": "Trabalhadores da produção de bens e serviços industriais",
              "9": "Trabalhadores em serviços de reparação e manutenção"}
        gg.update(mte.get("grande_grupo", {}))

        def nome(c):
            if c == "000000":
                return "Sem profissional (item de serviço hospitalar/SH)"
            if c in oficiais:
                return oficiais[c]
            # códigos provisórios da saúde (fora da CBO oficial): descrição dos arquivos do TabWin
            if oficiais:
                return tabwin.get(c) or sigtap.get(c) or (cnes_ocup.get(c) or (None,))[0]
            return sigtap.get(c) or tabwin.get(c) or (cnes_ocup.get(c) or (None,))[0]

        linhas = []
        for c in sorted(codigos):
            estrut = c != "000000" and c[:1].isdigit()
            niv = lambda n, k: (c[:n], mte.get(k, {}).get(c[:n])) if estrut and c[:n].isdigit() else (None, None)  # noqa: E731
            sgp, sg, fam = niv(2, "subgrupo_principal"), niv(3, "subgrupo"), niv(4, "familia")
            saude = cnes_ocup[c][1] if c in cnes_ocup else (False if c == "000000" else None)
            linhas.append((c, expansoes.aplicar("sp_pf_cbo_ocupacoes", "descricao", nome(c)),
                           c[:1] if estrut else None, gg.get(c[:1]) if estrut else None,
                           *sgp, *sg, *fam, saude))
        fonte = ("estrutura oficial do MTE (cbo.mte.gov.br)" if mte else
                 "grandes grupos da CBO 2002; demais níveis sem nome até importar a estrutura oficial do MTE "
                 "(tabsus referencias cbo)")
        self.tabela("sp_pf_cbo_ocupacoes", [
            ("codigo", "text", "Código CBO (mesmo tipo de sp.sp_pf_cbo); 000000 = item sem profissional."),
            ("descricao", "text", None),
            ("grande_grupo_codigo", "text", "Grande grupo da CBO 2002 (1º dígito)."), ("grande_grupo_nome", "text", None),
            ("subgrupo_principal_codigo", "text", "Subgrupo principal (2 primeiros dígitos)."),
            ("subgrupo_principal_nome", "text", None),
            ("subgrupo_codigo", "text", "Subgrupo (3 primeiros dígitos)."), ("subgrupo_nome", "text", None),
            ("familia_codigo", "text", "Família ocupacional (4 primeiros dígitos)."), ("familia_nome", "text", None),
            ("saude", "boolean", "Profissional de saúde segundo o CNES (tbAtividadeProfissional.TP_CBO_SAUDE).")],
            linhas, "Ocupações (CBO 2002) dos profissionais, na estrutura da Classificação Brasileira de Ocupações "
                    "(grande grupo, subgrupo principal, subgrupo, família e ocupação). Nomes: " + fonte + "; ocupações "
                    "oficiais com o título do MTE (ou do SIGTAP); códigos provisórios criados no âmbito da saúde com a "
                    "descrição dos arquivos do TabWin (CBO.DBF, CBO2002.CNV). Profissional de saúde: base completa do CNES.")

    # ---- natureza jurídica CONCLA + grupo + esfera
    ACENTOS_NATJUR = {
        "orgao": "Órgão", "publico": "Público", "publica": "Pública", "judiciario": "Judiciário",
        "autonomo": "Autônomo", "fundacao": "Fundação", "associacao": "Associação", "consorcio": "Consórcio",
        "municipio": "Município", "anonima": "Anônima", "empresaria": "Empresária", "empresario": "Empresário",
        "acoes": "Ações", "participacao": "Participação", "inovacao": "Inovação", "servico": "Serviço",
        "edilicio": "Edilício", "organizacao": "Organização", "fisica": "Física", "fisicas": "Físicas",
        "imobiliaria": "Imobiliária", "juridica": "Jurídica", "administracao": "Administração", "comercio": "Comércio",
        "eleitoral": "Eleitoral", "unico": "Único", "estrangeira": "Estrangeira", "partido": "Partido",
        "politico": "Político", "candidato": "Candidato", "cooperativa": "Cooperativa", "lucrativos": "Lucrativos",
        "indigena": "Indígena", "comunidade": "Comunidade", "beneficente": "Beneficente", "sociedade": "Sociedade",
        "economia": "Economia", "patrimonio": "Patrimônio", "agrario": "Agrário", "rural": "Rural",
        "previdencia": "Previdência", "complementar": "Complementar", "domiciliado": "Domiciliado",
        "domiciliada": "Domiciliada", "exterior": "Exterior", "extraterritoriais": "Extraterritoriais",
        "internacional": "Internacional", "instituicoes": "Instituições", "organizacoes": "Organizações",
        "uniao": "União", "notarial": "Notarial", "estatal": "Estatal", "assistencia": "Assistência",
        "credito": "Crédito", "multiplas": "Múltiplas", "estabelecimento": "Estabelecimento",
        "simples": "Simples", "religiosa": "Religiosa", "sindical": "Sindical", "familia": "Família",
        "condominio": "Condomínio", "conselho": "Conselho", "profissoes": "Profissões",
        "regulamentadas": "Regulamentadas", "orgaos": "Órgãos", "contratante": "Contratante", "cartorio": "Cartório", "industria": "Indústria",
        "juridico": "Jurídico", "eireli": "EIRELI", "transito": "Trânsito", "deposito": "Depósito",
    }

    def _acentuar_natjur(self, t: str | None) -> str | None:
        """Acentos dos nomes do NATJUR.CNV (sem acento no arquivo) para a grafia da Tabela de Natureza Jurídica."""
        if not t:
            return t
        return re.sub(r"[A-Za-zÀ-ú]+", lambda m: self.ACENTOS_NATJUR.get(m.group(0).lower(), m.group(0))
                      if m.group(0)[:1].isupper() else
                      (self.ACENTOS_NATJUR.get(m.group(0).lower(), m.group(0)).lower()), t)

    def nat_jur(self):
        ix, esf = self.aux.cnv("NATJUR.CNV"), self.aux.cnv("ESFERAJUR.CNV")
        if not ix:
            return
        eseqs = esf.cnv.by_seq() if esf else {}
        # nomes oficiais da CONCLA, quando importados (tabsus referencias natureza ARQUIVO)
        tnj = referencias.ler("concla_natureza_juridica")
        concla = {int(r["codigo"]): r["nome"] for r in tnj if r.get("nivel", "natureza") == "natureza"}
        grupos = {**GRUPOS_CONCLA, **{int(r["codigo"]): r["nome"] for r in tnj if r.get("nivel") == "grupo"}}
        linhas = []
        for k in self.codigos(ix, "nat_jur", "smallint"):
            ch = str(k).zfill(4)
            r = ix.rule(ch)
            desc = r.desc if r else None
            # "101-5 Nome"; "(exc) 120-1 Nome" = código extinto da Tabela de Natureza Jurídica
            if desc and (m := re.match(r"^(\(exc\)\s*)?(\d{3}-\d)\s+(.*)$", desc)):
                desc = m.group(3) + (" (código extinto)" if m.group(1) else "")
            else:
                desc = _limpa(desc, ch)
            desc = concla.get(k) or self._acentuar_natjur(desc)
            esfera = None
            if esf and (er := esf.rule(ch)):
                if er.parent:
                    esfera = er.desc.lstrip(". ").strip()
                elif eseqs:
                    esfera = None
            gcod = k // 1000 if 1000 <= k < 6000 else None
            linhas.append((k, desc, gcod, grupos.get(gcod), esfera))
        self.tabela("nat_jur_naturezas", [
            ("codigo", "smallint", "Código CONCLA sem dígito (rd.nat_jur)."),
            ("descricao", "text", None),
            ("grupo_codigo", "smallint", "Grande grupo da natureza jurídica (CONCLA/IBGE, 1º dígito)."),
            ("grupo_nome", "text", None),
            ("esfera", "text", "Esfera administrativa (Federal, Estadual ou Distrito Federal, Municipal) para a administração "
                               "pública e empresas públicas (ESFERAJUR.CNV).")],
            linhas, "Natureza jurídica do estabelecimento: grande grupo (Tabela de Natureza Jurídica CONCLA/IBGE) e esfera. "
                    "Fontes: NATJUR.CNV, ESFERAJUR.CNV.")

    # ---- idade: unidade de medida (UCUM) + faixas como intervalos em anos
    def idade(self):
        # faixas etárias da pirâmide etária do IBGE (grupos quinquenais até 100 anos ou mais)
        linhas = [("IBGE", k + 1, f"{5 * k} a {5 * k + 4} anos", 5 * k, 5 * k + 5) for k in range(20)]
        linhas.append(("IBGE", 21, "100 anos ou mais", 100, None))
        linhas.append(("IBGE", 22, "Idade ignorada", None, None))
        self.tabela("idade_anos_faixas", [
            ("esquema", "text", "Conjunto de faixas: 'IBGE' = grupos quinquenais da pirâmide etária do IBGE."),
            ("ordem", "smallint", None), ("faixa", "text", None),
            ("idade_min", "numeric", "Limite inferior em anos (inclusive). NULL = idade ignorada."),
            ("idade_max", "numeric", "Limite superior em anos (exclusivo). NULL = sem limite.")],
            linhas, "Faixas etárias da pirâmide etária do IBGE (0 a 4, 5 a 9, ..., 95 a 99 anos e 100 anos ou mais) "
                    "como intervalos de rd.idade_anos. JOIN: r.idade_anos >= f.idade_min AND "
                    "(f.idade_max IS NULL OR r.idade_anos < f.idade_max); idade_anos NULL = Idade ignorada.",
            pk="esquema, ordem")

    # ---- UF
    def uf(self):
        nome, reg = self.aux.cnv("BR_UF.CNV"), self.aux.cnv("BR_REGIAO.CNV")
        linhas = []
        for cod, sigla in sorted(UF_SIGLA.items(), key=lambda kv: kv[1]):
            ch = str(cod)
            rcod, rnome = split_code_desc(reg.desc(ch[:1]) if reg else None)
            linhas.append((sigla, cod, _semcodigo(nome.desc(ch)) if nome else None,
                           int(rcod) if rcod else int(ch[0]), rnome))
        self.tabela("uf_arquivo_unidades_federacao", [
            ("codigo", "char(2)", "Sigla da UF (rd.uf_arquivo = UF do arquivo/estabelecimento)."),
            ("codigo_ibge", "smallint", "Código IBGE da UF (2 primeiros dígitos dos códigos de município)."),
            ("nome", "text", None), ("regiao_codigo", "smallint", None), ("regiao_nome", "text", None)],
            linhas, "Unidades da Federação. Fontes: br_uf.cnv, br_regiao.cnv.")

    # ---- municípios (residência e estabelecimento)
    def municipios(self):
        """Municípios com regionalização e atributos de fontes oficiais (ver referencias/fontes.json):
        Ministério da Saúde (regiões e macrorregiões de saúde), IBGE (UF, região, capital, regiões metropolitanas,
        Amazônia Legal, Semiárido, Pantanal, fronteira, quilombos, favelas, indígenas, população 2022),
        Fundação Palmares (quilombos certificados) e IPEA (faixas de IVS e IDHM)."""
        A = self.aux
        base, alfa, df = A.cnv("BR_MUNICIP.CNV"), A.cnv("BR_MUNICIPALFA.CNV"), A.cnv("DISTRFEDERAL.CNV")
        codes = set(self.obs.get("munic", set()))
        for ix in (base, alfa, df):
            if ix:
                codes |= {c for c in ix.exact if c.strip().isdigit() and len(c.strip()) == 6}
        codes = {c.strip() for c in codes if c.strip().isdigit() and len(c.strip()) == 6}
        ufn, reg, cap, pndr = A.cnv("BR_UF.CNV"), A.cnv("BR_REGIAO.CNV"), A.cnv("BR_CAPITAL.CNV"), A.cnv("BR_PNDR.CNV")
        seis = lambda c: str(c)[:6]  # noqa: E731
        R = referencias.ler
        ms = {r["municipio6"]: r for r in R("ms_regionalizacao")}
        rm = {seis(r["municipio"]): r for r in R("ibge_regioes_metropolitanas")}
        amaz = {seis(r["municipio"]) for r in R("ibge_amazonia_legal")}
        semi = {seis(r["municipio"]) for r in R("ibge_semiarido")}
        pant = {seis(r["municipio"]) for r in R("ibge_pantanal")}
        palmares = {seis(r["municipio"]) for r in R("palmares_quilombos")}
        quilomb = {seis(r["municipio"]) for r in R("ibge_quilombolas_2022") if int(r["populacao_quilombola"]) > 0}
        indig = {seis(r["municipio"]): r for r in R("ibge_indigenas_2022")}
        favelas = {seis(r["municipio"]) for r in R("ibge_favelas_2022")}
        fronteira = {seis(r["municipio"]): r for r in R("ibge_fronteira")}
        ipea = {r["municipio6"]: r for r in R("ipea_ivs")}
        oficiais = set(ms) or set(codes)

        def nome_de(c):
            nome = None
            if alfa and c in alfa.exact:
                nome = re.sub(r",\s*[A-Z]{2}$", "", _semcodigo(alfa.desc(c)) or "")
            if not nome and base:
                nome = _semcodigo(base.desc(c))
            if df and c.startswith("53") and c in df.exact and c != "530010":
                nome = df.desc(c)
            return nome
        nomes = {c: nome_de(c) for c in codes}
        norm = lambda t: " ".join(unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().upper().split())  # noqa: E731
        por_nome_uf = {(c[:2], norm(nomes[c])): c for c in codes if c in oficiais}
        por_nome: dict[str, list[str]] = {}
        for c in codes:
            if c in oficiais:
                por_nome.setdefault(norm(nomes[c]), []).append(c)

        def oficial(c, ign):
            """Código oficial cujos atributos valem para c (códigos antigos/errados herdam do município de mesmo nome)."""
            if ign or c in oficiais:
                return None if ign else c
            if c.startswith("53"):                      # regiões administrativas e subdivisões do DF
                return "530010"
            return por_nome_uf.get((c[:2], norm(nomes[c]))) or \
                (por_nome[norm(nomes[c])][0] if len(por_nome.get(norm(nomes[c]), [])) == 1 else None)

        def faixa(v, cortes):
            return next((cf for lim, *cf in cortes if v <= lim), (None, None)) if v is not None else (None, None)
        FX_IVS = [(0.200, 1, "Muito baixa"), (0.300, 2, "Baixa"), (0.400, 3, "Média"), (0.500, 4, "Alta"), (1.0, 5, "Muito alta")]
        FX_IDHM = [(0.499, 1, "Muito baixo"), (0.599, 2, "Baixo"), (0.699, 3, "Médio"), (0.799, 4, "Alto"), (1.0, 5, "Muito alto")]
        linhas = []
        for c in sorted(codes):
            nome = nomes[c]
            ign = c.endswith("0000") or c in ("000000", "999999") or (nome or "").lower().startswith(("munic", "ignor"))
            o = oficial(c, ign)
            uf = int(c[:2])
            r_ms, r_rm, r_fr, r_in, r_ip = ms.get(o or ""), rm.get(o or ""), fronteira.get(o or ""), indig.get(o or ""), ipea.get(o or "")
            rc, rn = split_code_desc(reg.desc(c[:1])) if reg and uf in UF_SIGLA else (None, None)
            pc, pn = split_code_desc(pndr.desc(o)) if pndr and o else (None, None)
            if pc is None or "ignorado" in (pn or "").lower():
                pc, pn = None, None
            # quilombos, indígenas, fronteira: situação única por município
            q = None if not o else (1, "Possui quilombo certificado pela Fundação Palmares") if o in palmares else \
                (2, "Possui apenas população quilombola (Censo 2022)") if o in quilomb else (0, "Não possui população quilombola")
            ind = None
            if o:
                al, ur = bool(r_in and int(r_in["em_terras_indigenas"])), bool(r_in and int(r_in["fora_urbana"]))
                ru = bool(r_in and int(r_in["fora_rural"]))
                ind = (3, "Aldeada e em contexto urbano") if al and ur else (1, "Aldeada") if al else \
                      (2, "Em contexto urbano") if ur else \
                      (4, "Apenas em área rural fora de terras indígenas") if ru else (0, "Não possui")
            fr = None
            if o:
                fr = (1, "Cidade gêmea") if r_fr and r_fr["cidade_gemea"] == "1" else \
                     (2, "Faz fronteira internacional") if r_fr and r_fr["limite_internacional"] == "1" else \
                     (3, "Faixa de fronteira, sem fronteira internacional") if r_fr else (0, "Fora da faixa de fronteira")
            num = lambda k: float(r_ip[k]) if r_ip and r_ip.get(k) else None  # noqa: E731
            linhas.append({
                "codigo": int(c), "nome": nome,
                "uf_codigo": uf if uf in UF_SIGLA else None, "uf_sigla": UF_SIGLA.get(uf),
                "uf_nome": _semcodigo(ufn.desc(c[:2])) if ufn and uf in UF_SIGLA else None,
                "regiao_codigo": int(rc) if rc else None, "regiao_nome": rn if rc else None,
                "capital": bool(cap and cap.rule(c) is not None and cap.desc(c)) and not ign,
                "regiao_saude_codigo": int(r_ms["regiao_saude_codigo"]) if r_ms else None,
                "regiao_saude_nome": r_ms["regiao_saude_nome"] if r_ms else None,
                "macrorregiao_saude_codigo": int(r_ms["macrorregiao_saude_codigo"]) if r_ms else None,
                "macrorregiao_saude_nome": r_ms["macrorregiao_saude_nome"] if r_ms else None,
                "macrorregiao_interestadual_codigo": int(r_ms["macrorregiao_interestadual_codigo"])
                if r_ms and r_ms["macrorregiao_interestadual_codigo"] else None,
                "macrorregiao_interestadual_nome": r_ms["macrorregiao_interestadual_nome"]
                if r_ms and r_ms["macrorregiao_interestadual_codigo"] else None,
                "regiao_metropolitana_codigo": int(r_rm["codigo"]) if r_rm else None,
                "regiao_metropolitana_nome": r_rm["nome"] if r_rm else None,
                "mesorregiao_pndr_codigo": int(pc) if pc else None, "mesorregiao_pndr_nome": pn,
                "amazonia_legal": (o in amaz) if o else None, "semiarido": (o in semi) if o else None,
                "pantanal": (o in pant) if o else None,
                "quilombo_situacao_codigo": q[0] if q else None, "quilombo_situacao_nome": q[1] if q else None,
                "indigena_situacao_codigo": ind[0] if ind else None, "indigena_situacao_nome": ind[1] if ind else None,
                "favela": (o in favelas) if o else None,
                "fronteira_situacao_codigo": fr[0] if fr else None, "fronteira_situacao_nome": fr[1] if fr else None,
                "_ivs": num("ivs"), "_idhm": num("idhm"),
                "populacao_2022": int(r_ms["populacao_2022"]) if r_ms and r_ms["populacao_2022"] and o == c else None,
                "ignorado": ign,
            })
        # IVS/IDHM ausentes (municípios criados depois da edição): média da região de saúde
        for k in ("_ivs", "_idhm"):
            por_regiao: dict[int, list[float]] = {}
            for r in linhas:
                if r[k] is not None and r["regiao_saude_codigo"] is not None:
                    por_regiao.setdefault(r["regiao_saude_codigo"], []).append(r[k])
            for r in linhas:
                if r[k] is None and not r["ignorado"] and por_regiao.get(r["regiao_saude_codigo"]):
                    vals = por_regiao[r["regiao_saude_codigo"]]
                    r[k] = sum(vals) / len(vals)
        for r in linhas:
            r["ivs_faixa_codigo"], r["ivs_faixa_nome"] = faixa(r.pop("_ivs"), FX_IVS)
            r["idhm_faixa_codigo"], r["idhm_faixa_nome"] = faixa(r.pop("_idhm"), FX_IDHM)
        cols = [
            ("codigo", "integer", "Código IBGE de 6 dígitos (rd.munic_res / rd.munic_mov)."), ("nome", "text", None),
            ("uf_codigo", "smallint", None), ("uf_sigla", "text", "Sigla da Unidade da Federação."), ("uf_nome", "text", None),
            ("regiao_codigo", "smallint", None), ("regiao_nome", "text", "Grande região (IBGE)."),
            ("capital", "boolean", "Capital da UF."),
            ("regiao_saude_codigo", "integer", "Região de saúde - Ministério da Saúde, painel Regionalização no SUS."),
            ("regiao_saude_nome", "text", None),
            ("macrorregiao_saude_codigo", "integer", "Macrorregião de saúde - Ministério da Saúde, painel Regionalização no SUS."),
            ("macrorregiao_saude_nome", "text", None),
            ("macrorregiao_interestadual_codigo", "integer", "Macrorregião interestadual de saúde - Ministério da Saúde."),
            ("macrorregiao_interestadual_nome", "text", None),
            ("regiao_metropolitana_codigo", "integer", "Recorte metropolitano (RM, RIDE e afins) - IBGE, composição mais recente."),
            ("regiao_metropolitana_nome", "text", None),
            ("mesorregiao_pndr_codigo", "integer", "Mesorregião da Política Nacional de Desenvolvimento Regional (BR_PNDR.CNV)."),
            ("mesorregiao_pndr_nome", "text", None),
            ("amazonia_legal", "boolean", "Município da Amazônia Legal - IBGE, edição mais recente."),
            ("semiarido", "boolean", "Município do Semiárido - delimitação SUDENE publicada pelo IBGE, edição mais recente."),
            ("pantanal", "boolean", "Município com área no bioma Pantanal - IBGE, biomas na escala 1:250.000."),
            ("quilombo_situacao_codigo", "smallint", "1 = possui quilombo certificado pela Fundação Palmares; 2 = possui apenas "
                                                     "população quilombola no Censo 2022 (IBGE); 0 = não possui população quilombola."),
            ("quilombo_situacao_nome", "text", None),
            ("indigena_situacao_codigo", "smallint", "População indígena no Censo 2022 (IBGE, SIDRA 9971): 1 = aldeada (em terras "
                                                     "indígenas); 2 = em contexto urbano (fora de terras indígenas, situação urbana); "
                                                     "3 = aldeada e em contexto urbano; 4 = apenas em área rural fora de terras "
                                                     "indígenas; 0 = não possui."),
            ("indigena_situacao_nome", "text", None),
            ("favela", "boolean", "Possui favelas e comunidades urbanas - IBGE, Censo 2022 (SIDRA 9883)."),
            ("fronteira_situacao_codigo", "smallint", "IBGE, faixa de fronteira: 1 = cidade gêmea; 2 = faz fronteira internacional; "
                                                      "3 = faixa de fronteira sem fronteira internacional; 0 = fora da faixa."),
            ("fronteira_situacao_nome", "text", None),
            ("populacao_2022", "integer", "População residente - IBGE, Censo 2022 (painel Regionalização no SUS)."),
            ("ignorado", "boolean", "Código genérico de município ignorado ou exterior (uso interno)."),
            ("ivs_faixa_codigo", "smallint", "Faixa do Índice de Vulnerabilidade Social (IPEA, edição municipal mais recente): "
                                             "1 = muito baixa (até 0,200) ... 5 = muito alta (acima de 0,500); sem valor próprio: "
                                             "média da região de saúde."),
            ("ivs_faixa_nome", "text", None),
            ("idhm_faixa_codigo", "smallint", "Faixa do Índice de Desenvolvimento Humano Municipal (IPEA/PNUD, edição mais recente): "
                                              "1 = muito baixo (até 0,499) ... 5 = muito alto (0,800 ou mais); sem valor próprio: "
                                              "média da região de saúde."),
            ("idhm_faixa_nome", "text", None),
        ]
        self.tabela("munic_res_municipios", cols, [tuple(r[n] for n, _, _ in cols) for r in linhas],
                    "Municípios com regionalização e atributos de fontes oficiais: Ministério da Saúde (regiões e "
                    "macrorregiões de saúde), IBGE (regiões metropolitanas, Amazônia Legal, Semiárido, Pantanal, fronteira, "
                    "quilombos, favelas, indígenas, população 2022), Fundação Palmares e IPEA (IVS, IDHM). Use para "
                    "rd.munic_res (e, pela view munic_mov_municipios, para rd.munic_mov). Ver referencias/fontes.json.")
        self.view("munic_mov_municipios", "munic_res_municipios", "munic_mov")

    # ---- estabelecimentos (CNES)
    def _tabwin_estabelecimentos(self) -> tuple[dict[int, dict], dict, dict, set]:
        """Cadastro do TabWin (TCNES*.DBF) e marcadores de hospitais universitários e federais."""
        A = self.aux
        est: dict[int, dict] = {}
        for p in [A.path("TCNESBR.DBF")] + [A.path(f"TCNES{u}.DBF") for u in UF_SIGLA.values()]:
            if not p:
                continue
            uf = p.stem.upper()[5:]
            for r in A.dbf(p.name):
                k = _num(r.get("CNES"), "integer")
                if k is None:
                    continue
                e = est.setdefault(k, {})
                e.setdefault("nome", r.get("NOMEFANT"))
                if uf != "BR":
                    e["uf"] = uf
        mec = {_num(r.get("CNES"), "integer"): r.get("NOMEFANT") for r in A.dbf("HUF_MEC.DBF")}
        fil = {_num(r.get("CNES"), "integer"): r.get("NOMEFANT") for r in A.dbf("HUF_FILIAL.DBF")}
        rj = A.cnv("HOSFEDRJ.CNV")
        rjset = {int(c) for c in (rj.exact if rj else {}) if c.strip().isdigit()}
        for k in rjset:
            est.setdefault(k, {}).setdefault("nome", rj.desc(str(k).zfill(7)))
        return est, mec, fil, rjset

    @staticmethod
    def _tipo_hospital(k, mec, fil, rjset) -> tuple[int, str]:
        if k in mec and k in fil:
            return 1, "Hospital Universitário do MEC gerido pela EBSERH"
        if k in mec:
            return 2, "Hospital Universitário do MEC"
        if k in rjset:
            return 3, "Hospital Federal"
        return 0, "Demais estabelecimentos"

    def estabelecimentos(self):
        est, mec, fil, rjset = self._tabwin_estabelecimentos()
        obs = {_num(v, "integer") for v in self.obs.get("cnes", ())} - {None}
        tipo_h = ("tipo_hospital_codigo", "smallint", "1 = Hospital Universitário do MEC gerido pela EBSERH; 2 = Hospital "
                  "Universitário do MEC sem gestão da EBSERH; 3 = Hospital Federal do Ministério da Saúde no Rio de "
                  "Janeiro; 0 = demais. Fonte: HUF_MEC, HUF_FILIAL e HOSFEDRJ do pacote TAB_SIH.")
        if not self.cnes:
            # sem a base completa do CNES (primeira execução sem rede): cadastro do TabWin
            linhas = []
            for k in sorted(set(est) | set(mec) | set(fil) | obs):
                e = est.get(k, {})
                nome = e.get("nome") or mec.get(k) or fil.get(k)
                uf = e.get("uf")
                nome = expansoes.estabelecimento(nome)
                linhas.append((k, nome, uf, next((c for c, s_ in UF_SIGLA.items() if s_ == uf), None),
                               *self._tipo_hospital(k, mec, fil, rjset), "DATASUS (TAB_SIH)" if nome else None))
            self.tabela("cnes_estabelecimentos", [
                ("codigo", "integer", "Código CNES (rd.cnes)."), ("nome", "text", "Nome fantasia."),
                ("uf_sigla", "text", "UF do cadastro."), ("uf_codigo", "smallint", None), tipo_h,
                ("tipo_hospital_nome", "text", None),
                ("fonte_nome", "text", "Origem do nome: DATASUS (TAB_SIH) ou API pública consultada.")],
                linhas, "Estabelecimentos de saúde (CNES) do cadastro do TabWin (base completa do CNES indisponível).")
            return
        con = duckdb_conectar(4, 2)
        partes = [f"SELECT * FROM read_parquet('{p}')" for p in self.cnes]
        cols = con.execute(f"DESCRIBE {partes[0]}").fetchall()
        rel = " UNION ALL BY NAME ".join(partes)
        # a base atual tem prioridade; recuperados só para quem não está nela
        todas = [d_[0] for d_ in con.execute(f"DESCRIBE {rel}").fetchall()]
        sel = ", ".join(f'"{c_[0]}"' for c_ in cols) + (", origem_cadastro" if "origem_cadastro" in todas else "")
        dados = con.execute(f"SELECT {sel} FROM ({rel}) QUALIFY row_number() OVER (PARTITION BY codigo "
                            f"ORDER BY competencia_cnes DESC) = 1 ORDER BY codigo").fetchall()
        con.close()
        nomes = [c[0] for c in cols]
        i_comp = nomes.index("competencia_cnes")
        idx = {n: i for i, n in enumerate(nomes)}
        atual = max((r[i_comp] for r in dados), default=None)
        presentes = {r[0] for r in dados}
        # origem_cadastro só existe nas linhas vindas dos arquivos do TabWin (recuperados)
        tem_origem = "origem_cadastro" in todas
        # nomes do cadastro com as abreviações por extenso (regra do projeto: nada abreviado)
        i_txt = [nomes.index(c_) for c_ in ("nome", "no_razao_social", "no_mantenedora") if c_ in nomes]
        # colunas que vão para a auxiliar (cadastro); o resto fica só na base do CNES
        fora = {"nu_proprietario", "no_proprietario", "no_razao_social", "competencia_cnes", "co_tipo_abrangencia",
                "ds_abrangencia", "co_motivo_desab", "ds_motivo_desab"}
        fora |= {n for n in nomes if n.startswith(("leitos_", "uti_", "unidade_intermediaria_", "unidade_coronariana_"))}
        manter = [n for n in nomes if n not in fora]

        def responsavel(r) -> str | None:
            """'CNPJ/CPF - Razão social' do responsável: documento pela regra do CNES (CNPJ do estabelecimento; sem
            ele, CPF; sem os dois, CNPJ da mantenedora) e o nome do mesmo titular."""
            doc = r[idx["nu_proprietario"]] if "nu_proprietario" in idx else None
            nome = r[idx["no_proprietario"]] if "no_proprietario" in idx else None
            if doc and not nome:   # bases antigas sem no_proprietario: CPF é sempre do próprio estabelecimento
                nome = r[idx["no_razao_social"]] if len(doc) == 11 or not r[idx["no_mantenedora"]] else r[idx["no_mantenedora"]]
            if not doc:
                return None
            d = re.sub(r"\D", "", doc)
            fmt = (f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}" if len(d) == 14 else
                   f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}" if len(d) == 11 else doc)
            return f"{fmt} - {expansoes.estabelecimento(nome)}" if nome else fmt

        linhas = []
        for r in dados:
            r = list(r)
            for i_ in i_txt:
                r[i_] = expansoes.estabelecimento(r[i_])
            org = r[len(nomes)] if tem_origem else None
            fonte = org or (f"CNES, base completa de {r[i_comp]:%m/%Y}" if r[i_comp] == atual else
                            f"CNES, base completa de {r[i_comp]:%m/%Y} (competência do último registro nos dados)")
            linhas.append((*(r[idx[n]] for n in manter), responsavel(r), *self._tipo_hospital(r[0], mec, fil, rjset), fonte))
        # códigos dos dados que não estão em nenhuma base publicada do CNES: nome do TabWin
        vazio = [None] * (len(manter) - 1)
        for k in sorted(obs - presentes):
            e = est.get(k, {})
            nome = expansoes.estabelecimento(e.get("nome") or mec.get(k) or fil.get(k))
            linhas.append((k, nome, *vazio, *self._tipo_hospital(k, mec, fil, rjset),
                           "TabWin (TAB_SIH): ausente da base do CNES da competência do último registro" if nome else None))
        desc = {
            "codigo": "Código CNES (rd.cnes, pa.pa_coduni).", "nome": "Nome fantasia.",
            "no_razao_social": "Razão social.",
            "co_municipio": "Município do estabelecimento (IBGE, 6 dígitos).",
            "uf_codigo": "UF do estabelecimento (IBGE).", "uf_sigla": "Sigla da UF do estabelecimento.",
            "tp_pfpj": "Pessoa física (1) ou jurídica (3).", "ds_pfpj": None,
            "nivel_dep": "Nível de dependência: individual (1) ou mantida por outra entidade (3).", "ds_nivel_dep": None,
            "nu_proprietario": "Documento do proprietário: CNPJ do estabelecimento; sem ele, CPF da pessoa física; "
                               "sem os dois, CNPJ da mantenedora.",
            "no_mantenedora": "Razão social da mantenedora.",
            "co_natureza_jur": "Natureza jurídica (CONCLA).", "ds_natureza_jur": None,
            "tp_unidade": "Tipo de unidade (classificação usada até 2023 e no TabWin).", "ds_tipo_unidade": None,
            "co_sub_tipo": "Subtipo da unidade.", "ds_sub_tipo": None,
            "co_tipo_estabelecimento": "Tipo de estabelecimento (classificação de 2023).", "ds_tipo_estabelecimento": None,
            "co_atividade_principal": "Atividade principal (classificação de 2023).", "ds_atividade_principal": None,
            "co_atividade_ensino": "Atividade de ensino e pesquisa.", "ds_atividade_ensino": None,
            "tp_gestao": "Tipo de gestão: municipal, estadual, dupla ou sem gestão.", "ds_gestao": None,
            "ativo": "Estabelecimento ativo na competência da base usada.",
        }
        tipos = {"INTEGER": "integer", "SMALLINT": "smallint", "BOOLEAN": "boolean", "DATE": "date", "VARCHAR": "text"}
        colunas = [(n, tipos[t], desc.get(n)) for n, t, *_ in cols if n in manter] + [
                   ("responsavel", "text", "Responsável pelo estabelecimento: CNPJ ou CPF e razão social, pela regra do "
                                           "documento do proprietário (CNPJ do estabelecimento; sem ele, CPF; sem os dois, "
                                           "CNPJ e razão social da mantenedora)."),
                   tipo_h, ("tipo_hospital_nome", "text", None),
                   ("fonte_nome", "text", "Origem dos dados: base completa do CNES (e competência), TabWin ou API pública.")]
        self.tabela("cnes_estabelecimentos", colunas, linhas,
                    "Estabelecimentos de saúde da base completa do CNES (estabelecimentos.saude.gov.br, competência mais "
                    "recente), inclusive desativados; os que aparecem nos dados e não estão na base mais recente vêm da "
                    "base da competência do último registro deles nos dados e, se não estiverem lá, do cadastro do "
                    "TabWin.")

    # ---- procedimentos SIGTAP com hierarquia e marcadores
    def procedimentos(self):
        A = self.aux
        nomes = {}
        for r in A.dbf("TB_SIGTAP.DBF"):
            k = _num(r.get("CHAVE"), "integer")
            if k is not None:
                nomes[k] = r.get("DS_REGRA")
        for r in A.dbf("TB_SIGTAW.DBF"):
            k = _num(r.get("IP_COD"), "integer")
            if k is not None:
                nomes[k] = r.get("IP_DSCR")
        grupo = {_num(r["CO_GRUPO"], "smallint"): r["NO_GRUPO"] for r in A.dbf("TB_GRUPO.DBF")}
        sub = {_num(r["CO_SUB_GRU"], "smallint"): r["NO_SUB_GRU"] for r in A.dbf("TB_SUBGR.DBF")}
        forma = {_num(r["CO_FORMA"], "integer"): r["NO_FORMA"] for r in A.dbf("TB_FORMA.DBF")}
        # SIGTAP oficial (todas as competências desde 2008): nomes completos (o DBF do TabWin corta em 60/100
        # caracteres) e atributos da competência mais recente em que o procedimento aparece
        sigtap = {int(r["codigo"]): r for r in referencias.ler("sigtap_procedimentos")}
        nomes.update({k: r["nome"] for k, r in sigtap.items()})
        financ = {int(r["codigo"]): r["nome"] for r in referencias.ler("sigtap_financiamentos")}

        def mes(c):   # AAAAMM → MM/AAAA
            return f"{c[4:6]}/{c[:4]}" if c and len(c) == 6 else None

        def valor(v):
            return float(v) if v not in (None, "") else None
        grupo.update({int(r["codigo"]): r["nome"] for r in referencias.ler("sigtap_grupos")})
        sub.update({int(r["codigo"]): r["nome"] for r in referencias.ler("sigtap_subgrupos")})
        forma.update({int(r["codigo"]): r["nome"] for r in referencias.ler("sigtap_formas")})

        codes = set(nomes) | {_num(v, "integer") for v in self.obs.get("proc", ())}
        codes.discard(None)
        linhas = []
        for k in sorted(codes):
            g, sg, fo = k // 100000000, k // 1000000, k // 10000
            t = sigtap.get(k) or {}
            cx = int(t["complexidade"]) if (t.get("complexidade") or "").isdigit() else None
            fi = int(t["financiamento"]) if (t.get("financiamento") or "").isdigit() else None
            situacao = None if not t else ("Excluído da Tabela SUS" if t.get("excluido_em") else "Ativo na Tabela SUS")
            linhas.append((k, expansoes.aplicar("proc_rea_procedimentos", "nome", nomes.get(k)),
                           g, grupo.get(g), sg, sub.get(sg), fo,
                           expansoes.aplicar("proc_rea_procedimentos", "forma_nome", forma.get(fo)),
                           cx, referencias.COMPLEXIDADES.get(cx), fi, financ.get(fi),
                           valor(t.get("valor_sh")), valor(t.get("valor_sa")), valor(t.get("valor_sp")),
                           situacao, mes(t.get("competencia_inicial")), mes(t.get("excluido_em"))))
        self.tabela("proc_rea_procedimentos", [
            ("codigo", "integer", "Código SIGTAP (rd.proc_rea / rd.proc_solic); exibido com 10 dígitos."),
            ("nome", "text", None),
            ("grupo_codigo", "smallint", "2 primeiros dígitos."), ("grupo_nome", "text", None),
            ("subgrupo_codigo", "smallint", "4 primeiros dígitos."), ("subgrupo_nome", "text", None),
            ("forma_codigo", "integer", "6 primeiros dígitos (forma de organização)."), ("forma_nome", "text", None),
            ("complexidade_codigo", "smallint", "Complexidade no SIGTAP (0 a 3)."), ("complexidade_nome", "text", None),
            ("financiamento_codigo", "smallint", "Tipo de financiamento no SIGTAP."), ("financiamento_nome", "text", None),
            ("valor_sh", "numeric", "Valor do serviço hospitalar na Tabela SUS (R$), na competência mais recente."),
            ("valor_sa", "numeric", "Valor do serviço ambulatorial na Tabela SUS (R$), na competência mais recente."),
            ("valor_sp", "numeric", "Valor do serviço profissional na Tabela SUS (R$), na competência mais recente."),
            ("situacao", "text", "Ativo ou excluído da Tabela SUS na competência mais recente."),
            ("competencia_inicial", "text", "Primeira competência (MM/AAAA) em que aparece na Tabela Unificada."),
            ("excluido_em", "text", "Competência (MM/AAAA) em que deixou de aparecer na Tabela Unificada; vazio se ativo.")],
            linhas, "Procedimentos SIGTAP com grupo, subgrupo, forma de organização, complexidade, financiamento e "
                    "valores. Fonte: Tabela Unificada do SUS (FTP do DATASUS), todas as competências desde 01/2008, "
                    "com os atributos da competência mais recente em que o procedimento aparece e a competência de "
                    "exclusão (se voltou à tabela, a marcação sai). Sem SIGTAP: TB_SIGTAW/TB_SIGTAP.DBF.")
        self.view("proc_solic_procedimentos", "proc_rea_procedimentos", "proc_solic")

    # ---- CID-10 com toda a hierarquia e listas (nomes oficiais completos do DATASUS)
    def cid10(self):
        A = self.aux
        desc, fmt, fonte = {}, {}, {}
        for r in A.dbf("CID10.DBF"):
            k = (r.get("CD_COD") or "").strip()
            if k:
                d = r.get("CD_DESCR") or ""
                m = re.match(r"^([A-Z]\d\d(?:\.\d)?)\s+(.*)$", d)
                fmt[k], desc[k] = (m.group(1), m.group(2)) if m else (None, d)
                fonte[k] = "DATASUS (CID10.DBF, abreviada)"
        scid = {(r.get("CD_COD") or "").strip(): r for r in A.dbf("S_CID.DBF")}
        for k, r in scid.items():  # S_CID cobre códigos ausentes de CID10.DBF
            if k and k not in desc and (d := r.get("CD_DESCR")):
                m = re.match(r"^([A-Z]\d\d(?:\.\d)?)\s+(.*)$", d)
                fmt[k], desc[k] = (m.group(1), m.group(2)) if m else (None, d)
                fonte[k] = "DATASUS (S_CID.DBF, abreviada)"
        # descrições inválidas no pacote ("CID NÇO IDENTIFICADO") contam como ausentes
        for k in [k for k, d in desc.items() if re.match(r"^CID N.O (IDENTIFICADO|INFORMADO)", (d or "").upper())]:
            desc[k] = None
        # nomes oficiais completos (tabelas CSV da CID-10 do DATASUS) e o par abreviada → completa
        def chave(t):   # compara sem acentos, maiúsculas e espaços duplicados
            return " ".join(unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower().split())
        por_extenso: dict[str, str] = {}
        oficiais = set()
        for r in referencias.ler("cid10_codigos"):
            desc[r["codigo"]], fonte[r["codigo"]] = r["descricao"], "DATASUS (CID-10, tabela oficial)"
            oficiais.add(r["codigo"])
            if r["descricao_abreviada"]:
                por_extenso.setdefault(chave(r["descricao_abreviada"]), r["descricao"])
        for k, (d, f) in complementos.CID10.items():  # códigos posteriores à tabela do DATASUS (atualizações da OMS)
            if not desc.get(k) or k not in oficiais:
                desc[k], fonte[k] = d, f
                oficiais.add(k)
        caps = [(r["inicio"], r["fim"], int(r["numero"]), r["nome"]) for r in referencias.ler("cid10_capitulos")]
        grps = [(r["inicio"], r["fim"], r["nome"]) for r in referencias.ler("cid10_grupos")]

        def faixa(lista, cat):
            # grupos são aninhados (C00-C97 contém C00-C14): fica o mais específico
            cands = [x for x in lista if x[0] <= cat <= x[1]]
            return max(cands, key=lambda x: (x[0], [-ord(ch) for ch in x[1]])) if cands else None

        def extenso(t, coluna):
            if not t:
                return t
            t = re.sub(r"^[A-Z]\d\d(?:\.[\d-])?\s+", "", t)
            return expansoes.aplicar("diag_princ_cid10", coluna, por_extenso.get(chave(t), t))
        # códigos: os oficiais (e complementos) + os presentes nos dados; códigos antigos que nenhum registro usa
        # ficam de fora (só existem abreviados nos arquivos do TabWin)
        def agravo(regra, coluna, c):
            if not regra:
                return None
            t = extenso(regra.desc, coluna)
            return desc.get(c) or desc.get(c[:3]) or t if expansoes.abreviado(t) else t
        codes = oficiais | self.obs.get("cid", set())
        # só a forma da CID-10 (a carga grava como nulo os códigos fora dela; ver ingestao.CID10_FORMA)
        codes = {c for c in codes if c and re.fullmatch(schema.CID10_FORMA, c) and c not in schema.CID10_INEXISTENTES}
        cap_cnv, grp_cnv, cat_cnv = A.cnv("CID10CAP.CNV"), A.cnv("CID10GRUPO.CNV"), A.cnv("CID10_3D.CNV")
        agr, blq = A.cnv("AGRAVONOT.CNV"), A.cnv("AGRAVOBLOQ.CNV")
        cs1, cs3 = A.cnv("SENSIVEISATB01.CNV"), A.cnv("SENSIVEISATB03.CNV")
        linhas = []
        for c in sorted(codes):
            ca = c[:3]
            cp = faixa(caps, ca) if len(c) >= 3 else None
            capn, capd = (cp[2], cp[3]) if cp else (None, None)
            if cp is None and cap_cnv and len(c) >= 3:   # capítulo fora da tabela oficial de 2008 (ex.: U)
                d = cap_cnv.desc(c)
                if d and (m := re.match(r"^([IVXL]+)\.\s*(.*)$", d)):
                    capn, capd = _roman(m.group(1)), extenso(m.group(2), "capitulo")
            gp = faixa(grps, ca) if len(c) >= 3 else None
            g_cod, g_nome = (f"{gp[0]}-{gp[1]}", gp[2]) if gp else (None, None)
            if gp is None and grp_cnv and len(c) >= 3:
                d = grp_cnv.desc(c)
                if d and not d.lower().startswith("não"):
                    g_nome = extenso(d.lstrip(". "), "grupo")
            catd = desc.get(ca) or (extenso(_semcodigo(cat_cnv.desc(ca)), "categoria") if cat_cnv else None)
            ag = agr.rule(c) if agr else None
            bl = blq.rule(c) if blq else None
            r1 = cs1.rule(c) if cs1 else None
            icsap_cond = r1.desc if r1 and r1.parent else None
            r3 = cs3.desc(c) if cs3 else None
            icsap_n = None
            if r3 and r3 != "----" and (m := re.match(r"^(\d+)\.", r3)):
                icsap_n = int(m.group(1))
            if c in oficiais:
                d1, f1 = desc.get(c), fonte.get(c)
            elif desc.get(c):   # presente nos dados, fora da tabela oficial: só existe a forma abreviada do TabWin
                d1, f1 = extenso(desc[c], "descricao"), fonte.get(c)
            else:
                d1, f1 = "Código não identificado na CID-10", "tabsus"
            linhas.append((
                c, fmt.get(c) or (c if len(c) <= 3 else f"{c[:3]}.{c[3:]}"), d1,
                ca, catd, g_cod, g_nome, capn, capd,
                agravo(ag, "agravo_notificacao", c), agravo(bl, "agravo_bloqueio", c),
                icsap_n, expansoes.ICSAP_GRUPOS.get(icsap_n) if icsap_n else None,
                expansoes.aplicar("diag_princ_cid10", "icsap_condicao", re.sub(r"^\d+\.\d+\s*", "", icsap_cond))
                if icsap_cond else None,
                f1))
        self.tabela("diag_princ_cid10", [
            ("codigo", "text", "CID-10 sem ponto, 3 ou 4 caracteres (rd.diag_princ e demais colunas de CID)."),
            ("codigo_formatado", "text", "Com ponto (ex.: A00.0)."),
            ("descricao", "text", "Descrição oficial completa (tabela CID-10 do DATASUS)."),
            ("categoria_codigo", "text", "3 caracteres."), ("categoria_descricao", "text", None),
            ("grupo_codigo", "text", "Agrupamento da CID-10 como faixa de categorias (ex.: A00-A09)."),
            ("grupo_nome", "text", None),
            ("capitulo_numero", "smallint", "1 a 22."), ("capitulo", "text", None),
            ("agravo_notificacao", "text", "Doença/agravo de notificação compulsória (AgravoNot.CNV)."),
            ("agravo_bloqueio", "text", "Agravo com bloqueio automático de pagamento (AgravoBloq.CNV)."),
            ("icsap_grupo_numero", "smallint", "Número do grupo de Condições Sensíveis à Atenção Primária (1 a 19)."),
            ("icsap_grupo", "text", "Grupo de Condições Sensíveis à Atenção Primária - Portaria SAS/MS 221/2008 "
                                    "(SENSIVEISATB03.CNV). NULL = não sensível."),
            ("icsap_condicao", "text", "Condição ICSAP detalhada (SENSIVEISATB01.CNV)."),
            ("fonte_descricao", "text", "Origem da descrição: tabela oficial do DATASUS ou complemento (atualização da CID-10 pela OMS).")],
            linhas, "CID-10 com categoria, grupo, capítulo, agravos de notificação e ICSAP como colunas, com os nomes "
                    "oficiais completos. Use para diag_princ; as views diagsec1..9_cid10, cid_asso_cid10, "
                    "cid_morte_cid10 e cid_notif_cid10 apontam para esta tabela. "
                    "Fontes: tabelas CSV da CID-10 (DATASUS), CID10.DBF, S_CID.DBF, CNVs.")
        for col in [*[f"diagsec{i}" for i in range(1, 10)], "cid_asso", "cid_morte", "cid_notif"]:
            self.view(f"{col}_cid10", "diag_princ_cid10", col)


# rótulos para códigos "não informado" que o DATASUS não descreve: (tabela, código, descrição)
ROTULOS_EXTRAS = [
]

# descrições trocadas (a do arquivo de origem não diz o que o código é). Nacionalidade: o NACION3D.CNV segue a
# numeração da tabela de nacionalidades da RAIS e marca como "Reservado" os códigos que não são países
# (leitura aprovada pelo usuário em 2026-12-07)
RENOMEAR = [
    ("nacional_nacionalidades", 20, "Brasileiro naturalizado"),
    ("nacional_nacionalidades", 48, "Outros latino-americanos"),
    ("nacional_nacionalidades", 49, "Outros asiáticos"),
    ("nacional_nacionalidades", 50, "Outras nacionalidades"),
]
