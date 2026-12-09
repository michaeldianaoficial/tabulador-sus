# Ficha técnica — Produção ambulatorial (PA)

**Conjunto:** PA — Produção ambulatorial (SIA)  
**Fonte:** DATASUS — SIA/SUS  
**Origem dos arquivos:** FTP do DATASUS, ftp://ftp.datasus.gov.br/dissemin/publicos/SIASUS/200801_/Dados, arquivos PAUFAAMM.dbc (um por UF e mês de processamento; layout Producao_Ambulatorial.DEF).  
**Unidade de registro:** Número de linhas do arquivo de produção ambulatorial. Uma linha agrega a produção de um procedimento (no boletim consolidado, de vários atendimentos): não é número de atendimentos nem de pessoas. Use a quantidade aprovada.  
**Cobertura:** anos 2016 a 2026, 27 UFs  

## Observações

- Produção ambulatorial processada (BPA consolidado, BPA individualizado, APAC e RAAS): o ano e o mês do arquivo são os do processamento; Ano e Mês/Ano do atendimento vêm da competência informada.
- O BPA consolidado não identifica o paciente: sexo, idade, raça/cor e residência vêm como “não exigido” nesses registros.
- Quantidade e valor aprovados são o que foi aceito no processamento; apresentados são o que o estabelecimento informou.
- Arquivos grandes vêm em partes no FTP (PASP2501a.dbc, PASP2501b.dbc...); cada parte é carregada separadamente.
- 36 dos 62 campos do layout são importados (escolha de 2026-11-27; tipo de gestão do estado ou município retirado em 2026-12-07).

## Métricas prontas

| Métrica | Cálculo | Descrição |
|---|---|---|
| Linhas de produção | contagem de registros | Número de linhas do arquivo de produção ambulatorial. Uma linha agrega a produção de um procedimento (no boletim consolidado, de vários atendimentos): não é número de atendimentos nem de pessoas. Use a quantidade aprovada. |
| Quantidade aprovada | soma de Quantidade aprovada (sia.pa.pa_qtdapr) | Soma da quantidade aprovada dos procedimentos (PA_QTDAPR), como a "Qtd.aprovada" do TabWin. |
| Quantidade apresentada | soma de Quantidade apresentada (sia.pa.pa_qtdpro) | Soma da quantidade produzida e apresentada pelos estabelecimentos (PA_QTDPRO), antes da aprovação. |
| Valor aprovado (R$) | soma de Valor aprovado (R$) (sia.pa.pa_valapr_cent) | Soma do valor aprovado (PA_VALAPR). |
| Valor apresentado (R$) | soma de Valor apresentado (R$) (sia.pa.pa_valpro_cent) | Soma do valor produzido e apresentado (PA_VALPRO), antes da aprovação. |
| Complemento federal (R$) | soma de Complemento federal (R$) (sia.pa.pa_vl_cf_cent) | Soma do valor do complemento federal (PA_VL_CF). |
| Complemento local (R$) | soma de Complemento local (R$) (sia.pa.pa_vl_cl_cent) | Soma do valor do complemento local (PA_VL_CL). |
| Valor médio por procedimento (R$) | Valor aprovado (R$) ÷ Quantidade aprovada | Valor aprovado dividido pela quantidade aprovada. |
| Quantidade aprovada sobre apresentada (%) | Quantidade aprovada ÷ Quantidade apresentada × 100 | Quantidade aprovada dividida pela apresentada, vezes 100. |

## Variáveis

### Período

| Variável | Origem | Descrição | Subitens |
|---|---|---|---|
| Ano da competência/processamento | `sia.pa.ano_arquivo` | Ano da competência do arquivo (partição nível 1). |  |
| Mês/Ano da competência/processamento | `sia.pa.processamento` | Mês e ano em que a produção foi processada (o arquivo do DATASUS). |  |
| Ano do atendimento | `sia.pa.competencia` | Ano em que o procedimento foi realizado (pode ser anterior ao do processamento). |  |
| Mês/Ano do atendimento | `sia.pa.competencia` | Mês e ano em que o procedimento foi realizado (a produção pode ser apresentada até alguns meses depois). |  |

### Local

