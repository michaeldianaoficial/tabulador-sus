# Ficha técnica — Atendimentos individuais por profissional e equipe

**Conjunto:** APS — Atendimentos individuais: categoria profissional e tipo de equipe  
**Fonte:** Ministério da Saúde — SIAPS, painel público Práticas assistenciais (siaps.saude.gov.br)  
**Origem dos arquivos:** API pública do SIAPS (Ministério da Saúde), práticas assistenciais: https://apisiaps.saude.gov.br/api/public/praticas-assistenciais  
**Unidade de registro:** Número de linhas da tabela agregada (município × categorias × mês): não é número de atendimentos nem de pessoas. Use a quantidade de atendimentos.  
**Cobertura:** anos 2020 a 2026, 27 UFs  

## Observações

- Tabela já agregada pelo Ministério da Saúde por município, mês, categoria profissional e tipo de equipe: a medida é a quantidade de atendimentos.

## Métricas prontas

| Métrica | Cálculo | Descrição |
|---|---|---|
| Quantidade de atendimentos | soma de Quantidade (aps.ai_profissional.quantidade) | Quantidade de atendimentos registrada no e-SUS APS (soma). Registros sem equipe vinculada aparecem como "Sem equipe identificada". |

## Variáveis

### Período

| Variável | Origem | Descrição | Subitens |
|---|---|---|---|
| Ano da competência/processamento | `aps.ai_profissional.ano_arquivo` | Ano da competência (partição). |  |
| Mês/Ano da competência/processamento | `aps.ai_profissional.competencia` | Mês e ano em que o registro foi feito. |  |

### Local

| Variável | Origem | Descrição | Subitens |
|---|---|---|---|
| Município do estabelecimento | `aps.ai_profissional.municipio` | Município (código IBGE de 6 dígitos) onde o registro foi feito. | UF; Região; Capital; Região de saúde; Macrorregião de saúde; Macrorregião interestadual de saúde; Região metropolitana (IBGE); Mesorregião (PNDR); Amazônia Legal (IBGE); Semiárido (IBGE); Pantanal (IBGE); Quilombos (Fundação Palmares e Censo 2022); População indígena (Censo 2022); Favelas e comunidades urbanas (Censo 2022); Fronteira internacional (IBGE); População (Censo 2022); Faixa de vulnerabilidade social (IVS); Faixa do IDHM |

### Profissional e equipe

| Variável | Origem | Descrição | Subitens |
|---|---|---|---|
| Categoria profissional (SIAPS) | `aps.ai_profissional.categoria_profissional` | Categoria profissional de quem registrou. |  |
| Tipo de equipe | `aps.ai_profissional.tipo_equipe` | Tipo de equipe da Atenção Primária. |  |

## Cruzamentos

- Junções com tabelas auxiliares (código do registro = chave da auxiliar): municipio → sih_aux.munic_res_municipios; uf_arquivo → sih_aux.uf_arquivo_unidades_federacao.

## Tabelas auxiliares

### `sih_aux.aps_categorias_profissionais`

Categoria profissional (agrupamento das ocupações CBO feito pelo SIAPS). Fonte: SIAPS, painel público Práticas assistenciais (Ministério da Saúde). (29 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` |  |
| `descricao` | Descrição (NULL = categoria sem nome no catálogo do SIAPS). |

### `sih_aux.aps_tipos_equipe`

Tipo de equipe da Atenção Primária. Fonte: SIAPS, painel público Práticas assistenciais (Ministério da Saúde). (9 linhas)

| Coluna | Descrição |
|---|---|
| `codigo` |  |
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
