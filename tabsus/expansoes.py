# SPDX-License-Identifier: AGPL-3.0-or-later
"""Textos por extenso para descrições que chegam abreviadas no pacote do TabWin e que não têm uma
fonte oficial completa em arquivo (as que têm — CID-10, SIGTAP, CBO — vêm de `referencias/`).

Regra: nenhuma palavra cortada ou reduzida nas tabelas auxiliares. Siglas consagradas (SUS, FAEC,
CNRAC, AES, UF) ficam. `tabsus dominios` aplica tudo isto; `tests/validar_textos.py` procura sobras.
"""
from __future__ import annotations

import re
import unicodedata

# (tabela, coluna) -> {texto original: texto por extenso}
TEXTOS: dict[tuple[str, str], dict[str, str]] = {
    # códigos antigos da CID-10 (fora da tabela oficial atual) que ainda aparecem no PA, com a descrição
    # abreviada do CID10.DBF do TabWin
    ("diag_princ_cid10", "descricao"): {
        "Febre c/calafrios": "Febre com calafrios",
        "Fasciite NCOP": "Fasciite não classificada em outra parte",
        "Fenda palatina NE bilateral": "Fenda palatina não especificada, bilateral",
    },
    ("car_int_carater", "descricao"): {
        "Acidente no local trabalho ou a serv da empresa": "Acidente no local de trabalho ou a serviço da empresa",
        "Outros tipo de acidente de trânsito": "Outros tipos de acidente de trânsito",
        "Out tp lesões e envenen por agent quím físicos": "Outros tipos de lesões e envenenamentos por agentes químicos ou físicos",
    },
    ("fonte_orc_fontes", "descricao"): {
        "Branco Ignorado": "Em branco ou ignorado",
        "MOD.1-SERVICO DE SAUDE - AES": "Modalidade 1 - Serviço de saúde - AES",
        "MOD.2-EQUIPE VOLANTES-AES": "Modalidade 2 - Equipes volantes - AES",
        "CREDITO FINANC.PARC.VENCIDAS E VICENDAS": "Crédito financeiro de parcelas vencidas e vincendas",
        "CREDITO FINANCEIRO TRANSACAO TRIBUTARIA": "Crédito financeiro de transação tributária",
    },
    ("faec_tp_subtipos", "descricao"): {
        "FAEC CNRAC (21012-cód ant à tab unif-vál p/2008-01)":
            "FAEC CNRAC (21012 - código anterior à Tabela Unificada, válido para a competência 2008-01)",
        "FAEC Eletiv(21014-cód ant à tab unif-vál p/2008-01)":
            "FAEC Eletivas (21014 - código anterior à Tabela Unificada, válido para a competência 2008-01)",
        "Implementar Cirg. CV Pediátrica": "Implementar Cirurgia Cardiovascular Pediátrica",
    },
    ("cobranca_motivos", "descricao"): {
        "Alta com previsão de retorno p/acomp do paciente": "Alta com previsão de retorno para acompanhamento do paciente",
        "Permanência proc doação órg, tec, cél-doador vivo":
            "Permanência por processo de doação de órgãos, tecidos e células - doador vivo",
        "Permanência proc doação órg, tec, cél-doador morto":
            "Permanência por processo de doação de órgãos, tecidos e células - doador morto",
    },
    ("nacional_nacionalidades", "descricao"): {
        "Antigua e. dep. barbuda": "Antígua e Barbuda",
        "Estados assoc. das antilhas": "Estados Associados das Antilhas",
        "St. pierre et miquelon": "Saint-Pierre e Miquelon",
        "Territ. britanico do oceano indico": "Território Britânico do Oceano Índico",
        "Terr. antartico da australia": "Território Antártico Australiano",
    },
    ("cnes_estabelecimentos", "nome_hu"): {
        "Complexo do HC da Univ.Fed. do Paraná (CHC-UFPR)": "Complexo do Hospital de Clínicas da Universidade Federal do Paraná (CHC-UFPR)",
        "HC da Univ. Federal de Minas Gerais (HC-UFMG)": "Hospital das Clínicas da Universidade Federal de Minas Gerais (HC-UFMG)",
        "HC da Univ. Federal de Pernambuco (HC-UFPE)": "Hospital das Clínicas da Universidade Federal de Pernambuco (HC-UFPE)",
        "HC da Univ. Feder. do Triângulo Mineiro (HC-UFTM)": "Hospital de Clínicas da Universidade Federal do Triângulo Mineiro (HC-UFTM)",
        "HE da Univ. Federal de Pelotas (HE-UFPel)": "Hospital Escola da Universidade Federal de Pelotas (HE-UFPel)",
        "HU da Univ. Federal da Grande Dourados (HU-UFGD)": "Hospital Universitário da Universidade Federal da Grande Dourados (HU-UFGD)",
        "HU da Univ. Federal de Juiz de Fora (HU-UFJF)": "Hospital Universitário da Universidade Federal de Juiz de Fora (HU-UFJF)",
        "HU da Univ. Federal de Santa Catarina (HU-UFSC)": "Hospital Universitário da Universidade Federal de Santa Catarina (HU-UFSC)",
        "HU da Univ. Federal de Santa Maria (HUSM-UFSM)": "Hospital Universitário da Universidade Federal de Santa Maria (HUSM-UFSM)",
        "HU da Univ. Federal de Säo Carlos (HU-Ufscar)": "Hospital Universitário da Universidade Federal de São Carlos (HU-UFSCar)",
        "HU da Univ. Fed. Vale do S. Francisco (HU-Univasf)": "Hospital Universitário da Universidade Federal do Vale do São Francisco (HU-Univasf)",
        "HU Dr. Miguel Riet Correa Junior (HU-Furg)": "Hospital Universitário Doutor Miguel Riet Corrêa Júnior (HU-FURG)",
        "Maternidade Victor F. do Amaral (MVFA-UFPR)": "Maternidade Victor Ferreira do Amaral (MVFA-UFPR)",
    },
    ("munic_res_municipios", "macrorregiao_saude_nome"): {
        "VALE DO S.FRANCISCO E ARARIPE": "VALE DO SÃO FRANCISCO E ARARIPE",
    },
    ("munic_res_municipios", "territorio_cidadania_nome"): {
        "Terra Indíg Raposa S. do Sol S.Marcos - RR": "Terra Indígena Raposa Serra do Sol e São Marcos - RR",
    },
    ("proc_rea_procedimentos", "nome"): {
        "COLETA DE LINFA PARA PESQUISA DE M. LEPRAE": "COLETA DE LINFA PARA PESQUISA DE MYCOBACTERIUM LEPRAE",
        "CONJ.TROCA P/DPA (PACIENTE-MES C/ INSTALACAO DOMICILIAR E MANUTENCAO DA MAQUINA CICLADORA)":
            "CONJUNTO DE TROCA PARA DPA (PACIENTE-MÊS COM INSTALAÇÃO DOMICILIAR E MANUTENÇÃO DA MÁQUINA CICLADORA)",
    },
    ("proc_rea_procedimentos", "forma_nome"): {
        "Coleta e exames para ident. de doador de célula-tronco hematopoéticas (busca internacional/nacional)":
            "Coleta e exames para identificação de doador de células-tronco hematopoéticas (busca internacional/nacional)",
        "Nucleosídeo e nucleotídeo (excl. inibidores da transcriptase reversa)":
            "Nucleosídeo e nucleotídeo (exceto inibidores da transcriptase reversa)",
    },
    ("sp_pf_cbo_ocupacoes", "descricao"): {
        "Trabalhador da exploração de árvores e arbustos produtores de substâncias aromát., medic. e tóxicas":
            "Trabalhador da exploração de árvores e arbustos produtores de substâncias aromáticas, medicinais e tóxicas",
    },
    ("diag_princ_cid10", "pacto_atencao_basica"): {
        "INTDIABET1": "Internações por diabetes mellitus e suas complicações",
    },
    ("diag_princ_cid10", "icsap_condicao"): {
        "Abscesso cutâneo furúnculo e carbúnculo": "Abscesso cutâneo, furúnculo e carbúnculo",
        "Bronquite ñ especif como aguda ou crônica": "Bronquite não especificada como aguda ou crônica",
        "Com complicações (renais,oftalm. etc.)": "Com complicações (renais, oftálmicas e outras)",
        "Infecção aguda VAS": "Infecção aguda das vias aéreas superiores",
        "Infecção do trato urinário de localização NE": "Infecção do trato urinário de localização não especificada",
        "Kwashiokor/out.formas desnut. prot. calórica": "Kwashiorkor e outras formas de desnutrição proteico-calórica",
        "Nefrite túbulo-intersticial NE aguda crônica": "Nefrite túbulo-intersticial não especificada como aguda ou crônica",
        "Outras afecções inflam. da vagina e da vulva": "Outras afecções inflamatórias da vagina e da vulva",
        "Outras doenças inflamatórias pélvicas feminin": "Outras doenças inflamatórias pélvicas femininas",
        "Outras doenças pulmonares obstrutiv crônicas": "Outras doenças pulmonares obstrutivas crônicas",
        "Outras infecções local. pele e tec.subcutâneo": "Outras infecções localizadas da pele e do tecido subcutâneo",
        "Pneumonia bacteriana NE": "Pneumonia bacteriana não especificada",
        "Pneumonia lobar NE": "Pneumonia lobar não especificada",
        "Pneumonia por Haemophilus infuenzae": "Pneumonia por Haemophilus influenzae",
        "Pneumonia por Streptococus": "Pneumonia por Streptococcus",
        "Febre Amarela": "Febre amarela", "Febre Reumática": "Febre reumática",
        "Meningite Tuberculosa": "Meningite tuberculosa", "Outras Tuberculoses": "Outras tuberculoses",
        "Tuberculose Miliar": "Tuberculose miliar", "Tuberculose Pulmonar": "Tuberculose pulmonar",
    },
}