| Variável | Origem | Descrição | Subitens |
|---|---|---|---|
| Município do estabelecimento | `sia.pa.pa_ufmun` | Município do estabelecimento (IBGE, 6 dígitos). | UF; Região; Capital; Região de saúde; Macrorregião de saúde; Macrorregião interestadual de saúde; Região metropolitana (IBGE); Mesorregião (PNDR); Amazônia Legal (IBGE); Semiárido (IBGE); Pantanal (IBGE); Quilombos (Fundação Palmares e Censo 2022); População indígena (Censo 2022); Favelas e comunidades urbanas (Censo 2022); Fronteira internacional (IBGE); População (Censo 2022); Faixa de vulnerabilidade social (IVS); Faixa do IDHM |
| Município de residência | `sia.pa.pa_munpcn` | Município de residência do paciente (IBGE, 6 dígitos); no boletim consolidado, que não identifica o paciente, vem 999999 ou o município do estabelecimento. | UF; Região; Capital; Região de saúde; Macrorregião de saúde; Macrorregião interestadual de saúde; Região metropolitana (IBGE); Mesorregião (PNDR); Amazônia Legal (IBGE); Semiárido (IBGE); Pantanal (IBGE); Quilombos (Fundação Palmares e Censo 2022); População indígena (Censo 2022); Favelas e comunidades urbanas (Censo 2022); Fronteira internacional (IBGE); População (Censo 2022); Faixa de vulnerabilidade social (IVS); Faixa do IDHM |
| Residência em outra UF | `sia.pa.pa_ufdif` | Paciente residente em outra UF: 0 mesma UF, 1 UF diferente, 9 sem informação. |  |
| Residência em outro município | `sia.pa.pa_mndif` | Paciente residente em outro município: 0 mesmo município, 1 município diferente, 9 sem informação. |  |

### Estabelecimento

| Variável | Origem | Descrição | Subitens |
|---|---|---|---|
| Estabelecimento de saúde (CNES) | `sia.pa.pa_coduni` | Código CNES do estabelecimento que realizou o atendimento. |  |
| Pessoa física ou jurídica | `sih_aux.pa_coduni_estabelecimentos.tp_pfpj` | Pessoa física ou jurídica de estabelecimento de saúde (cnes) (sih_aux.pa_coduni_estabelecimentos). |  |
| Nível de dependência | `sih_aux.pa_coduni_estabelecimentos.nivel_dep` | Nível de dependência de estabelecimento de saúde (cnes) (sih_aux.pa_coduni_estabelecimentos). |  |
| Mantenedora | `sih_aux.pa_coduni_estabelecimentos.no_mantenedora` | Mantenedora de estabelecimento de saúde (cnes) (sih_aux.pa_coduni_estabelecimentos). |  |
| Tipo de unidade | `sih_aux.pa_coduni_estabelecimentos.tp_unidade` | Tipo de unidade de estabelecimento de saúde (cnes) (sih_aux.pa_coduni_estabelecimentos). |  |
| Subtipo de unidade | `sih_aux.pa_coduni_estabelecimentos.co_sub_tipo` | Subtipo de unidade de estabelecimento de saúde (cnes) (sih_aux.pa_coduni_estabelecimentos). |  |
| Tipo de estabelecimento | `sih_aux.pa_coduni_estabelecimentos.co_tipo_estabelecimento` | Tipo de estabelecimento de estabelecimento de saúde (cnes) (sih_aux.pa_coduni_estabelecimentos). |  |
| Atividade principal | `sih_aux.pa_coduni_estabelecimentos.co_atividade_principal` | Atividade principal de estabelecimento de saúde (cnes) (sih_aux.pa_coduni_estabelecimentos). |  |
| Atividade de ensino | `sih_aux.pa_coduni_estabelecimentos.co_atividade_ensino` | Atividade de ensino de estabelecimento de saúde (cnes) (sih_aux.pa_coduni_estabelecimentos). |  |
| Tipo de gestão (cadastro do CNES) | `sih_aux.pa_coduni_estabelecimentos.tp_gestao` | Tipo de gestão (cadastro do CNES) de estabelecimento de saúde (cnes) (sih_aux.pa_coduni_estabelecimentos). |  |
| Ativo | `sih_aux.pa_coduni_estabelecimentos.ativo` | Ativo de estabelecimento de saúde (cnes) (sih_aux.pa_coduni_estabelecimentos). |  |
| Responsável pelo estabelecimento | `sih_aux.pa_coduni_estabelecimentos.responsavel` | Responsável pelo estabelecimento de estabelecimento de saúde (cnes) (sih_aux.pa_coduni_estabelecimentos). |  |
| Hospital universitário ou federal | `sih_aux.pa_coduni_estabelecimentos.tipo_hospital_codigo` | Hospital universitário ou federal de estabelecimento de saúde (cnes) (sih_aux.pa_coduni_estabelecimentos). |  |
| Natureza jurídica | `sia.pa.pa_nat_jur` | Natureza jurídica do estabelecimento (CONCLA). | Grupo da natureza jurídica; Esfera administrativa |

