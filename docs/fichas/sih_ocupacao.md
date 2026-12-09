# Ficha técnica — Ocupação de leitos SUS (SIH × CNES)

**Conjunto:** Ocupação de leitos SUS (SIH × CNES)  
**Fonte:** DATASUS — SIH/SUS (RD e SP) e CNES (leitos)  
**Origem dos arquivos:** Calculada neste computador a partir do RD, do SP e dos arquivos mensais de leitos do CNES (FTP do DATASUS, /dissemin/publicos/CNES/200508_/Dados/LT, LTUFAAMM.dbc).  
**Unidade de registro:** Número de linhas da tabela de ocupação (estabelecimento × modalidade do leito × mês): não é número de internações nem de leitos.  
**Cobertura:** anos 2016 a 2026, 27 UFs  

## Observações

- Taxa de ocupação = pacientes-dia ÷ leitos-dia × 100, calculada depois de somar (soma ÷ soma) no recorte escolhido.
- Leitos-dia = leitos do CNES no mês × dias do mês. O mês do CNES é o mesmo da competência de processamento da AIH.
- Pacientes-dia das unidades intensivas e intermediárias: diárias cobradas no SP (grupo 08.02.01); dos demais leitos: dias de permanência da AIH menos os dias nessas unidades, na modalidade dada pela especialidade do leito.
- A AIH é registrada no mês de processamento: uma permanência longa conta inteira no mês em que foi apresentada. A taxa anual é mais estável que a mensal.

## Métricas prontas

| Métrica | Cálculo | Descrição |
|---|---|---|
| Taxa de ocupação dos leitos SUS de internação (%) | Pacientes-dia em leitos de internação ÷ Leitos-dia SUS de internação × 100 | Pacientes-dia ÷ leitos-dia SUS × 100 (soma ÷ soma no recorte). Sem o hospital-dia, que tem taxa própria (Portaria SAS/MS 312/2002: leito de observação). Acima de 100% indica leitos extras ou cadastro do CNES desatualizado. O SIH registra a AIH no mês de processamento: a taxa anual é mais estável. |
| Taxa de ocupação dos leitos existentes de internação por pacientes SUS (%) | Pacientes-dia em leitos de internação ÷ Leitos-dia existentes de internação × 100 | Pacientes-dia SUS ÷ leitos-dia existentes (SUS e não SUS) × 100. Sem o hospital-dia, que tem taxa própria (Portaria SAS/MS 312/2002: leito de observação). |
| Taxa de ocupação dos leitos SUS de hospital-dia (%) | Pacientes-dia em hospital-dia ÷ Leitos-dia SUS de hospital-dia × 100 | Pacientes-dia ÷ leitos-dia SUS × 100, só nos leitos de hospital-dia. |
| Pacientes-dia em leitos de internação | soma de Pacientes-dia: dias de internação na modalidade (sih.ocupacao.pacientes_dia), só onde Modalidade do leito (sih.ocupacao.modalidade) nao_em 13 | Pacientes-dia sem o hospital-dia. |
| Leitos-dia SUS de internação | soma de Leitos-dia SUS: leitos SUS × dias do mês (sih.ocupacao.leitos_dia_sus), só onde Modalidade do leito (sih.ocupacao.modalidade) nao_em 13 | Leitos-dia SUS sem o hospital-dia. |
| Leitos-dia existentes de internação | soma de Leitos-dia existentes: leitos existentes × dias do mês (sih.ocupacao.leitos_dia_existentes), só onde Modalidade do leito (sih.ocupacao.modalidade) nao_em 13 | Leitos-dia existentes sem o hospital-dia. |
| Pacientes-dia em hospital-dia | soma de Pacientes-dia: dias de internação na modalidade (sih.ocupacao.pacientes_dia), só onde Modalidade do leito (sih.ocupacao.modalidade) em 13 | Pacientes-dia nos leitos de hospital-dia. |
| Leitos-dia SUS de hospital-dia | soma de Leitos-dia SUS: leitos SUS × dias do mês (sih.ocupacao.leitos_dia_sus), só onde Modalidade do leito (sih.ocupacao.modalidade) em 13 | Leitos-dia SUS de hospital-dia. |
| Pacientes-dia | soma de Pacientes-dia: dias de internação na modalidade (sih.ocupacao.pacientes_dia) | Pacientes-dia: dias de internação na modalidade (diárias do SP nas unidades intensivas e intermediárias; nos demais leitos, dias de permanência da AIH menos esses dias). |
| Internações (AIH) com dias na modalidade | soma de Internações (AIH) com dias na modalidade; AIH de longa permanência não contam nos leitos comuns (sih.ocupacao.internacoes) | Internações (AIH) com dias na modalidade; AIH de longa permanência não contam nos leitos comuns. |
| Média de permanência (dias) | Pacientes-dia ÷ Internações (AIH) com dias na modalidade | Pacientes-dia ÷ internações na modalidade. |
| Leitos-dia SUS | soma de Leitos-dia SUS: leitos SUS × dias do mês (sih.ocupacao.leitos_dia_sus) | Leitos-dia SUS: leitos SUS × dias do mês. |
| Leitos-dia existentes | soma de Leitos-dia existentes: leitos existentes × dias do mês (sih.ocupacao.leitos_dia_existentes) | Leitos-dia existentes: leitos existentes × dias do mês. |
| Leitos SUS no CNES | Leitos SUS somados mês a mês ÷ Meses no recorte | Leitos SUS cadastrados no CNES na modalidade. Num mês, é a quantidade do mês; em vários meses, a média mensal (soma dos meses ÷ meses do recorte). |
| Leitos existentes no CNES | Leitos existentes somados mês a mês ÷ Meses no recorte | Leitos existentes (SUS e não SUS) cadastrados no CNES na modalidade. Num mês, é a quantidade do mês; em vários meses, a média mensal. |
| Leitos SUS somados mês a mês | soma de Leitos SUS da modalidade no CNES no mês (sih.ocupacao.leitos_sus) | Leitos SUS do CNES somados mês a mês (base da média mensal). |
| Leitos existentes somados mês a mês | soma de Leitos existentes (SUS e não SUS) da modalidade no CNES no mês (sih.ocupacao.leitos_existentes) | Leitos existentes do CNES somados mês a mês (base da média mensal). |
| Meses no recorte | contagem de combinações distintas de competencia | Número de meses de competência distintos. |