# Grupos de Condições Sensíveis à Atenção Primária — Portaria SAS/MS nº 221/2008 (Anexo)
ICSAP_GRUPOS = {
    1: "Doenças preveníveis por imunização e condições sensíveis",
    2: "Gastroenterites infecciosas e complicações",
    3: "Anemia",
    4: "Deficiências nutricionais",
    5: "Infecções de ouvido, nariz e garganta",
    6: "Pneumonias bacterianas",
    7: "Asma",
    8: "Doenças pulmonares",
    9: "Hipertensão",
    10: "Angina",
    11: "Insuficiência cardíaca",
    12: "Doenças cerebrovasculares",
    13: "Diabetes mellitus",
    14: "Epilepsias",
    15: "Infecção no rim e trato urinário",
    16: "Infecção da pele e tecido subcutâneo",
    17: "Doença inflamatória de órgãos pélvicos femininos",
    18: "Úlcera gastrointestinal",
    19: "Doenças relacionadas ao pré-natal e parto",
}

# Regiões metropolitanas do TabWin: nomes abreviados e subdivisões (núcleo, expansão, colar, entorno)
_RM_NOMES = [
    (r"^B\.?\s?Horizonte\b", "Belo Horizonte"), (r"^F\.?\s?de Santana\b", "Feira de Santana"),
    (r"^Alto V\.Itajaí\b", "Alto Vale do Itajaí"), (r"^Foz R\.Itajaí\b", "Foz do Rio Itajaí"),
    (r"^Vale Itajaí\b", "Vale do Itajaí"), (r"^Vale R\.Cuiabá\b", "Vale do Rio Cuiabá"),
    (r"^Norte/Nordest\b", "Norte/Nordeste Catarinense"), (r"^DF e Entorno\b", "Distrito Federal e Entorno"),
    (r"^Petrolina/Juazeiro-PE/BA$", "Petrolina/Juazeiro - PE/BA"),
    (r"^V\.Paraíba/Lit Nort (\d) -SP$", r"Vale do Paraíba e Litoral Norte - sub-região \1 - SP"),
]
_RM_PARTES = [(r" - (núc|núcl|núcleo) - ", " (núcleo metropolitano) - "), (r" - exp - ", " (área de expansão) - "),
              (r" - colar - ", " (colar metropolitano) - "), (r" - ent - ", " (entorno metropolitano) - ")]