### Paciente

| Variável | Origem | Descrição | Subitens |
|---|---|---|---|
| Sexo | `sia.pa.pa_sexo` | Sexo do paciente (M masculino, F feminino, 0 não exigido). |  |
| Idade (anos) | `sia.pa.idade_anos` | Idade do paciente em anos (NULL se sem informação, como no boletim consolidado). Faixas da pirâmide etária do IBGE em sih_aux.idade_anos_faixas. | Faixa etária (IBGE) |
| Idade com unidade de medida | `sia.pa.idade_anos` | Idade do paciente com a unidade de medida (o PA registra a idade em anos). |  |
| Raça/cor | `sia.pa.pa_racacor` | Raça/cor do paciente (1 branca, 2 preta, 3 parda, 4 amarela, 5 indígena, 99 sem informação, 0 não exigido). |  |
| Etnia indígena | `sia.pa.pa_etnia` | Etnia indígena do paciente. |  |

### Atendimento

| Variável | Origem | Descrição | Subitens |
|---|---|---|---|
| Instrumento de registro | `sia.pa.pa_docorig` | Instrumento de registro: C boletim consolidado, I boletim individualizado, P autorização (APAC) do procedimento principal, S autorização do procedimento secundário, A registro das ações ambulatoriais de saúde (RAAS) de atenção domiciliar, B RAAS psicossocial. | Grupo |
| Caráter de atendimento | `sia.pa.pa_catend` | Caráter de atendimento (APAC ou boletim individualizado). |  |
| Ocupação do profissional (CBO) | `sia.pa.pa_cbocod` | Ocupação do profissional que realizou o procedimento (CBO). | Grande grupo; Subgrupo principal; Subgrupo; Família; Profissional de saúde (CNES) |
| Motivo de saída (APAC) | `sia.pa.pa_motsai` | Motivo de saída da APAC (0 = sem motivo). |  |
| Óbito (APAC) | `sia.pa.pa_obito` | Indicador de óbito (APAC). |  |
| Encerramento (APAC) | `sia.pa.pa_encerr` | Indicador de encerramento (APAC). |  |
| Permanência (APAC) | `sia.pa.pa_perman` | Indicador de permanência (APAC). |  |
| Alta (APAC) | `sia.pa.pa_alta` | Indicador de alta (APAC). |  |
| Transferência (APAC) | `sia.pa.pa_transf` | Indicador de transferência (APAC). |  |

### Diagnósticos

| Variável | Origem | Descrição | Subitens |
|---|---|---|---|
| Diagnóstico principal (CID-10) | `sia.pa.pa_cidpri` | Diagnóstico principal (CID-10, sem ponto; APAC ou boletim individualizado). | Capítulo; Grupo; Categoria; Agravo de notificação; Agravo de bloqueio; ICSAP — grupo; ICSAP — condição |
| Diagnóstico secundário (CID-10) | `sia.pa.pa_cidsec` | Diagnóstico secundário (CID-10, sem ponto; APAC). | Capítulo; Grupo; Categoria; Agravo de notificação; Agravo de bloqueio; ICSAP — grupo; ICSAP — condição |
| Causa associada (CID-10) | `sia.pa.pa_cidcas` | Causa associada (CID-10, sem ponto; APAC). | Capítulo; Grupo; Categoria; Agravo de notificação; Agravo de bloqueio; ICSAP — grupo; ICSAP — condição |

