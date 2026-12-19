# SPDX-License-Identifier: AGPL-3.0-or-later
"""Atenção Primária (SIAPS): conjuntos aps.* lidos dos arquivos Parquet que estiverem no armazém.

O SIAPS não publica microdados, só o painel público "Práticas assistenciais" do Ministério da Saúde
(siaps.saude.gov.br/publico/praticas-assistenciais), com tabelas agregadas por município e competência. O coletor
(sync-tabsus) as baixa desse acesso público e as publica prontas no repositório de dados do Tabulador SUS no GitHub;
a sincronização baixa de lá o período escolhido (tabsus/aps_pacote.py). Os arquivos ficam em
<armazem>/fatos/aps_<tabela>/ano_arquivo=AAAA/AAAAMM.parquet e cada tabela vira um conjunto do painel.
Aqui ficam o formato de cada tabela (colunas e tipos), os rótulos dos códigos e o modelo do BI.

Colunas de cada arquivo: competencia (DATE, 1º dia do mês), as colunas da tabela (abaixo) e quantidade (BIGINT).
Os domínios (sih_aux.aps_*) usam também <armazem>/siaps/catalogos.json (capítulos e códigos CID-10/CIAP2 e
categorias profissionais do catálogo do SIAPS), se existir.
"""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass
from pathlib import Path

from .armazem import Armazem

ESQUEMA = "aps"

# faixa etária: código = ordem (1..12); 99 = sem informação
FAIXAS = [("<1", "Menor de 1 ano", 0, 1), ("1-4", "1 a 4 anos", 1, 5), ("5-9", "5 a 9 anos", 5, 10),
          ("10-14", "10 a 14 anos", 10, 15), ("15-19", "15 a 19 anos", 15, 20), ("20-29", "20 a 29 anos", 20, 30),
          ("30-39", "30 a 39 anos", 30, 40), ("40-49", "40 a 49 anos", 40, 50), ("50-59", "50 a 59 anos", 50, 60),
          ("60-69", "60 a 69 anos", 60, 70), ("70-79", "70 a 79 anos", 70, 80), ("80+", "80 anos e mais", 80, None)]
# raça/cor: a API usa 3 = amarela e 4 = parda; aqui vale o código do SIH/SIA (3 = parda, 4 = amarela)
NACIONALIDADES = [("1", 1, "Brasileira"), ("2", 2, "Brasileira naturalizada"), ("3", 3, "Estrangeira"),
                  ("SI", 9, "Sem informação")]
TIPOS_EQUIPE = [("ESF", "Equipe de Saúde da Família", "eSF"),
                ("EACS", "Equipe de Agentes Comunitários de Saúde", "eACS"),
                ("EMULTI", "Equipe Multiprofissional e Núcleo Ampliado de Saúde da Família", "eMulti/NASF"),
                ("EAB", "Equipe da Atenção Básica", "eAB"),
                ("ECR", "Equipe de Consultório na Rua", "eCR"),
                ("ESB", "Equipe de Saúde Bucal", "eSB"),
                ("EAPP", "Equipe de Atenção Primária Prisional", "eAPP"),
                ("EAP", "Equipe de Atenção Primária", "eAP")]