def regiao_metropolitana(nome: str | None) -> str | None:
    if not nome:
        return nome
    for a, b in _RM_NOMES:
        nome = re.sub(a, b, nome)
    for a, b in _RM_PARTES:
        nome = re.sub(a, b, nome)
    return nome


ABREVIADO = re.compile(r"(?<!\w)(p|c|s|ñ)/|\bNE\b|\bNCOP\b|\b[A-Z]\.[a-z]|\b(especific|transm|Outr|outr|doenc|Infecç)\b")


def abreviado(texto: str | None) -> bool:
    """Ainda tem abreviação típica do TabWin (p/, NE, E.granulosus, especific...)?"""
    return bool(texto and ABREVIADO.search(texto))


def aplicar(tabela: str, coluna: str, texto: str | None) -> str | None:
    if texto is None:
        return None
    return TEXTOS.get((tabela, coluna), {}).get(texto, texto)


# ---- nomes do cadastro do CNES (nome fantasia, razão social, mantenedora): vêm em maiúsculas, sem acento
# e muitas vezes abreviados para caber no campo. As regras agem só sobre palavras inteiras em maiúsculas
# (texto em caixa mista não é tocado) e só onde a leitura é inequívoca; siglas (SUS, UBS, CAPS, APAE,
# LTDA, ME, EIRELI, S/A, S.A., S.C.) e iniciais de pessoas ficam como estão.