## Variáveis

### Período

| Variável | Origem | Descrição | Subitens |
|---|---|---|---|
| Ano da competência/processamento | `sih.ocupacao.ano_arquivo` | Ano da competência (mês de processamento da AIH e do cadastro do CNES). |  |
| Mês/Ano da competência/processamento | `sih.ocupacao.competencia` | Mês de processamento da AIH e do cadastro dos leitos. |  |

### Local

| Variável | Origem | Descrição | Subitens |
|---|---|---|---|
| Município do estabelecimento | `sih.ocupacao.munic_mov` | Município do estabelecimento (IBGE 6 dígitos). | UF; Região; Capital; Região de saúde; Macrorregião de saúde; Macrorregião interestadual de saúde; Região metropolitana (IBGE); Mesorregião (PNDR); Amazônia Legal (IBGE); Semiárido (IBGE); Pantanal (IBGE); Quilombos (Fundação Palmares e Censo 2022); População indígena (Censo 2022); Favelas e comunidades urbanas (Censo 2022); Fronteira internacional (IBGE); População (Censo 2022); Faixa de vulnerabilidade social (IVS); Faixa do IDHM |

### Estabelecimento

| Variável | Origem | Descrição | Subitens |
|---|---|---|---|
| Estabelecimento de saúde (CNES) | `sih.ocupacao.cnes` | Estabelecimento de saúde. |  |
| Pessoa física ou jurídica | `sih_aux.cnes_estabelecimentos.tp_pfpj` | Pessoa física (1) ou jurídica (3). |  |
| Nível de dependência | `sih_aux.cnes_estabelecimentos.nivel_dep` | Nível de dependência: individual (1) ou mantida por outra entidade (3). |  |
| Mantenedora | `sih_aux.cnes_estabelecimentos.no_mantenedora` | Razão social da mantenedora. |  |
| Tipo de unidade | `sih_aux.cnes_estabelecimentos.tp_unidade` | Tipo de unidade (classificação usada até 2023 e no TabWin). |  |
| Subtipo de unidade | `sih_aux.cnes_estabelecimentos.co_sub_tipo` | Subtipo da unidade. |  |
| Tipo de estabelecimento | `sih_aux.cnes_estabelecimentos.co_tipo_estabelecimento` | Tipo de estabelecimento (classificação de 2023). |  |
| Atividade principal | `sih_aux.cnes_estabelecimentos.co_atividade_principal` | Atividade principal (classificação de 2023). |  |
| Atividade de ensino | `sih_aux.cnes_estabelecimentos.co_atividade_ensino` | Atividade de ensino e pesquisa. |  |
| Tipo de gestão (cadastro do CNES) | `sih_aux.cnes_estabelecimentos.tp_gestao` | Tipo de gestão: municipal, estadual, dupla ou sem gestão. |  |
| Ativo | `sih_aux.cnes_estabelecimentos.ativo` | Estabelecimento ativo na competência da base usada. |  |
| Responsável pelo estabelecimento | `sih_aux.cnes_estabelecimentos.responsavel` | Responsável pelo estabelecimento: CNPJ ou CPF e razão social, pela regra do documento do proprietário (CNPJ do estabelecimento; sem ele, CPF; sem os dois, CNPJ e razão social da mantenedora). |  |
| Hospital universitário ou federal | `sih_aux.cnes_estabelecimentos.tipo_hospital_codigo` | 1 = Hospital Universitário do MEC gerido pela EBSERH; 2 = Hospital Universitário do MEC sem gestão da EBSERH; 3 = Hospital Federal do Ministério da Saúde no Rio de Janeiro; 0 = demais. Fonte: HUF_MEC, HUF_FILIAL e HOSFEDRJ do pacote TAB_SIH. |  |
| Natureza jurídica | `sih.ocupacao.nat_jur` | Natureza jurídica do estabelecimento (cadastro do CNES). | Grupo da natureza jurídica; Esfera administrativa |
| Tipo de gestão do hospital | `sih.ocupacao.gestao` | Tipo de gestão do estabelecimento (cadastro do CNES: municipal ou estadual; a gestão dupla fica sem informação). |  |