SEM_EQUIPE = ("SEM", "Sem equipe identificada", None)
DESFECHOS = {1: "Visita realizada", 2: "Visita recusada", 3: "Ausente"}
# motivos da visita: descrições por extenso (a API abrevia)
MOTIVOS = {1: "Cadastramento ou atualização", 2: "Busca ativa: consulta", 3: "Busca ativa: exame",
           4: "Busca ativa: vacina", 5: "Acompanhamento: gestante", 6: "Acompanhamento: puérpera",
           7: "Acompanhamento: recém-nascido", 8: "Acompanhamento: criança",
           9: "Acompanhamento: pessoa com desnutrição", 10: "Acompanhamento: pessoa com deficiência ou em reabilitação",
           11: "Acompanhamento: pessoa com hipertensão", 12: "Acompanhamento: pessoa com diabetes",
           13: "Acompanhamento: pessoa com asma", 14: "Acompanhamento: pessoa com doença pulmonar obstrutiva crônica ou enfisema",
           15: "Acompanhamento: pessoa com câncer", 16: "Acompanhamento: pessoa com outras doenças crônicas",
           17: "Acompanhamento: pessoa com hanseníase", 18: "Acompanhamento: pessoa com tuberculose",
           19: "Acompanhamento: pessoa domiciliada ou acamada", 20: "Acompanhamento: condições de vulnerabilidade social",
           21: "Acompanhamento: condicionalidades do Bolsa Família", 22: "Acompanhamento: saúde mental",
           23: "Acompanhamento: usuário de álcool", 24: "Acompanhamento: usuário de drogas",
           25: "Egresso de internação", 26: "Controle de ambientes e vetores",
           27: "Convite para atividades coletivas ou campanhas de saúde", 28: "Outros", 29: "Visita periódica",
           30: "Busca ativa: condicionalidades do Bolsa Família", 31: "Orientação e prevenção",
           32: "Acompanhamento: sintomáticos respiratórios", 33: "Acompanhamento: tabagista"}
# tipos de atividade coletiva (códigos da ficha de atividade coletiva do e-SUS APS; a API abrevia alguns nomes)
TIPOS_ATIVIDADE = {1: "Reunião de equipe", 2: "Reunião com outras equipes de saúde",
                   3: "Reunião intersetorial / conselho local de saúde / controle social", 4: "Educação em saúde",
                   5: "Atendimento em grupo", 6: "Avaliação / procedimento coletivo", 7: "Mobilização social"}
# categorias profissionais (códigos da API); descrições por extenso
CATEGORIAS = {1: "Administrador de unidade", 3: "Agente comunitário de saúde", 4: "Agente de ação social",
              5: "Agente de combate às endemias", 6: "Agente de saúde", 7: "Assistente social", 8: "Cirurgião-dentista",
              9: "Educador social", 10: "Enfermeiro", 11: "Farmacêutico", 12: "Fisioterapeuta", 13: "Fonoaudiólogo",
              14: "Médico", 15: "Médico veterinário", 16: "Nutricionista", 17: "Outros profissionais de nível médio",
              18: "Outros profissionais de nível superior", 19: "Profissional de educação física", 20: "Psicólogo",
              21: "Sanitarista", 22: "Técnico e auxiliar de enfermagem", 23: "Técnico e auxiliar de saúde bucal",
              24: "Terapeuta ocupacional", 25: "Naturólogo", 26: "Musicoterapeuta", 27: "Arteterapeuta",
              31: "Terapeuta holístico"}


# ------------------------------------------------------------------ tabelas


@dataclass
class Tabela:
    nome: str
    pratica: str
    rotulo: str
    medida: str
    tipos: dict[str, str]             # coluna → tipo DuckDB (sem competencia/quantidade)
    observacao: str = ""

    @property
    def colunas(self) -> list[str]:
        return list(self.tipos)


# prática → (nome, medida)
PRATICAS = {
    "ai": ("Atendimentos individuais", "Quantidade de atendimentos"),
    "od": ("Atendimentos odontológicos", "Quantidade de atendimentos"),
    "pr": ("Procedimentos", "Quantidade de procedimentos"),
    "vd": ("Visitas domiciliares", "Quantidade de visitas"),
    "ac": ("Atividades coletivas", "Quantidade de atividades coletivas"),
}
ORDEM_PRATICAS = ["ai", "od", "pr", "vd", "ac"]