# nomes inteiros cuja abreviação depende do contexto (a mesma abreviação quer dizer outra coisa em outro nome)
ESTABELECIMENTO_NOMES: dict[str, str] = {
    "FUNDACAO DE APOIO AO DES.INST.CIENT.E TEC. DA UNIV.EST.DE PG":
        "FUNDACAO DE APOIO AO DESENVOLVIMENTO INSTITUCIONAL, CIENTÍFICO E TECNOLÓGICO DA UNIVERSIDADE ESTADUAL "
        "DE PONTA GROSSA",
    "CONSORCIO INTERM.DE SAUDE DOS MUN. MICR.DO ALTO RIO GRANDE":
        "CONSORCIO INTERMUNICIPAL DE SAUDE DOS MUNICÍPIOS DA MICRORREGIÃO DO ALTO RIO GRANDE",
    "CYTOLAB - LAB. DE ANAT. PATOL. CITOL. DIAG. E ANALISES CLIN":
        "CYTOLAB - LABORATÓRIO DE ANATOMIA PATOLÓGICA, CITOLOGIA, DIAGNÓSTICO E ANALISES CLÍNICAS",
    "CONS.INTER. DE SAUDE REDE URG.MACRO NORDESTE/JEQUITINHONHA":
        "CONSÓRCIO INTERMUNICIPAL DE SAUDE DA REDE DE URGÊNCIA DA MACRORREGIÃO NORDESTE/JEQUITINHONHA",
    "CONSORCIO INT. DE URG. E EMERG. DO NOROESTE DO PR - CIUENP":
        "CONSORCIO INTERMUNICIPAL DE URGÊNCIA E EMERGÊNCIA DO NOROESTE DO PR - CIUENP",
    "OAS ENGENHARIA E PARTICIPACOES S/A CONS. MEDICO": "OAS ENGENHARIA E PARTICIPACOES S/A CONSULTÓRIO MEDICO",
    "PREFEITURA MUNICIPAL DE SAUDE DE CEL. DOM. SOARES": "PREFEITURA MUNICIPAL DE SAUDE DE CORONEL DOMINGOS SOARES",
    "FUNDACAO DE VIGILANCIA EM SAUDE DO AMAZONAS DRA. ROSEMARY CO":
        "FUNDACAO DE VIGILANCIA EM SAUDE DO AMAZONAS DOUTORA ROSEMARY COSTA PINTO",
    "PREFEITURA M SEN MOD GONCALVES": "PREFEITURA MUNICIPAL SENADOR MODESTINO GONÇALVES",
    "VOTORANTIM CIMENTOS N NE S A": "VOTORANTIM CIMENTOS NORTE NORDESTE S A",
    "COMERCIAL DE PRODUTOS FARMACEUTICOS DA CIDADE DE TANCREDO NE":
        "COMERCIAL DE PRODUTOS FARMACEUTICOS DA CIDADE DE TANCREDO NEVES",
    "ESCOLA DE EDUCACAO BASICA REVIVER MOD EDUC ESP":
        "ESCOLA DE EDUCACAO BASICA REVIVER MODALIDADE EDUCAÇÃO ESPECIAL",
    "ESCOLA EMILIO MUDREY D INF E ENS FUND NA MOD EDUC ESPECIAL":
        "ESCOLA EMILIO MUDREY DE EDUCAÇÃO INFANTIL E ENSINO FUNDAMENTAL NA MODALIDADE EDUCAÇÃO ESPECIAL",
    "ESCOLA JOAO PAULO II EDUC INF E ENS FUND MOD EDUC ESPEC":
        "ESCOLA JOAO PAULO II EDUCAÇÃO INFANTIL E ENSINO FUNDAMENTAL MODALIDADE EDUCAÇÃO ESPECIAL",
    "ESCOLA ELENITA ALMEIDA FERREIRA MOD EDUCACAO ESPECIAL": "ESCOLA ELENITA ALMEIDA FERREIRA MODALIDADE EDUCACAO ESPECIAL",
}

