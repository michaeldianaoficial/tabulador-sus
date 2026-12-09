# Ficha técnica — Internações (AIH e itens da AIH)

**Conjunto:** RD — AIH reduzida (internações hospitalares)  
**Fonte:** DATASUS — SIH/SUS  
**Origem dos arquivos:** FTP do DATASUS, ftp://ftp.datasus.gov.br/dissemin/publicos/SIHSUS/200801_/Dados, arquivos RDUFAAMM.dbc (um por UF e mês de processamento; layout RD2008.DEF).  
**Unidade de registro:** Número de AIHs processadas (registros do RD). Cada AIH de continuidade conta separadamente; não é número de pessoas.  
**Cobertura:** anos 2016 a 2026, 27 UFs  

## Observações

- Cada arquivo do FTP traz as AIHs processadas num mês por uma UF: o ano e o mês do arquivo são os da competência de processamento, não os da internação (para estes, use Ano do atendimento e Mês/Ano do atendimento).
- Uma internação longa pode gerar mais de uma AIH (AIH de continuidade, tipo 5): a quantidade de AIHs não é número de pessoas nem de internações distintas.
- Valores em reais, como pagos no processamento (incluem os complementos federal e local quando houver).
- As variáveis do cadastro do estabelecimento vêm da base completa do CNES da competência mais recente, e não do mês da AIH; estabelecimentos que já não estão na base são buscados na competência do último registro.
- Layout de 2008 em diante (RD2008.DEF).

## Métricas prontas

| Métrica | Cálculo | Descrição |
|---|---|---|
| Quantidade de AIHs | contagem de registros | Número de AIHs processadas (registros do RD). Cada AIH de continuidade conta separadamente; não é número de pessoas. |
| Valor total (R$) | soma de Valor total da AIH (R$) (sih.rd.val_tot) | Soma do valor total das AIHs (val_tot), incluindo complementos federal e local. |
| Valor médio por AIH (R$) | média de Valor total da AIH (R$) (sih.rd.val_tot) | Valor total dividido pela quantidade de AIHs. |
| Valor do serviço hospitalar (R$) | soma de Valor de serviços hospitalares (R$) (sih.rd.val_sh) | Valor dos serviços hospitalares (val_sh). |
| Complemento federal do serviço hospitalar (R$) | soma de Complemento federal de serviços hospitalares (sih.rd.val_sh_fed) | Complemento federal dos serviços hospitalares (val_sh_fed). |
| Complemento local do serviço hospitalar (R$) | soma de Complemento do gestor de serviços hospitalares (sih.rd.val_sh_ges) | Complemento do gestor local dos serviços hospitalares (val_sh_ges). |
| Valor do serviço profissional (R$) | soma de Valor de serviços profissionais (R$) (sih.rd.val_sp) | Valor dos serviços profissionais (val_sp). |
| Complemento federal do serviço profissional (R$) | soma de Complemento federal de serviços profissionais (sih.rd.val_sp_fed) | Complemento federal dos serviços profissionais (val_sp_fed). |
| Complemento local do serviço profissional (R$) | soma de Complemento do gestor de serviços profissionais (sih.rd.val_sp_ges) | Complemento do gestor local dos serviços profissionais (val_sp_ges). |
| Valor da UTI (R$) | soma de Valor de UTI (R$) (sih.rd.val_uti) | Valor de UTI (val_uti). |
| Valor da UCI (R$) | soma de Valor de UCI (R$) (sih.rd.val_uci) | Valor de unidade de cuidados intermediários (val_uci). |
| Dias de permanência | soma de Dias de permanência (sih.rd.dias_perm) | Soma dos dias de permanência (dias_perm). |
| Média de permanência (dias) | média de Dias de permanência (sih.rd.dias_perm) | Dias de permanência divididos pela quantidade de AIHs. |
| Diárias | soma de Quantidade de diárias (sih.rd.qt_diarias) | Quantidade de diárias (qt_diarias). |
| Diárias de UTI | soma de Diárias de UTI no mês (sih.rd.uti_mes_to) | Diárias de UTI no mês (uti_mes_to). |
| Diárias de UCI | soma de Diárias em unidade intermediária (sih.rd.uti_int_to) | Diárias em unidade de cuidados intermediários (uti_int_to). |
| Diárias de acompanhantes | soma de Diárias de acompanhante (sih.rd.diar_acom) | Diárias de acompanhante (diar_acom). |
| Óbitos | contagem, só onde Óbito na internação (sih.rd.morte) igual True | AIHs com óbito na internação (morte = sim). |
| Taxa de mortalidade (%) | Óbitos ÷ Quantidade de AIHs × 100 | Óbitos divididos pela quantidade de AIHs, vezes 100. |
| Quantidade de itens | contagem de registros | Número de registros (itens). |
| Quantidade de procedimentos | soma de Quantidade de procedimentos (sih.sp.sp_qt_proc) — calculada nos itens da AIH (SP) | Soma da quantidade de procedimentos realizados nos itens (SP_QT_PROC). |
| Quantidade de atos | soma de Quantidade de atos (sih.sp.sp_qtd_ato) — calculada nos itens da AIH (SP) | Soma da quantidade de atos profissionais dos itens (SP_QTD_ATO). |
| Valor dos itens (R$) | soma de Valor do item (R$) (sih.sp.sp_valato_cent) — calculada nos itens da AIH (SP) | Soma do valor dos itens da AIH (SP_VALATO), serviços hospitalares e profissionais, com complementos. |
| Valor médio por procedimento (R$) | valor_itens ÷ quantidade_procedimentos — calculada nos itens da AIH (SP) | Valor dos itens dividido pela quantidade de procedimentos. |