### Leito

| Variável | Origem | Descrição | Subitens |
|---|---|---|---|
| Modalidade do leito | `sih.ocupacao.modalidade` | Modalidade do leito (grupos de tipos de leito do CNES). |  |

## Cruzamentos

- Junções com tabelas auxiliares (código do registro = chave da auxiliar): cnes → sih_aux.cnes_estabelecimentos; munic_mov → sih_aux.munic_mov_municipios; nat_jur → sih_aux.nat_jur_naturezas; uf_arquivo → sih_aux.uf_arquivo_unidades_federacao.

## Tabelas auxiliares

### `sih_aux.cnes_estabelecimentos`

Estabelecimentos de saúde da base completa do CNES (estabelecimentos.saude.gov.br, competência mais recente), inclusive desativados; os que aparecem nos dados e não estão na base mais recente vêm da base da competência do último registro deles nos dados e, se não estiverem lá, do cadastro do TabWin. (643.785 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código CNES (rd.cnes, pa.pa_coduni). |
| `nome` | Nome fantasia. |
| `co_municipio` | Município do estabelecimento (IBGE, 6 dígitos). |
| `uf_codigo` | UF do estabelecimento (IBGE). |
| `uf_sigla` | Sigla da UF do estabelecimento. |
| `tp_pfpj` | Pessoa física (1) ou jurídica (3). |
| `ds_pfpj` |  |
| `nivel_dep` | Nível de dependência: individual (1) ou mantida por outra entidade (3). |
| `ds_nivel_dep` |  |
| `no_mantenedora` | Razão social da mantenedora. |
| `co_natureza_jur` | Natureza jurídica (CONCLA). |
| `ds_natureza_jur` |  |
| `tp_unidade` | Tipo de unidade (classificação usada até 2023 e no TabWin). |
| `ds_tipo_unidade` |  |
| `co_sub_tipo` | Subtipo da unidade. |
| `ds_sub_tipo` |  |
| `co_tipo_estabelecimento` | Tipo de estabelecimento (classificação de 2023). |
| `ds_tipo_estabelecimento` |  |
| `co_atividade_principal` | Atividade principal (classificação de 2023). |
| `ds_atividade_principal` |  |
| `co_atividade_ensino` | Atividade de ensino e pesquisa. |
| `ds_atividade_ensino` |  |
| `tp_gestao` | Tipo de gestão: municipal, estadual, dupla ou sem gestão. |
| `ds_gestao` |  |
| `ativo` | Estabelecimento ativo na competência da base usada. |
| `responsavel` | Responsável pelo estabelecimento: CNPJ ou CPF e razão social, pela regra do documento do proprietário (CNPJ do estabelecimento; sem ele, CPF; sem os dois, CNPJ e razão social da mantenedora). |
| `tipo_hospital_codigo` | 1 = Hospital Universitário do MEC gerido pela EBSERH; 2 = Hospital Universitário do MEC sem gestão da EBSERH; 3 = Hospital Federal do Ministério da Saúde no Rio de Janeiro; 0 = demais. Fonte: HUF_MEC, HUF_FILIAL e HOSFEDRJ do pacote TAB_SIH. |
| `tipo_hospital_nome` |  |
| `fonte_nome` | Origem dos dados: base completa do CNES (e competência), TabWin ou API pública. |

### `sih_aux.gestao_tipos`

Tipo de gestão do hospital: municipal ou estadual. Fonte: GESTAO.CNV (1 = municipal plena da assistência; 2 = estadual plena). (2 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código (mesmo tipo de rd.gestao). |
| `descricao` |  |

### `sih_aux.munic_mov_municipios`

Domínio da coluna rd.munic_mov (mesmo conteúdo de munic_res_municipios). (5.708 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` |  |
| `nome` |  |
| `uf_codigo` |  |
| `uf_sigla` |  |
| `uf_nome` |  |
| `regiao_codigo` |  |
| `regiao_nome` |  |
| `capital` |  |
| `regiao_saude_codigo` |  |
| `regiao_saude_nome` |  |
| `macrorregiao_saude_codigo` |  |
| `macrorregiao_saude_nome` |  |
| `macrorregiao_interestadual_codigo` |  |
| `macrorregiao_interestadual_nome` |  |
| `regiao_metropolitana_codigo` |  |
| `regiao_metropolitana_nome` |  |
| `mesorregiao_pndr_codigo` |  |
| `mesorregiao_pndr_nome` |  |
| `amazonia_legal` |  |
| `semiarido` |  |
| `pantanal` |  |
| `quilombo_situacao_codigo` |  |
| `quilombo_situacao_nome` |  |
| `indigena_situacao_codigo` |  |
| `indigena_situacao_nome` |  |
| `favela` |  |
| `fronteira_situacao_codigo` |  |
| `fronteira_situacao_nome` |  |
| `populacao_2022` |  |
| `ignorado` |  |
| `ivs_faixa_codigo` |  |
| `ivs_faixa_nome` |  |
| `idhm_faixa_codigo` |  |
| `idhm_faixa_nome` |  |

### `sih_aux.nat_jur_naturezas`

Natureza jurídica do estabelecimento: grande grupo (Tabela de Natureza Jurídica CONCLA/IBGE) e esfera. Fontes: NATJUR.CNV, ESFERAJUR.CNV. (98 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código CONCLA sem dígito (rd.nat_jur). |
| `descricao` |  |
| `grupo_codigo` | Grande grupo da natureza jurídica (CONCLA/IBGE, 1º dígito). |
| `grupo_nome` |  |
| `esfera` | Esfera administrativa (Federal, Estadual ou Distrito Federal, Municipal) para a administração pública e empresas públicas (ESFERAJUR.CNV). |

### `sih_aux.ocupacao_modalidades`

Modalidades do leito na taxa de ocupação: grupos de tipos de leito do CNES definidos pelo usuário em 2026-11-27 (de-para em ocupacao_tipos_leito). Fonte: CNES (tipos de leito). (14 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código (mesmo tipo de ocupacao.modalidade). |
| `descricao` | Modalidade do leito. |