# abreviação seguida de ponto -> por extenso (o ponto sai; "DR.HUGO" vira "DOUTOR HUGO")
ESTABELECIMENTO_PONTO: dict[str, str] = {
    "ADMINIST": "ADMINISTRAÇÃO", "ANAL": "ANÁLISES", "ASSIST": "ASSISTÊNCIA", "ASSOC": "ASSOCIAÇÃO",
    "CEL": "CORONEL", "DR": "DOUTOR", "DRA": "DOUTORA", "EMERG": "EMERGÊNCIA", "EST": "ESTADO",
    "ESTIV": "ESTIVA", "FUND": "FUNDAÇÃO", "HOSP": "HOSPITAL", "INTERM": "INTERMUNICIPAL",
    "INTERMUN": "INTERMUNICIPAL", "LAB": "LABORATÓRIO", "MATER": "MATERNIDADE", "MICOL": "MICOLOGIA",
    "MUN": "MUNICIPAL", "MUNIC": "MUNICIPAL", "PATOL": "PATOLOGIA", "PATOLOG": "PATOLÓGICA",
    "PREF": "PREFEITURA", "PROF": "PROFESSOR", "PROFA": "PROFESSORA", "REAB": "REABILITAÇÃO",
    "SEC": "SECRETARIA", "SOC": "SOCIEDADE", "SOCIE": "SOCIEDADE", "STA": "SANTA", "STO": "SANTO",
    "TRAB": "TRABALHADORES", "URG": "URGÊNCIA",
}

