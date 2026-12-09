# Ficha técnica — Atendimentos individuais por diagnóstico

**Conjunto:** APS — Atendimentos individuais: diagnóstico ou problema (CID-10 e CIAP2), faixa etária e sexo  
**Fonte:** Ministério da Saúde — SIAPS, painel público Práticas assistenciais (siaps.saude.gov.br)  
**Origem dos arquivos:** API pública do SIAPS (Ministério da Saúde), práticas assistenciais: https://apisiaps.saude.gov.br/api/public/praticas-assistenciais  
**Unidade de registro:** Número de linhas da tabela agregada (município × categorias × mês): não é número de atendimentos nem de pessoas. Use a quantidade de atendimentos.  
**Cobertura:** anos 2020 a 2026, 27 UFs  

## Observações

- Tabela já agregada pelo Ministério da Saúde por município, mês e pelas dimensões disponíveis: não há registros individuais, e a medida é a quantidade de atendimentos.
- As combinações de dimensões são consultadas aos poucos na API (carga contínua), para não sobrecarregar o serviço.
- O diagnóstico pode estar em CID-10 ou em CIAP2; os subitens da CID-10 (capítulo, grupo, categoria, agravos, ICSAP) não se aplicam à CIAP2.

## Métricas prontas

| Métrica | Cálculo | Descrição |
|---|---|---|
| Quantidade de atendimentos | soma de Quantidade (aps.ai_diagnostico.quantidade) | Quantidade de atendimentos registrada no e-SUS APS (soma). Um atendimento com mais de um problema registrado conta em cada código: a soma dos diagnósticos passa do número de atendimentos. Cada código conta como foi registrado (CID-10 ou CIAP2); o painel do SIAPS, ao filtrar um capítulo inteiro, soma também os códigos equivalentes da outra classificação. |

## Variáveis

### Período

| Variável | Origem | Descrição | Subitens |
|---|---|---|---|
| Ano da competência/processamento | `aps.ai_diagnostico.ano_arquivo` | Ano da competência (partição). |  |
| Mês/Ano da competência/processamento | `aps.ai_diagnostico.competencia` | Mês e ano em que o registro foi feito. |  |

### Local

| Variável | Origem | Descrição | Subitens |
|---|---|---|---|
| Município do estabelecimento | `aps.ai_diagnostico.municipio` | Município (código IBGE de 6 dígitos) onde o registro foi feito. | UF; Região; Capital; Região de saúde; Macrorregião de saúde; Macrorregião interestadual de saúde; Região metropolitana (IBGE); Mesorregião (PNDR); Amazônia Legal (IBGE); Semiárido (IBGE); Pantanal (IBGE); Quilombos (Fundação Palmares e Censo 2022); População indígena (Censo 2022); Favelas e comunidades urbanas (Censo 2022); Fronteira internacional (IBGE); População (Censo 2022); Faixa de vulnerabilidade social (IVS); Faixa do IDHM |

### Paciente

| Variável | Origem | Descrição | Subitens |
|---|---|---|---|
| Sexo | `aps.ai_diagnostico.sexo` | Sexo da pessoa atendida. |  |
| Faixa etária (SIAPS) | `aps.ai_diagnostico.faixa_etaria` | Faixa etária da pessoa atendida. |  |

### Diagnósticos

| Variável | Origem | Descrição | Subitens |
|---|---|---|---|
| Diagnóstico ou problema (CID-10 ou CIAP2) | `aps.ai_diagnostico.diagnostico` | Diagnóstico ou problema avaliado: código da CID-10 (CID10:...) ou da CIAP2 (CIAP2:...). | Classificação; Capítulo; Grupo; Categoria; Agravo de notificação; Agravo de bloqueio; ICSAP — grupo; ICSAP — condição |

## Cruzamentos

- Junções com tabelas auxiliares (código do registro = chave da auxiliar): diagnostico → sih_aux.aps_diagnosticos; municipio → sih_aux.munic_res_municipios; uf_arquivo → sih_aux.uf_arquivo_unidades_federacao.

## Tabelas auxiliares

### `sih_aux.aps_diagnosticos`

Diagnóstico ou problema avaliado nos atendimentos individuais: CID-10 (descrições oficiais do DATASUS) e CIAP2 (Classificação Internacional de Atenção Primária, 2ª edição). Fonte: SIAPS, painel público Práticas assistenciais (Ministério da Saúde). (14.952 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | CID10:<código sem ponto> ou CIAP2:<código>. |
| `classificacao` | CID-10 ou CIAP2. |
| `original_codigo` | Código como registrado (com ponto na CID-10). |
| `original_descricao` | Título original na CID-10 ou na CIAP2, seguido da classificação. |
| `descricao` | Título original na CID-10 ou na CIAP2. |
| `categoria_codigo` | CID-10: categoria de três caracteres; CIAP2: o próprio código (a CIAP2 não tem categorias). |
| `categoria_descricao` | Título da categoria, seguido da classificação. |
| `capitulo_codigo` |  |
| `capitulo` | Capítulo da CID-10 ou da CIAP2. |
| `grupo_codigo` | Grupo da CID-10 (vazio na CIAP2). |
| `grupo_nome` |  |
| `agravo_notificacao` | Agravo de notificação compulsória (CID-10). |
| `agravo_bloqueio` | Agravo que exige bloqueio (CID-10). |
| `icsap_grupo_numero` | Grupo da lista de internações por condições sensíveis à atenção primária. |
| `icsap_grupo` |  |
| `icsap_condicao` | Condição da lista de internações por condições sensíveis à atenção primária. |

### `sih_aux.aps_faixas_etarias`

Faixas etárias das tabelas da Atenção Primária (as da fonte; não há idade em anos). Fonte: SIAPS, painel público Práticas assistenciais (Ministério da Saúde). (13 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código (ordem da faixa; 99 = sem informação). |
| `descricao` |  |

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

### `sih_aux.pa_sexo_sexos`

Sexo do paciente. Fonte: SEXO.CNV. (4 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` | Código (mesmo tipo de pa.pa_sexo). |
| `descricao` | Descrição (NULL = código não documentado pelo DATASUS). |