### Procedimentos

| Variável | Origem | Descrição | Subitens |
|---|---|---|---|
| Procedimento realizado | `sia.pa.pa_proc_id` | Procedimento realizado (SIGTAP, 10 dígitos). | Grupo de procedimento; Subgrupo; Forma de organização; Complexidade na Tabela SUS; Financiamento na Tabela SUS; Situação na Tabela SUS |
| Complexidade do procedimento | `sia.pa.pa_nivcpl` | Complexidade do procedimento (0 não se aplica, 1 atenção básica, 2 média, 3 alta). |  |

### Financiamento

| Variável | Origem | Descrição | Subitens |
|---|---|---|---|
| Tipo de financiamento | `sia.pa.pa_tpfin` | Tipo de financiamento da produção. O subtipo combinado está na coluna pa_financ_subtipo. | Subtipo de financiamento |
| Fonte orçamentária | `sia.pa.pa_fntorc` | Fonte orçamentária. |  |

## Cruzamentos

- Junções com tabelas auxiliares (código do registro = chave da auxiliar): pa_cbocod → sih_aux.pa_cbocod_ocupacoes; pa_cidcas → sih_aux.pa_cidcas_cid10; pa_cidpri → sih_aux.pa_cidpri_cid10; pa_cidsec → sih_aux.pa_cidsec_cid10; pa_coduni → sih_aux.pa_coduni_estabelecimentos; pa_docorig → sih_aux.pa_docorig_instrumentos; pa_munpcn → sih_aux.pa_munpcn_municipios; pa_nat_jur → sih_aux.pa_nat_jur_naturezas; pa_proc_id → sih_aux.pa_proc_id_procedimentos; pa_ufmun → sih_aux.pa_ufmun_municipios; uf_arquivo → sih_aux.uf_arquivo_unidades_federacao.

## Tabelas auxiliares

### `sih_aux.pa_catend_carater`