_P = r"(?<![\w.])"      # início de palavra (nem letra nem ponto antes: "S.A." e iniciais ficam)
_F = r"(?![\w])"        # fim de palavra
_SEGUE = r"(?=\s+[A-Z])"  # seguida de outra palavra
# abreviações sem ponto, só nos contextos em que não há dúvida (padrão, substituição), aplicadas em ordem
_ESTABELECIMENTO_REGRAS = [(re.compile(a), b) for a, b in [
    # Nossa Senhora
    (rf"{_P}(?:N|NS|NSA|NOS|NOSSA)\s+SRA{_F}", "NOSSA SENHORA"), (rf"{_P}NSRA{_F}", "NOSSA SENHORA"),
    (rf"{_P}N\s+S(?=\s+(?:DA|DE|DO|DAS|DOS|APARECIDA)\b)", "NOSSA SENHORA"),
    (rf"(?<=\s)NS(?=\s+(?:DA|DE|DO|DAS|DOS|APARECIDA|DORES)\b)", "NOSSA SENHORA"),
    # santos e santas (no início do nome só "STA CASA": "STA HOSPITALAR" é nome de empresa)
    (rf"{_P}ESP\s+STO(?=\s+(?:DO|PINHAL)\b)", "ESPÍRITO SANTO"),
    (rf"^STA(?=\s+CASA\b)", "SANTA"), (rf"(?<=\s)STA{_SEGUE}", "SANTA"), (rf"(?<=\s)STO{_SEGUE}", "SANTO"),
    (rf"{_P}STOS{_SEGUE}", "SANTOS"),
    # títulos antes de nome de pessoa ou de município
    (rf"{_P}DR(?:º|°)?{_SEGUE}", "DOUTOR"), (rf"{_P}DRA{_SEGUE}", "DOUTORA"),
    (rf"(?<!DOS )(?<!DAS )(?<!DE )(?<! E ){_P}PROFA?(?=\s+(?!(?:DE|DA|DO|DOS|DAS|E)\b)[A-Z])",
     lambda m: "PROFESSORA" if m.group(0).endswith("A") else "PROFESSOR"),
    (rf"(?<=\s)PRES(?=\s+(?:PRUDENTE|PRUDEN|PTE|EPITACIO|EPITA|VENCESLAU|BERNARDES|FIGUEIREDO|CASTELO|"
     rf"KUBITSCHEK|JUSCELINO|DUTRA|MEDICI|OLEGARIO|TANCREDO|GETULIO|VARGAS|SARNEY)\b)", "PRESIDENTE"),
    (rf"(?<=\s)MAL(?=\s+(?:THAUMATURGO|CANDIDO|RONDON|DEODORO|FLORIANO|HERMES)\b)", "MARECHAL"),
    (rf"(?<=\s)SEN(?=\s+(?!(?:SERVICOS|MEDICINA|E)\b)[A-Z])", "SENADOR"),
    (rf"(?<!\bDO )(?<=\s)GOV(?=\s+(?!(?:POLICIA|CNPJ|LTDA)\b)[A-Z])", "GOVERNADOR"),
    (rf"(?<!\bESPACO )(?<!\bLAB )(?<!\bFARMACIA )(?<!\bPRO )(?<=\s)CEL(?=\s+(?!(?:LTDA|FILIAL|CORPO|MATRIZ|LABORATORIO)\b)[A-Z])",
     "CORONEL"),
    # diocese e arquidiocese ("OBRAS SOCIAIS DA DIOC DE R BRANCO")
    (rf"{_P}(ARQ|ARQUI)?DIOC(?=\s+(?:DE|DO|DA)\b)", lambda m: "ARQUIDIOCESE" if m.group(1) else "DIOCESE"),
    (rf"(?<=\bDIOCESE DE )R(?=\s+BRANCO\b)", "RIO"),
    # prefeitura, secretaria e outros órgãos municipais
    (rf"^PREF(?=\s+(?:M|MUN|MUNI|MUNIC|MUNICIPAL|DO)\b)", "PREFEITURA"),
    (rf"^SEC(?=\s+(?:MUN|MUNI|MUNIC|MUNICIPAL|DE|DA|DO|ESTADUAL)\b)", "SECRETARIA"),
    (rf"(?<=\bPREFEITURA )(?:M|MUN|MUNI|MUNIC){_F}", "MUNICIPAL"),
    (rf"\b(SECRETARIA|HOSPITAL|CENTRO|UNIDADE|FUNDO|POLICLINICA|AMBULATORIO|LABORATORIO|ESCOLA|POSTO|"
     rf"CLINICA|MATERNIDADE|CONSORCIO) (?:MUN|MUNI|MUNIC){_F}", r"\1 MUNICIPAL"),
    (rf"\b(DO|NO) (?:MUN|MUNIC){_F}", r"\1 MUNICÍPIO"), (rf"(?<=\bDOS )(?:MUN|MUNIC){_F}", "MUNICÍPIOS"),
    # hospital, associação, fundação (fora de "SERVICOS MEDICOS E HOSP", "MEDICOS ASSOC", "ENS FUND")
    (rf"(?<!\bE )(?<!\bMED )(?<!\bSERV )(?<!\bSERVICOS )(?<!\bSECAO ){_P}HOSP(?=\s+(?:MUN|MUNICIPAL|REG|REGIONAL|"
     rf"MAT|MATERN|MATERNIDADE|DE|DO|DA|DAS|DOS|SAO|SANTA|SANTO|NOSSA|DOUTOR|DOUTORA|PROFESSOR|UNIV|"
     rf"UNIVERSITARIO|GERAL|INFANTIL|ESTADUAL|EVANGELICO|ESPIRITA|MILITAR|UNIMED|ESCOLA|DIA)\b)(?!\s+E\s+AMB)", "HOSPITAL"),
    (rf"^HOSP(?=\s+E\s+(?:MAT|MATERN|MATERNIDADE)\b)", "HOSPITAL"),
    (rf"^ASSOC(?=\s+[A-Z])", "ASSOCIAÇÃO"), (rf"(?<=\s)ASSOC(?=\s+(?:DE|DOS|DAS|DO|DA)\b)", "ASSOCIAÇÃO"),
    (rf"^FUND(?=\s+[A-Z])", "FUNDAÇÃO"), (rf"(?<!\bENS )(?<!\bINF )(?<=\s)FUND(?=\s+(?:DE|DO|DA|NAC)\b)", "FUNDAÇÃO"),
    # módulos de saúde da família e modalidades da Academia da Saúde
    (rf"(?<=\bFAMILIA )MOD(?=\s+[IVX]+\b)", "MÓDULO"), (rf"(?<=\bFELIZ )MOD(?=\s+[IVX]+\b)", "MÓDULO"),
    (rf"(?<=\bSAUDE )MOD(?=\s+AMPLIADA\b)", "MODALIDADE"),
    (rf"(?<=\bDO )NE(?=\s+LTDA\b|$)", "NORDESTE"),
]]