## Variáveis

### Período

| Variável | Origem | Descrição | Subitens |
|---|---|---|---|
| Ano da competência/processamento | `sih.rd.ano_arquivo` | Ano da competência do arquivo (partição nível 1). |  |
| Mês/Ano da competência/processamento | `sih.rd.competencia` | Mês e ano de processamento (competência) da AIH. |  |
| Ano do atendimento | `sih.rd.dt_inter` | Ano da data de internação do paciente (pode diferir da competência de processamento). |  |
| Mês/Ano do atendimento | `sih.rd.dt_inter` | Mês e ano da data de internação do paciente. |  |

### Local

| Variável | Origem | Descrição | Subitens |
|---|---|---|---|
| Município do estabelecimento | `sih.rd.munic_mov` | Município do estabelecimento (IBGE 6 dígitos). | UF; Região; Capital; Região de saúde; Macrorregião de saúde; Macrorregião interestadual de saúde; Região metropolitana (IBGE); Mesorregião (PNDR); Amazônia Legal (IBGE); Semiárido (IBGE); Pantanal (IBGE); Quilombos (Fundação Palmares e Censo 2022); População indígena (Censo 2022); Favelas e comunidades urbanas (Censo 2022); Fronteira internacional (IBGE); População (Censo 2022); Faixa de vulnerabilidade social (IVS); Faixa do IDHM |
| Município de residência | `sih.rd.munic_res` | Município de residência do paciente (IBGE 6 dígitos). | UF; Região; Capital; Região de saúde; Macrorregião de saúde; Macrorregião interestadual de saúde; Região metropolitana (IBGE); Mesorregião (PNDR); Amazônia Legal (IBGE); Semiárido (IBGE); Pantanal (IBGE); Quilombos (Fundação Palmares e Censo 2022); População indígena (Censo 2022); Favelas e comunidades urbanas (Censo 2022); Fronteira internacional (IBGE); População (Censo 2022); Faixa de vulnerabilidade social (IVS); Faixa do IDHM |

### Estabelecimento