Caráter de atendimento (mesmos códigos do caráter da internação no SIH). Fonte: CARAT_AT.CNV (TAB_SIA). (8 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código (mesmo tipo de pa.pa_catend). |
| `descricao` |  |

### `sih_aux.pa_cbocod_ocupacoes`

Domínio da coluna pa.pa_cbocod (mesmo conteúdo de sp_pf_cbo_ocupacoes). (2.862 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` |  |
| `descricao` |  |
| `grande_grupo_codigo` |  |
| `grande_grupo_nome` |  |
| `subgrupo_principal_codigo` |  |
| `subgrupo_principal_nome` |  |
| `subgrupo_codigo` |  |
| `subgrupo_nome` |  |
| `familia_codigo` |  |
| `familia_nome` |  |
| `saude` |  |

### `sih_aux.pa_cidcas_cid10`

Domínio da coluna pa.pa_cidcas (mesmo conteúdo de diag_princ_cid10). (14.332 linhas)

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

### `sih_aux.pa_cidpri_cid10`

Domínio da coluna pa.pa_cidpri (mesmo conteúdo de diag_princ_cid10). (14.332 linhas)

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

### `sih_aux.pa_cidsec_cid10`

Domínio da coluna pa.pa_cidsec (mesmo conteúdo de diag_princ_cid10). (14.332 linhas)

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

### `sih_aux.pa_coduni_estabelecimentos`

Domínio da coluna pa.pa_coduni (mesmo conteúdo de cnes_estabelecimentos). (643.785 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` |  |
| `nome` |  |
| `co_municipio` |  |
| `uf_codigo` |  |
| `uf_sigla` |  |
| `tp_pfpj` |  |
| `ds_pfpj` |  |
| `nivel_dep` |  |
| `ds_nivel_dep` |  |
| `no_mantenedora` |  |
| `co_natureza_jur` |  |
| `ds_natureza_jur` |  |
| `tp_unidade` |  |
| `ds_tipo_unidade` |  |
| `co_sub_tipo` |  |
| `ds_sub_tipo` |  |
| `co_tipo_estabelecimento` |  |
| `ds_tipo_estabelecimento` |  |
| `co_atividade_principal` |  |
| `ds_atividade_principal` |  |
| `co_atividade_ensino` |  |
| `ds_atividade_ensino` |  |
| `tp_gestao` |  |
| `ds_gestao` |  |
| `ativo` |  |
| `responsavel` |  |
| `tipo_hospital_codigo` |  |
| `tipo_hospital_nome` |  |
| `fonte_nome` |  |

### `sih_aux.pa_docorig_instrumentos`

Instrumento de registro da produção ambulatorial. Fonte: DOCORIG.CNV (TAB_SIA). (6 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código (mesmo tipo de pa.pa_docorig). |
| `descricao` |  |
| `grupo` | Grupo do instrumento: boletim, autorização ou registro das ações ambulatoriais. |

### `sih_aux.pa_etnia_etnias`

Domínio da coluna pa.pa_etnia (mesmo conteúdo de etnia_etnias). (549 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` |  |
| `descricao` |  |

### `sih_aux.pa_financ_subtipo_subtipos`

Domínio da coluna pa.pa_financ_subtipo (mesmo conteúdo de faec_tp_subtipos). (102 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` |  |
| `descricao` |  |

### `sih_aux.pa_fntorc_fontes`

Domínio da coluna pa.pa_fntorc (mesmo conteúdo de fonte_orc_fontes). (18 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` |  |
| `descricao` |  |

### `sih_aux.pa_mndif_residencia`

Residência do paciente em outro município que a do estabelecimento (invasão). Fonte: Informe Técnico SIASUS e INVASAO.CNV (TAB_SIA). (3 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código (mesmo tipo de pa.pa_mndif). |
| `descricao` |  |

### `sih_aux.pa_motsai_motivos`

Motivo de saída da Autorização de Procedimento Ambulatorial (APAC); mesmos códigos do motivo de saída da internação no SIH. Fonte: MOTSAIPE.CNV (TAB_SIA). (32 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código (mesmo tipo de pa.pa_motsai). |
| `descricao` |  |

### `sih_aux.pa_munpcn_municipios`

Domínio da coluna pa.pa_munpcn (mesmo conteúdo de munic_res_municipios). (5.708 linhas)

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

### `sih_aux.pa_nat_jur_naturezas`

Domínio da coluna pa.pa_nat_jur (mesmo conteúdo de nat_jur_naturezas). (98 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` |  |
| `descricao` |  |
| `grupo_codigo` |  |
| `grupo_nome` |  |
| `esfera` |  |

### `sih_aux.pa_nivcpl_complexidades`

Complexidade do procedimento. Fonte: COMPLEX.CNV. (4 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código (mesmo tipo de pa.pa_nivcpl). |
| `descricao` | Descrição (NULL = código não documentado pelo DATASUS). |

### `sih_aux.pa_proc_id_procedimentos`

Domínio da coluna pa.pa_proc_id (mesmo conteúdo de proc_rea_procedimentos). (5.785 linhas)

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

### `sih_aux.pa_racacor_racas`

Raça/cor do paciente. Fonte: RACA_COR.CNV (TAB_SIA). (7 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código (mesmo tipo de pa.pa_racacor). |
| `descricao` |  |

### `sih_aux.pa_sexo_sexos`

Sexo do paciente. Fonte: SEXO.CNV. (4 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código (mesmo tipo de pa.pa_sexo). |
| `descricao` | Descrição (NULL = código não documentado pelo DATASUS). |

### `sih_aux.pa_tpfin_financiamentos`

Domínio da coluna pa.pa_tpfin (mesmo conteúdo de financ_financiamentos). (7 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` |  |
| `descricao` |  |

### `sih_aux.pa_ufdif_residencia`

Residência do paciente em outra UF que a do estabelecimento (invasão). Fonte: Informe Técnico SIASUS e INVASAO.CNV (TAB_SIA). (3 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código (mesmo tipo de pa.pa_ufdif). |
| `descricao` |  |

### `sih_aux.pa_ufmun_municipios`

Domínio da coluna pa.pa_ufmun (mesmo conteúdo de munic_res_municipios). (5.708 linhas)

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