def _tabelas() -> list[Tabela]:
    """Conjuntos carregados (decisão do usuário em 17/12/2026): só município × competência com o perfil de quem foi
    atendido. Registros sem sexo (e, em procedimentos, sem faixa etária) vêm por diferença entre a consulta sem o
    filtro e a soma das consultas filtradas."""
    sem_sexo = "Registros sem sexo informado aparecem como sexo ignorado (I), calculados por diferença do total."
    return [
        Tabela("ai_diagnostico", "ai", "Atendimentos individuais: diagnóstico ou problema (CID-10 e CIAP2), faixa etária e sexo",
               PRATICAS["ai"][1],
               {"municipio": "INTEGER", "diagnostico": "VARCHAR", "faixa_etaria": "SMALLINT", "sexo": "VARCHAR"},
               "Um atendimento com mais de um problema registrado conta em cada código: a soma dos diagnósticos "
               "passa do número de atendimentos. Cada código conta como foi registrado (CID-10 ou CIAP2); o painel do "
               "SIAPS, ao filtrar um capítulo inteiro, soma também os códigos equivalentes da outra classificação."),
        Tabela("od_faixa_sexo", "od", "Atendimentos odontológicos: faixa etária e sexo", PRATICAS["od"][1],
               {"municipio": "INTEGER", "faixa_etaria": "SMALLINT", "sexo": "VARCHAR"}, sem_sexo),
        Tabela("pr_procedimento", "pr", "Procedimentos: procedimento (SIGTAP), faixa etária e sexo", PRATICAS["pr"][1],
               {"municipio": "INTEGER", "procedimento": "INTEGER", "faixa_etaria": "SMALLINT", "sexo": "VARCHAR"},
               "Só procedimentos com código SIGTAP (cerca de 3/4 do total do painel). Registros sem faixa etária ou sem "
               "sexo informados aparecem juntos como faixa \"Sem informação\" e sexo ignorado (I), calculados por "
               "diferença do total de cada procedimento."),
        Tabela("vd_desfecho", "vd", "Visitas domiciliares: desfecho, faixa etária e sexo", PRATICAS["vd"][1],
               {"municipio": "INTEGER", "desfecho_visita": "SMALLINT", "faixa_etaria": "SMALLINT", "sexo": "VARCHAR"},
               sem_sexo + " Nos primeiros anos do e-SUS APS boa parte das visitas não tem sexo (28% em 01/2016)."),
        Tabela("ac_tipo", "ac", "Atividades coletivas: tipo de atividade", PRATICAS["ac"][1],
               {"municipio": "INTEGER", "tipo_atividade": "SMALLINT"},
               "Cada atividade tem um tipo; a soma dos tipos é o total de atividades."),
    ]


TABELAS: dict[str, Tabela] = {}


def tabelas() -> dict[str, Tabela]:
    if not TABELAS:
        TABELAS.update({t.nome: t for t in _tabelas()})
    return TABELAS


def arquivo_catalogo(arm: Armazem | None = None) -> Path:
    """Catálogo do SIAPS (capítulos e códigos CID-10/CIAP2, SIGTAP, categorias), gravado junto com os dados."""
    if arm is None:
        from . import config as cfgmod
        arm = Armazem(cfgmod.carregar())
    return Path(arm.raiz) / "siaps" / "catalogos.json"


def catalogo(arm: Armazem | None = None) -> dict:
    arq = arquivo_catalogo(arm)
    return json.loads(arq.read_text(encoding="utf-8")) if arq.exists() else {}


# ------------------------------------------------------------------ leitura (BI)


def tabelas_carregadas(arm: Armazem) -> list[Tabela]:
    return [t for t in tabelas().values() if any(Path(arm.dir_fato(f"aps_{t.nome}")).glob("ano_arquivo=*/*.parquet"))]


COMENTARIOS = {
    "ano_arquivo": "Ano da competência (partição).",
    "competencia": "Competência (1º dia do mês de realização).",
    "municipio": "Município (código IBGE de 6 dígitos) onde o registro foi feito. Ver sih_aux.munic_res_municipios",
    "diagnostico": "Diagnóstico ou problema avaliado: código da CID-10 (CID10:...) ou da CIAP2 (CIAP2:...). "
                   "Ver sih_aux.aps_diagnosticos",
    "faixa_etaria": "Faixa etária da pessoa atendida. Ver sih_aux.aps_faixas_etarias",
    "sexo": "Sexo da pessoa atendida. Ver sih_aux.pa_sexo_sexos",
    "raca_cor": "Raça/cor da pessoa atendida. Ver sih_aux.raca_cor_racas",
    "nacionalidade": "Nacionalidade da pessoa atendida. Ver sih_aux.aps_nacionalidades",
    "categoria_profissional": "Categoria profissional de quem registrou. Ver sih_aux.aps_categorias_profissionais",
    "tipo_equipe": "Tipo de equipe da Atenção Primária. Ver sih_aux.aps_tipos_equipe",
    "procedimento": "Procedimento da tabela SIGTAP. Ver sih_aux.proc_rea_procedimentos",
    "motivo_visita": "Motivo da visita domiciliar. Ver sih_aux.aps_motivos_visita",
    "desfecho_visita": "Desfecho da visita domiciliar. Ver sih_aux.aps_desfechos_visita",
    "tipo_atividade": "Tipo de atividade coletiva (98 = dado inconsistente, como a fonte o chama em 2016). Ver sih_aux.aps_tipos_atividade",
    "quantidade": "Quantidade (soma).",
}