| Variável | Origem | Descrição | Subitens |
|---|---|---|---|
| Estabelecimento de saúde (CNES) | `sih.rd.cnes` | Código CNES do estabelecimento. |  |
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
| Natureza jurídica | `sih.rd.nat_jur` | Natureza jurídica (CONCLA). | Grupo da natureza jurídica; Esfera administrativa |
| Tipo de gestão do hospital | `sih.rd.gestao` | Tipo de gestão do hospital. |  |

### Paciente

| Variável | Origem | Descrição | Subitens |
|---|---|---|---|
| Sexo | `sih.rd.sexo` | Sexo do paciente. |  |
| Idade (anos) | `sih.rd.idade_anos` | Idade convertida para anos (fracionária abaixo de 1 ano; NULL se ignorada). Faixas da pirâmide etária do IBGE em sih_aux.idade_anos_faixas. | Faixa etária (IBGE) |
| Idade com unidade de medida | `sih.rd.idade` | Idade como registrada na AIH, com a unidade de medida (ex.: 3 horas, 1 dia, 2 meses, 45 anos). |  |
| Raça/cor | `sih.rd.raca_cor` | Raça/cor do paciente. |  |
| Etnia indígena | `sih.rd.etnia` | Etnia indígena (4 caracteres; desde 09/2024 há códigos "X###"). |  |
| Nacionalidade | `sih.rd.nacional` | Nacionalidade do paciente. |  |
| CEP do paciente | `sih.rd.cep` | CEP do paciente (8 dígitos). |  |

### Internação

| Variável | Origem | Descrição | Subitens |
|---|---|---|---|
| Tipo de AIH | `sih.rd.ident` | Tipo de AIH (1 normal, 5 longa permanência). |  |
| Caráter da internação | `sih.rd.car_int` | Caráter da internação. |  |
| Especialidade do leito | `sih.rd.espec` | Especialidade do leito. |  |
| Complexidade | `sih.rd.complex` | Complexidade. |  |
| Motivo de saída/permanência | `sih.rd.cobranca` | Motivo de saída/permanência. |  |
| Óbito na internação | `sih.rd.morte` | Óbito durante a internação. |  |

### Diagnósticos

| Variável | Origem | Descrição | Subitens |
|---|---|---|---|
| Diagnóstico principal (CID-10) | `sih.rd.diag_princ` | Diagnóstico principal (CID-10, sem ponto). | Capítulo; Grupo; Categoria; Agravo de notificação; Agravo de bloqueio; ICSAP — grupo; ICSAP — condição |
| Diagnóstico secundário (qualquer dos 9, CID-10) (só filtro) | `sih.rd.diagsec1` | Busca o código em todos os diagnósticos secundários (1 a 9) da AIH de uma vez. Só filtro: uma AIH pode ter vários. | Capítulo; Grupo; Categoria; Agravo de notificação; Agravo de bloqueio; ICSAP — grupo; ICSAP — condição |
| Causa associada (CID-10) | `sih.rd.cid_asso` | CID causa associada. | Capítulo; Grupo; Categoria; Agravo de notificação; Agravo de bloqueio; ICSAP — grupo; ICSAP — condição |
| Causa da morte (CID-10) | `sih.rd.cid_morte` | CID da morte. | Capítulo; Grupo; Categoria; Agravo de notificação; Agravo de bloqueio; ICSAP — grupo; ICSAP — condição |
| CID de notificação | `sih.rd.cid_notif` | CID de notificação (laqueadura/vasectomia). | Capítulo; Grupo; Categoria; Agravo de notificação; Agravo de bloqueio; ICSAP — grupo; ICSAP — condição |

### Procedimentos