def estabelecimento(texto: str | None) -> str | None:
    """Nome do cadastro do CNES com as abreviações inequívocas por extenso."""
    if not texto:
        return texto
    if texto in ESTABELECIMENTO_NOMES:
        return _sem_acento(ESTABELECIMENTO_NOMES[texto])
    t = re.sub(r"(?<!\w)([A-Z]+)\.\s*", lambda m: (ESTABELECIMENTO_PONTO[m.group(1)] + " ")
               if m.group(1) in ESTABELECIMENTO_PONTO else m.group(0), texto)
    for _ in range(2):   # uma regra pode abrir o contexto de outra ("HOSP MUN" -> "HOSPITAL MUN" -> ...)
        for a, b in _ESTABELECIMENTO_REGRAS:
            t = a.sub(b, t)
    t = re.sub(r" {2,}", " ", t).strip()
    t = t if t != re.sub(r" {2,}", " ", texto).strip() else texto
    return _sem_acento(t)


def _sem_acento(texto: str) -> str:
    """Os nomes do cadastro do CNES vêm sem acento; as expansões seguem o mesmo padrão."""
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode("ascii") \
        if not texto.isascii() else texto


# CIAP2 (catálogo do SIAPS): textos com abreviações próprias, escritos por extenso
CIAP2: dict[str, str] = {}