UF_IBGE = {11: "RO", 12: "AC", 13: "AM", 14: "RR", 15: "PA", 16: "AP", 17: "TO", 21: "MA", 22: "PI", 23: "CE", 24: "RN",
           25: "PB", 26: "PE", 27: "AL", 28: "SE", 29: "BA", 31: "MG", 32: "ES", 33: "RJ", 35: "SP", 41: "PR", 42: "SC",
           43: "RS", 50: "MS", 51: "MT", 52: "GO", 53: "DF"}
COMENTARIOS["uf_arquivo"] = "UF do município (calculada do código IBGE). Ver sih_aux.uf_arquivo_unidades_federacao"


def colunas_fato(t: Tabela) -> list[dict]:
    cols = [("ano_arquivo", "smallint"), ("uf_arquivo", "character"), ("competencia", "date")] + \
           [(c, {"INTEGER": "integer", "SMALLINT": "smallint", "VARCHAR": "text"}[ty]) for c, ty in t.tipos.items()] + \
           [("quantidade", "bigint")]
    return [{"nome": c, "tipo": ty, "comentario": COMENTARIOS.get(c, ""), "expr": None} for c, ty in cols]


def sql_visao(arm: Armazem, t: Tabela) -> str:
    padrao = Path(arm.dir_fato(f"aps_{t.nome}")) / "ano_arquivo=*" / "*.parquet"
    cols = ", ".join(c for c in ["competencia", *t.tipos, "quantidade"])
    uf = "CASE municipio // 10000 " + " ".join(f"WHEN {k} THEN '{v}'" for k, v in UF_IBGE.items()) + " END AS uf_arquivo"
    return (f'CREATE OR REPLACE VIEW "{ESQUEMA}"."{t.nome}" AS SELECT ano_arquivo, {uf}, {cols} FROM '
            f"read_parquet('{padrao}', hive_partitioning = true, hive_types = {{'ano_arquivo': SMALLINT}})")


def _arquivos(arm: Armazem, t: Tabela) -> list[Path]:
    return sorted(Path(arm.dir_fato(f"aps_{t.nome}")).glob("ano_arquivo=*/[0-9][0-9][0-9][0-9][0-9][0-9].parquet"))


def contagens(arm: Armazem) -> dict[str, dict[str, int]]:
    """{"aps.ai_diagnostico": {"2026/BR": linhas, ...}}, lidas dos metadados dos arquivos Parquet."""
    from .recursos import duckdb_conectar
    out: dict[str, dict[str, int]] = {}
    con = None
    for t in tabelas_carregadas(arm):
        arqs = [str(a) for a in _arquivos(arm, t)]
        if not arqs:
            continue
        con = con or duckdb_conectar(2)
        for ano, n in con.execute("SELECT substr(parse_filename(file_name), 1, 4), sum(num_rows) "
                                  "FROM parquet_file_metadata(?) GROUP BY 1", [arqs]).fetchall():
            out.setdefault(f"{ESQUEMA}.{t.nome}", {})[f"{ano}/BR"] = int(n or 0)
    if con:
        con.close()
    return out