| Variável | Origem | Descrição | Subitens |
|---|---|---|---|
| Procedimento realizado | `sih.rd.proc_rea` | Procedimento realizado (SIGTAP, 10 dígitos). | Grupo de procedimento; Subgrupo; Forma de organização; Complexidade na Tabela SUS; Financiamento na Tabela SUS; Situação na Tabela SUS |
| Procedimento solicitado | `sih.rd.proc_solic` | Procedimento solicitado (SIGTAP, 10 dígitos). | Grupo de procedimento; Subgrupo; Forma de organização; Complexidade na Tabela SUS; Financiamento na Tabela SUS; Situação na Tabela SUS |

### Financiamento

| Variável | Origem | Descrição | Subitens |
|---|---|---|---|
| Tipo de financiamento | `sih.rd.financ` | Tipo de financiamento. | Subtipo de financiamento FAEC |
| Fonte orçamentária | `sih.rd.fonte_orc` | Fonte orçamentária (a partir de 2025). |  |

### Item da AIH

| Variável | Origem | Descrição | Subitens |
|---|---|---|---|
| Procedimento do item (só filtro) | `sih.sp.sp_atoprof` | Procedimento SIGTAP do item (exame, consulta, diária, ato profissional...). | Grupo de procedimento; Subgrupo; Forma de organização; Complexidade na Tabela SUS; Financiamento na Tabela SUS; Situação na Tabela SUS |
| Ocupação do profissional (CBO) (só filtro) | `sih.sp.sp_pf_cbo` | Ocupação (CBO) do profissional que realizou o ato; 000000 = item sem profissional (SH). | Grande grupo; Subgrupo principal; Subgrupo; Família; Profissional de saúde (CNES) |

## Cruzamentos

- SP — Itens da AIH (procedimentos e atos): com métricas deste conjunto, as variáveis dos itens são só filtros (registros com algum item que atenda, sem multiplicar a contagem; chave: ano_arquivo, uf_arquivo, n_aih, dt_saida). As métricas dos itens também aparecem aqui; com elas, a consulta é feita item a item e as variáveis dos itens podem ser linhas ou colunas. Métricas dos dois grupos não se combinam na mesma tabela.
- Junções com tabelas auxiliares (código do registro = chave da auxiliar): cid_asso → sih_aux.cid_asso_cid10; cid_morte → sih_aux.cid_morte_cid10; cid_notif → sih_aux.cid_notif_cid10; cnes → sih_aux.cnes_estabelecimentos; diag_princ → sih_aux.diag_princ_cid10; diagsec1 → sih_aux.diagsec1_cid10; diagsec2 → sih_aux.diagsec2_cid10; diagsec3 → sih_aux.diagsec3_cid10; diagsec4 → sih_aux.diagsec4_cid10; diagsec5 → sih_aux.diagsec5_cid10; diagsec6 → sih_aux.diagsec6_cid10; diagsec7 → sih_aux.diagsec7_cid10; diagsec8 → sih_aux.diagsec8_cid10; diagsec9 → sih_aux.diagsec9_cid10; munic_mov → sih_aux.munic_mov_municipios; munic_res → sih_aux.munic_res_municipios; nat_jur → sih_aux.nat_jur_naturezas; proc_rea → sih_aux.proc_rea_procedimentos; proc_solic → sih_aux.proc_solic_procedimentos; uf_arquivo → sih_aux.uf_arquivo_unidades_federacao.

## Tabelas auxiliares

### `sih_aux.car_int_carater`