def atualizacoes(arm: Armazem) -> dict[str, tuple[str, str]]:
    """{"aps.ai_diagnostico": (data do arquivo mais novo ISO, última competência AAAA-MM-01)}."""
    out = {}
    for t in tabelas_carregadas(arm):
        arqs = _arquivos(arm, t)
        if arqs:
            comp = max(a.stem for a in arqs)
            em = dt.datetime.fromtimestamp(max(a.stat().st_mtime for a in arqs)).isoformat(timespec="seconds")
            out[f"{ESQUEMA}.{t.nome}"] = (em, f"{comp[:4]}-{comp[4:]}-01")
    return out


# ------------------------------------------------------------------ modelo do BI (complementa o modelo.toml)

FONTE = "Ministério da Saúde — SIAPS, painel público Práticas assistenciais (siaps.saude.gov.br)"
ROTULOS = {"ano_arquivo": "Ano da competência/processamento", "municipio": "Município do estabelecimento", "sexo": "Sexo",
           "faixa_etaria": "Faixa etária (SIAPS)", "raca_cor": "Raça/cor", "nacionalidade": "Nacionalidade",
           "diagnostico": "Diagnóstico ou problema (CID-10 ou CIAP2)",
           "categoria_profissional": "Categoria profissional (SIAPS)", "tipo_equipe": "Tipo de equipe",
           "procedimento": "Procedimento realizado", "motivo_visita": "Motivo da visita", "desfecho_visita": "Desfecho da visita",
           "tipo_atividade": "Tipo de atividade coletiva", "quantidade": "Quantidade"}
# mesmas pastas (nomes) dos outros conjuntos
PASTAS = {"Período": ["ano_arquivo", "competencia_mes"], "Local": ["municipio"],
          "Paciente": ["sexo", "faixa_etaria", "raca_cor", "nacionalidade"],
          "Profissional e equipe": ["categoria_profissional", "tipo_equipe"], "Diagnósticos": ["diagnostico"],
          "Procedimentos": ["procedimento"], "Visita": ["motivo_visita", "desfecho_visita"],
          "Atividade": ["tipo_atividade"]}


# nome curto no seletor de tabelas do painel (sufixo do nome da tabela → complemento)
CURTOS = {"diagnostico": " por diagnóstico", "faixa_sexo": " por faixa etária e sexo",
          "procedimento": " por procedimento (SIGTAP)", "desfecho": " por desfecho", "tipo": " por tipo de atividade"}


def modelo_bi(arm: Armazem) -> dict:
    fatos, metricas, derivadas = {}, [], []
    for t in tabelas_carregadas(arm):
        f = f"{ESQUEMA}.{t.nome}"
        cols = {"ano_arquivo", "competencia_mes", *t.tipos}
        fatos[f] = {
            "sistema": "SIAPS", "fonte": FONTE, "rotulo": f"APS — {t.rotulo}",
            "rotulo_curto": PRATICAS[t.pratica][0] + CURTOS.get(t.nome.split("_", 1)[1], ""), "ocultar_registros": True,
            "registro": "Linhas da tabela agregada",
            "descricao_registro": "Número de linhas da tabela agregada (município × categorias × mês): não é número de "
                                  f"atendimentos nem de pessoas. Use a {t.medida.lower()}.",
            "valor_padrao": "quantidade", "linhas_por_segundo": 300_000_000,
            "equivalencias": {"competencia": "ano_arquivo"},
            "esconder": ["uf_arquivo", "competencia", "quantidade"],
            "pastas": {p: [c for c in cs if c in cols] for p, cs in PASTAS.items() if any(c in cols for c in cs)},
            "rotulos": {k: v for k, v in ROTULOS.items() if k in cols or k == "quantidade"},
        }
        metricas.append({"fato": f, "id": "quantidade", "rotulo": t.medida, "tipo": "soma", "var": "quantidade",
                         "descricao": f"{t.medida} registrada no e-SUS APS (soma). {t.observacao}".strip()})
        derivadas.append({"fato": f, "id": "competencia_mes", "base": "competencia", "grao": "mes",
                          "rotulo": "Mês/Ano da competência/processamento", "descricao": "Mês e ano em que o registro foi feito."})
    return {"fatos": fatos, "metricas": metricas, "derivadas": derivadas}