Caráter do atendimento/internação. Fonte: CARATEND.CNV. (6 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código (mesmo tipo de rd.car_int). |
| `descricao` | Descrição (NULL = código não documentado pelo DATASUS). |

### `sih_aux.cid_asso_cid10`

Domínio da coluna rd.cid_asso (mesmo conteúdo de diag_princ_cid10). (14.332 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` |  |
| `codigo_formatado` |  |
| `descricao` |  |
| `categoria_codigo` |  |
| `categoria_descricao` |  |
| `grupo_codigo` |  |
| `grupo_nome` |  |
| `capitulo_numero` |  |
| `capitulo` |  |
| `agravo_notificacao` |  |
| `agravo_bloqueio` |  |
| `icsap_grupo_numero` |  |
| `icsap_grupo` |  |
| `icsap_condicao` |  |
| `fonte_descricao` |  |

### `sih_aux.cid_morte_cid10`

Domínio da coluna rd.cid_morte (mesmo conteúdo de diag_princ_cid10). (14.332 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` |  |
| `codigo_formatado` |  |
| `descricao` |  |
| `categoria_codigo` |  |
| `categoria_descricao` |  |
| `grupo_codigo` |  |
| `grupo_nome` |  |
| `capitulo_numero` |  |
| `capitulo` |  |
| `agravo_notificacao` |  |
| `agravo_bloqueio` |  |
| `icsap_grupo_numero` |  |
| `icsap_grupo` |  |
| `icsap_condicao` |  |
| `fonte_descricao` |  |

### `sih_aux.cid_notif_cid10`

Domínio da coluna rd.cid_notif (mesmo conteúdo de diag_princ_cid10). (14.332 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` |  |
| `codigo_formatado` |  |
| `descricao` |  |
| `categoria_codigo` |  |
| `categoria_descricao` |  |
| `grupo_codigo` |  |
| `grupo_nome` |  |
| `capitulo_numero` |  |
| `capitulo` |  |
| `agravo_notificacao` |  |
| `agravo_bloqueio` |  |
| `icsap_grupo_numero` |  |
| `icsap_grupo` |  |
| `icsap_condicao` |  |
| `fonte_descricao` |  |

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

### `sih_aux.cobranca_motivos`

Motivo de saída/permanência. Fonte: SAIDAPERM.CNV. (31 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código (mesmo tipo de rd.cobranca). |
| `descricao` | Descrição (NULL = código não documentado pelo DATASUS). |

### `sih_aux.complex_complexidades`

Complexidade. Fonte: COMPLEX2.CNV. (3 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código (mesmo tipo de rd.complex). |
| `descricao` | Descrição (NULL = código não documentado pelo DATASUS). |

### `sih_aux.diag_princ_cid10`

CID-10 com categoria, grupo, capítulo, agravos de notificação e ICSAP como colunas, com os nomes oficiais completos. Use para diag_princ; as views diagsec1..9_cid10, cid_asso_cid10, cid_morte_cid10 e cid_notif_cid10 apontam para esta tabela. Fontes: tabelas CSV da CID-10 (DATASUS), CID10.DBF, S_CID.DBF, CNVs. (14.332 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | CID-10 sem ponto, 3 ou 4 caracteres (rd.diag_princ e demais colunas de CID). |
| `codigo_formatado` | Com ponto (ex.: A00.0). |
| `descricao` | Descrição oficial completa (tabela CID-10 do DATASUS). |
| `categoria_codigo` | 3 caracteres. |
| `categoria_descricao` |  |
| `grupo_codigo` | Agrupamento da CID-10 como faixa de categorias (ex.: A00-A09). |
| `grupo_nome` |  |
| `capitulo_numero` | 1 a 22. |
| `capitulo` |  |
| `agravo_notificacao` | Doença/agravo de notificação compulsória (AgravoNot.CNV). |
| `agravo_bloqueio` | Agravo com bloqueio automático de pagamento (AgravoBloq.CNV). |
| `icsap_grupo_numero` | Número do grupo de Condições Sensíveis à Atenção Primária (1 a 19). |
| `icsap_grupo` | Grupo de Condições Sensíveis à Atenção Primária - Portaria SAS/MS 221/2008 (SENSIVEISATB03.CNV). NULL = não sensível. |
| `icsap_condicao` | Condição ICSAP detalhada (SENSIVEISATB01.CNV). |
| `fonte_descricao` | Origem da descrição: tabela oficial do DATASUS ou complemento (atualização da CID-10 pela OMS). |

### `sih_aux.espec_especialidades`

Especialidade do leito da AIH. Fonte: LEITOS.CNV. (42 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código (mesmo tipo de rd.espec). |
| `descricao` | Descrição (NULL = código não documentado pelo DATASUS). |

### `sih_aux.etnia_etnias`

Etnia indígena. Fonte: etnia.cnv. (549 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código (mesmo tipo de rd.etnia). |
| `descricao` | Descrição (NULL = código não documentado pelo DATASUS). |

### `sih_aux.faec_tp_subtipos`

Subtipo de financiamento FAEC. Fonte: TP_FINAN.CNV. (102 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código (mesmo tipo de rd.faec_tp). |
| `descricao` | Descrição (NULL = código não documentado pelo DATASUS). |

### `sih_aux.financ_financiamentos`

Tipo de financiamento. Fonte: FINANC.CNV. (7 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código (mesmo tipo de rd.financ). |
| `descricao` | Descrição (NULL = código não documentado pelo DATASUS). |

### `sih_aux.fonte_orc_fontes`

Fonte orçamentária. Fonte: fonterem.CNV. (18 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código (mesmo tipo de rd.fonte_orc). |
| `descricao` | Descrição (NULL = código não documentado pelo DATASUS). |

### `sih_aux.gestao_tipos`

Tipo de gestão do hospital: municipal ou estadual. Fonte: GESTAO.CNV (1 = municipal plena da assistência; 2 = estadual plena). (2 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código (mesmo tipo de rd.gestao). |
| `descricao` |  |

### `sih_aux.ident_tipos_aih`

Tipo de AIH. Fonte: IDENT.CNV. (2 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código (mesmo tipo de rd.ident). |
| `descricao` | Descrição (NULL = código não documentado pelo DATASUS). |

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

### `sih_aux.munic_res_municipios`

Municípios com regionalização e atributos de fontes oficiais: Ministério da Saúde (regiões e macrorregiões de saúde), IBGE (regiões metropolitanas, Amazônia Legal, Semiárido, Pantanal, fronteira, quilombos, favelas, indígenas, população 2022), Fundação Palmares e IPEA (IVS, IDHM). Use para rd.munic_res (e, pela view munic_mov_municipios, para rd.munic_mov). Ver referencias/fontes.json. (5.708 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código IBGE de 6 dígitos (rd.munic_res / rd.munic_mov). |
| `nome` |  |
| `uf_codigo` |  |
| `uf_sigla` | Sigla da Unidade da Federação. |
| `uf_nome` |  |
| `regiao_codigo` |  |
| `regiao_nome` | Grande região (IBGE). |
| `capital` | Capital da UF. |
| `regiao_saude_codigo` | Região de saúde - Ministério da Saúde, painel Regionalização no SUS. |
| `regiao_saude_nome` |  |
| `macrorregiao_saude_codigo` | Macrorregião de saúde - Ministério da Saúde, painel Regionalização no SUS. |
| `macrorregiao_saude_nome` |  |
| `macrorregiao_interestadual_codigo` | Macrorregião interestadual de saúde - Ministério da Saúde. |
| `macrorregiao_interestadual_nome` |  |
| `regiao_metropolitana_codigo` | Recorte metropolitano (RM, RIDE e afins) - IBGE, composição mais recente. |
| `regiao_metropolitana_nome` |  |
| `mesorregiao_pndr_codigo` | Mesorregião da Política Nacional de Desenvolvimento Regional (BR_PNDR.CNV). |
| `mesorregiao_pndr_nome` |  |
| `amazonia_legal` | Município da Amazônia Legal - IBGE, edição mais recente. |
| `semiarido` | Município do Semiárido - delimitação SUDENE publicada pelo IBGE, edição mais recente. |
| `pantanal` | Município com área no bioma Pantanal - IBGE, biomas na escala 1:250.000. |
| `quilombo_situacao_codigo` | 1 = possui quilombo certificado pela Fundação Palmares; 2 = possui apenas população quilombola no Censo 2022 (IBGE); 0 = não possui população quilombola. |
| `quilombo_situacao_nome` |  |
| `indigena_situacao_codigo` | População indígena no Censo 2022 (IBGE, SIDRA 9971): 1 = aldeada (em terras indígenas); 2 = em contexto urbano (fora de terras indígenas, situação urbana); 3 = aldeada e em contexto urbano; 4 = apenas em área rural fora de terras indígenas; 0 = não possui. |
| `indigena_situacao_nome` |  |
| `favela` | Possui favelas e comunidades urbanas - IBGE, Censo 2022 (SIDRA 9883). |
| `fronteira_situacao_codigo` | IBGE, faixa de fronteira: 1 = cidade gêmea; 2 = faz fronteira internacional; 3 = faixa de fronteira sem fronteira internacional; 0 = fora da faixa. |
| `fronteira_situacao_nome` |  |
| `populacao_2022` | População residente - IBGE, Censo 2022 (painel Regionalização no SUS). |
| `ignorado` | Código genérico de município ignorado ou exterior (uso interno). |
| `ivs_faixa_codigo` | Faixa do Índice de Vulnerabilidade Social (IPEA, edição municipal mais recente): 1 = muito baixa (até 0,200) ... 5 = muito alta (acima de 0,500); sem valor próprio: média da região de saúde. |
| `ivs_faixa_nome` |  |
| `idhm_faixa_codigo` | Faixa do Índice de Desenvolvimento Humano Municipal (IPEA/PNUD, edição mais recente): 1 = muito baixo (até 0,499) ... 5 = muito alto (0,800 ou mais); sem valor próprio: média da região de saúde. |
| `idhm_faixa_nome` |  |

### `sih_aux.nacional_nacionalidades`

Nacionalidade (país). Fonte: NACION3D.CNV. (333 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código (mesmo tipo de rd.nacional). |
| `descricao` | Descrição (NULL = código não documentado pelo DATASUS). |

### `sih_aux.nat_jur_naturezas`

Natureza jurídica do estabelecimento: grande grupo (Tabela de Natureza Jurídica CONCLA/IBGE) e esfera. Fontes: NATJUR.CNV, ESFERAJUR.CNV. (98 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código CONCLA sem dígito (rd.nat_jur). |
| `descricao` |  |
| `grupo_codigo` | Grande grupo da natureza jurídica (CONCLA/IBGE, 1º dígito). |
| `grupo_nome` |  |
| `esfera` | Esfera administrativa (Federal, Estadual ou Distrito Federal, Municipal) para a administração pública e empresas públicas (ESFERAJUR.CNV). |

### `sih_aux.proc_rea_procedimentos`

Procedimentos SIGTAP com grupo, subgrupo, forma de organização, complexidade, financiamento e valores. Fonte: Tabela Unificada do SUS (FTP do DATASUS), todas as competências desde 01/2008, com os atributos da competência mais recente em que o procedimento aparece e a competência de exclusão (se voltou à tabela, a marcação sai). Sem SIGTAP: TB_SIGTAW/TB_SIGTAP.DBF. (5.785 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código SIGTAP (rd.proc_rea / rd.proc_solic); exibido com 10 dígitos. |
| `nome` |  |
| `grupo_codigo` | 2 primeiros dígitos. |
| `grupo_nome` |  |
| `subgrupo_codigo` | 4 primeiros dígitos. |
| `subgrupo_nome` |  |
| `forma_codigo` | 6 primeiros dígitos (forma de organização). |
| `forma_nome` |  |
| `complexidade_codigo` | Complexidade no SIGTAP (0 a 3). |
| `complexidade_nome` |  |
| `financiamento_codigo` | Tipo de financiamento no SIGTAP. |
| `financiamento_nome` |  |
| `valor_sh` | Valor do serviço hospitalar na Tabela SUS (R$), na competência mais recente. |
| `valor_sa` | Valor do serviço ambulatorial na Tabela SUS (R$), na competência mais recente. |
| `valor_sp` | Valor do serviço profissional na Tabela SUS (R$), na competência mais recente. |
| `situacao` | Ativo ou excluído da Tabela SUS na competência mais recente. |
| `competencia_inicial` | Primeira competência (MM/AAAA) em que aparece na Tabela Unificada. |
| `excluido_em` | Competência (MM/AAAA) em que deixou de aparecer na Tabela Unificada; vazio se ativo. |

### `sih_aux.proc_solic_procedimentos`

Domínio da coluna rd.proc_solic (mesmo conteúdo de proc_rea_procedimentos). (5.785 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` |  |
| `nome` |  |
| `grupo_codigo` |  |
| `grupo_nome` |  |
| `subgrupo_codigo` |  |
| `subgrupo_nome` |  |
| `forma_codigo` |  |
| `forma_nome` |  |
| `complexidade_codigo` |  |
| `complexidade_nome` |  |
| `financiamento_codigo` |  |
| `financiamento_nome` |  |
| `valor_sh` |  |
| `valor_sa` |  |
| `valor_sp` |  |
| `situacao` |  |
| `competencia_inicial` |  |
| `excluido_em` |  |

### `sih_aux.raca_cor_racas`

Raça/cor. Fonte: RACACOR.CNV. (6 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código (mesmo tipo de rd.raca_cor). |
| `descricao` | Descrição (NULL = código não documentado pelo DATASUS). |

### `sih_aux.sexo_sexos`

Sexo do paciente (3 = código antigo de feminino). Fonte: SEXO.CNV. (4 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código (mesmo tipo de rd.sexo). |
| `descricao` | Descrição (NULL = código não documentado pelo DATASUS). |

### `sih_aux.sp_atoprof_procedimentos`

Domínio da coluna sp.sp_atoprof (mesmo conteúdo de proc_rea_procedimentos). (5.785 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` |  |
| `nome` |  |
| `grupo_codigo` |  |
| `grupo_nome` |  |
| `subgrupo_codigo` |  |
| `subgrupo_nome` |  |
| `forma_codigo` |  |
| `forma_nome` |  |
| `complexidade_codigo` |  |
| `complexidade_nome` |  |
| `financiamento_codigo` |  |
| `financiamento_nome` |  |
| `valor_sh` |  |
| `valor_sa` |  |
| `valor_sp` |  |
| `situacao` |  |
| `competencia_inicial` |  |
| `excluido_em` |  |

### `sih_aux.sp_pf_cbo_ocupacoes`

Ocupações (CBO 2002) dos profissionais, na estrutura da Classificação Brasileira de Ocupações (grande grupo, subgrupo principal, subgrupo, família e ocupação). Nomes: estrutura oficial do MTE (cbo.mte.gov.br); ocupações oficiais com o título do MTE (ou do SIGTAP); códigos provisórios criados no âmbito da saúde com a descrição dos arquivos do TabWin (CBO.DBF, CBO2002.CNV). Profissional de saúde: base completa do CNES. (2.862 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código CBO (mesmo tipo de sp.sp_pf_cbo); 000000 = item sem profissional. |
| `descricao` |  |
| `grande_grupo_codigo` | Grande grupo da CBO 2002 (1º dígito). |
| `grande_grupo_nome` |  |
| `subgrupo_principal_codigo` | Subgrupo principal (2 primeiros dígitos). |
| `subgrupo_principal_nome` |  |
| `subgrupo_codigo` | Subgrupo (3 primeiros dígitos). |
| `subgrupo_nome` |  |
| `familia_codigo` | Família ocupacional (4 primeiros dígitos). |
| `familia_nome` |  |
| `saude` | Profissional de saúde segundo o CNES (tbAtividadeProfissional.TP_CBO_SAUDE). |
