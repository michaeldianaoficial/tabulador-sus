# Guia rápido de pesquisas — SIH/SUS (RD e SP) no DuckDB

Os dados ficam no armazém Parquet (`dados/armazem`) e são consultados pelo DuckDB: `sih.rd` (1 linha
por AIH) e `sih.sp` (1 linha por item lançado na AIH), tabelas auxiliares em `sih_aux` e uma cópia
do controle da carga em `sih_ctl`. Para escrever SQL:

```bash
tabsus sql                                   # modo interativo (termine cada consulta com ;)
tabsus sql "SELECT count(*) FROM rd WHERE ano_arquivo = 2025"
tabsus sql -f consulta.sql --csv resultado.csv
```

O `search_path` já vem como `sih, sih_aux, sih_ctl`: escreva `rd`, `sp` e `munic_res_municipios`
direto. O SQL é o do DuckDB (`count(*) FILTER (WHERE ...)`,
`date_trunc`, `extract`, `ROLLUP`, `GROUPING SETS`, `::text`). Em Python:
`from tabsus.bi.conexao import Banco, carregar_config; Banco(carregar_config()).con.sql("...")`.

## 1. A ideia em 30 segundos

```
                  ┌──────────────────────────────┐
                  │  rd  (1 linha = 1 AIH paga)  │   ← tabela de dados (fatos)
                  │  munic_res, cnes, proc_rea,  │
                  │  diag_princ, sexo, ...       │
                  └───────────────┬──────────────┘
          rd.<coluna> = <coluna>_<assunto>.codigo
       ┌──────────────┬───────────┴─────┬──────────────────┐
 munic_res_municipios  cnes_estabelecimentos  proc_rea_procedimentos  diag_princ_cid10 ...
```

**Regra única de cruzamento:** a tabela auxiliar de uma coluna se chama
`<nome_da_coluna>_<assunto>` e a chave é sempre `codigo`, no **mesmo tipo** da coluna:

```sql
SELECT m.uf_sigla, count(*) AS internacoes
FROM rd r
JOIN munic_res_municipios m ON m.codigo = r.munic_res
WHERE r.ano_arquivo = 2024
GROUP BY 1 ORDER BY 2 DESC;
```

Colunas que compartilham domínio têm uma **view** com o nome da regra, que aponta para a
mesma tabela — então o padrão continua valendo: `rd.munic_mov` → `munic_mov_municipios`,
`rd.diagsec3` → `diagsec3_cid10`, `rd.proc_solic` → `proc_solic_procedimentos`.

Use sempre `LEFT JOIN` se quiser manter códigos sem descrição (ex.: CID inválido digitado).
Todo código presente nos dados existe na tabela auxiliar (com `descricao` NULL quando o
DATASUS não o documenta), então `JOIN` simples não perde linhas.

## 2. Mapa de cruzamentos

| Coluna em `rd` | Tabela auxiliar | O que ela traz além do nome |
|---|---|---|
| `munic_res`, `munic_mov` | `munic_res_municipios`, `munic_mov_municipios` | UF, região, capital, região de saúde, macrorregião de saúde, macrorregião interestadual, região metropolitana (IBGE), mesorregião PNDR, Amazônia Legal, Semiárido, Pantanal, situação quilombola, população indígena, favelas, fronteira, faixas de IVS e IDHM, população 2022 — ver seção 4.1 |
| `uf_arquivo` (UF do arquivo = do hospital) | `uf_arquivo_unidades_federacao` | código IBGE, nome, região |
| `cnes` | `cnes_estabelecimentos` | nome, `responsavel` (CNPJ ou CPF e razão social), tipo de unidade e de estabelecimento, gestão, `tipo_hospital_codigo/_nome` (1 HU do MEC gerido pela EBSERH; 2 HU do MEC; 3 Hospital Federal; 0 demais) |
| `proc_rea`, `proc_solic` | `proc_rea_procedimentos`, `proc_solic_procedimentos` | grupo, subgrupo e forma de organização (SIGTAP) |
| `diag_princ`, `diagsec1`..`diagsec9`, `cid_asso`, `cid_morte`, `cid_notif` | `diag_princ_cid10` e views `<coluna>_cid10` | nomes oficiais completos do DATASUS; categoria (3 caracteres), grupo (`grupo_codigo` como faixa, ex.: `I60-I69`, e `grupo_nome`), capítulo, agravo de notificação, agravo com bloqueio, **ICSAP** (`icsap_grupo_numero`, `icsap_grupo`, `icsap_condicao`) |
| `idade_anos` (virtual) | `idade_anos_faixas` | faixas da **pirâmide etária do IBGE** (0 a 4, 5 a 9, ..., 95 a 99, 100 anos ou mais; esquema `IBGE`) como intervalos |
| `sexo` | `sexo_sexos` | |
| `raca_cor` / `etnia` | `raca_cor_racas` / `etnia_etnias` | |
| `nacional` | `nacional_nacionalidades` | |
| `car_int` | `car_int_carater` | eletivo, urgência, acidentes... |
| `cobranca` | `cobranca_motivos` | motivo de saída/permanência (alta, óbito, transferência...) |
| `ident` | `ident_tipos_aih` | 1 normal, 5 longa permanência |
| `complex` | `complex_complexidades` | |
| `financ` / `faec_tp` | `financ_financiamentos` / `faec_tp_subtipos` | |
| `nat_jur` | `nat_jur_naturezas` | grande grupo CONCLA (`grupo_codigo/_nome`: 1 Administração Pública ... 5 Organizações Internacionais) e esfera |
| `gestao` | `gestao_tipos` | 1 Municipal, 2 Estadual |
| `fonte_orc` | `fonte_orc_fontes` | |

Sem tabela auxiliar (já são medidas ou indicadores): valores `val_*`, `dias_perm`,
`qt_diarias`, `diar_acom`, `uti_mes_to`, `uti_int_to` e o booleano `morte`.

Campos do arquivo do DATASUS que **não são importados** (sem uso analítico ou sempre vazios na
disseminação) estão listados em `tabela.campos_excluidos` (`tabsus/config.py`): ex. `remessa`, `nasc`,
`cgc_hosp`, `uf_zi`, `espec`, `marca_uti`, `gestor_*`, `val_sadt`. Para voltar a importar um deles, tire-o
da lista e rode `tabsus sync --tabelas rd --forcar` (recarrega todos os arquivos). No SP, a lista é a dos
campos **importados** (`conjuntos.sp.tabela.campos_incluidos`).

Descrição de cada coluna:

```sql
SELECT column_name, data_type, comment FROM duckdb_columns() WHERE schema_name = 'sih' AND table_name = 'rd';
SELECT table_name, comment FROM duckdb_tables() WHERE schema_name = 'sih_aux';
```

## 3. Tipos — o que mudou em relação ao DBF

| No DBF | No armazém | Consequência |
|---|---|---|
| `"0303140151"` (texto) | `303140151` (integer) | zeros à esquerda somem; para exibir: `lpad(proc_rea::text, 10, '0')` |
| `"20240115"` | `2024-01-15` (date) | use funções de data: `date_trunc('month', dt_inter)`, `extract(year FROM dt_inter)` |
| `"1"`/`"0"` em MORTE, IND_VDRL... | `true`/`false` | `count(*) FILTER (WHERE morte)` ou `sum(morte::int)` |
| `"0000"` em colunas de CID | `NULL` | `diagsec1 IS NOT NULL` = tem diagnóstico secundário |
| CID, CBO, ETNIA | `text` | contêm letras (`J189`, `2231F9` na tabela CBO, `X327`) |

## 4. Partições — escreva filtros que as aproveitem

Cada arquivo do DATASUS (`RDUFAAMM`, `SPUFAAMM`) é um Parquet em
`fatos/<tabela>/ano_arquivo=<AAAA>/uf_arquivo=<UF>/`. **`ano_arquivo`** é o ano de
competência/processamento (igual a `ano_cmpt`) e **`uf_arquivo`** a UF do arquivo (= UF do
hospital). Filtrar por **essas duas colunas** faz o DuckDB abrir só os arquivos necessários
(filtrar por `ano_cmpt` dá o mesmo resultado, mas abre todos):

```sql
WHERE r.ano_arquivo BETWEEN 2022 AND 2024 AND r.uf_arquivo = 'SP'   -- abre 36 de 3.480 arquivos
```

* `competencia` (virtual) = `make_date(ano_cmpt, mes_cmpt, 1)`.
* **Competência ≠ data de internação.** Uma AIH processada em 2024 pode ter `dt_inter` em
  2023. Para séries por data de internação, filtre `dt_inter` **e** um intervalo de
  `ano_arquivo` um pouco mais largo, para manter o pruning:
  `WHERE r.dt_inter >= '2023-01-01' AND r.dt_inter < '2024-01-01' AND r.ano_arquivo BETWEEN 2023 AND 2024`.
* Filtrar UF pela tabela de municípios (`m.uf_sigla = 'SP'`) funciona, mas não poda
  arquivos; para a UF do hospital prefira `r.uf_arquivo = 'SP'`. Para a UF de **residência**
  (que pode diferir da do hospital), `r.munic_res BETWEEN 350000 AND 359999` é o filtro mais rápido.
* Totais com `ROLLUP`, `CUBE` ou `GROUPING SETS` mantêm a poda:

  ```sql
  SELECT sexo, count(*) FROM rd WHERE ano_arquivo = 2024 AND uf_arquivo = 'AC' GROUP BY ROLLUP (sexo);
  ```

### 4.1 Atributos sociais e territoriais dos municípios

Valem para a residência (`munic_res`) e para o estabelecimento (`munic_mov`). Fontes e datas em
`referencias/fontes.json`; `tabsus referencias atualizar` baixa de novo e `tabsus dominios --forcar` aplica.

| Coluna | Significado | Fonte |
|---|---|---|
| `regiao_saude_*`, `macrorregiao_saude_*`, `macrorregiao_interestadual_*` | região de saúde, macrorregião de saúde e macrorregião interestadual; códigos antigos ou errados nos registros (ex.: Manaus 132603, subdivisões de Brasília) herdam a do município de mesmo nome | Ministério da Saúde, painel Regionalização no SUS |
| `regiao_metropolitana_*` | recorte metropolitano (RM, RIDE, aglomerações urbanas), composição mais recente | IBGE |
| `amazonia_legal`, `semiarido`, `pantanal` | município da Amazônia Legal; do Semiárido (delimitação SUDENE); com área no bioma Pantanal (escala 1:250.000) | IBGE, edições mais recentes |
| `quilombo_situacao_codigo` / `_nome` | 1 = possui quilombo certificado pela Fundação Palmares; 2 = possui apenas população quilombola no Censo 2022; 0 = não possui | Fundação Palmares; IBGE, SIDRA 9578 |
| `indigena_situacao_codigo` / `_nome` | 1 = aldeada (população em terras indígenas); 2 = em contexto urbano (fora de terras indígenas, situação urbana); 3 = aldeada e em contexto urbano; 4 = apenas em área rural fora de terras indígenas; 0 = não possui | IBGE, Censo 2022, SIDRA 9971 |
| `favela` | possui favelas e comunidades urbanas | IBGE, Censo 2022, SIDRA 9883 |
| `fronteira_situacao_codigo` / `_nome` | 1 = cidade gêmea; 2 = faz fronteira internacional; 3 = faixa de fronteira sem fronteira internacional; 0 = fora da faixa | IBGE |
| `ivs_faixa_codigo` / `_nome` | faixa do Índice de Vulnerabilidade Social (muito baixa até 0,200; baixa até 0,300; média até 0,400; alta até 0,500; muito alta) | IPEA, edição municipal mais recente (2010) |
| `idhm_faixa_codigo` / `_nome` | faixa do IDHM (muito baixo até 0,499; baixo até 0,599; médio até 0,699; alto até 0,799; muito alto) | IPEA/PNUD, Atlas (2010) |
| `populacao_2022` | população residente, denominador para taxas | IBGE, Censo 2022 (pelo painel do MS) |

Municípios sem IVS ou IDHM próprios (criados depois de 2010) recebem a faixa da média dos
municípios da sua região de saúde. A lista de municípios em extrema pobreza do TabWin (Plano
Brasil Sem Miséria) não tem edição oficial atual e foi retirada, assim como microrregião IBGE,
território da cidadania, faixa/zona de fronteira do TabWin e região administrativa do DF.

```sql
-- AIHs de residentes em municípios com quilombo certificado, por situação de fronteira
SELECT m.fronteira_situacao_nome, count(*)
FROM sih.rd r JOIN sih_aux.munic_res_municipios m ON m.codigo = r.munic_res
WHERE r.ano_arquivo = 2024 AND m.quilombo_situacao_codigo = 1
GROUP BY 1;
```

## 5. Idade

`rd.idade` está na unidade de `cod_idade` (dias, meses, anos, anos+100). Use a coluna
virtual **`idade_anos`**, já convertida:

```sql
-- internações por faixa etária (pirâmide etária do IBGE: grupos de 5 anos até 100 anos ou mais)
SELECT f.ordem, f.faixa, count(*)
FROM rd r
JOIN idade_anos_faixas f
  ON f.esquema = 'IBGE'
 AND ((r.idade_anos IS NULL AND f.idade_min IS NULL)          -- "Idade ignorada"
      OR (r.idade_anos >= f.idade_min AND (f.idade_max IS NULL OR r.idade_anos < f.idade_max)))
WHERE r.ano_arquivo = 2024
GROUP BY 1, 2 ORDER BY 1;

-- faixa livre, sem tabela: menores de 1 ano, idosos
WHERE r.idade_anos < 1          -- < 1 ano
WHERE r.idade_anos >= 60        -- 60+
-- faixas de 10 anos
SELECT width_bucket(r.idade_anos, 0, 100, 10) ...
```

## 6. Itens da AIH — tabela `sp`

`sih.sp` (arquivos SP do DATASUS, ~1,8 bilhão de linhas) traz **cada item lançado na AIH**:
procedimento principal, exames, consultas, diárias, atos profissionais, órteses/próteses, com o
valor e o tipo de valor de cada um. Só guarda o que é do item; tudo o que é da internação
(paciente, hospital, diagnóstico, datas, municípios) vem do `rd`, pela junção:

```sql
FROM sp s
JOIN rd r USING (ano_arquivo, uf_arquivo, n_aih, dt_saida)   -- 1 item -> 1 AIH (chave única no rd)
```

`dt_saida` faz parte da chave porque uma AIH de longa permanência pode ser apresentada mais de uma
vez com o mesmo número. Filtre `ano_arquivo`/`uf_arquivo` nas **duas** tabelas, para que cada uma
abra só os arquivos do recorte.

| Coluna em `sp` | Tabela auxiliar | Observação |
|---|---|---|
| `sp_atoprof` | `sp_atoprof_procedimentos` (= `proc_rea_procedimentos`) | grupo, subgrupo, forma |
| `in_tp_val` | `in_tp_val_tipos` | `componente` (SH = serviço hospitalar, SP = profissional) e `origem` (SUS, complemento federal, complemento local) |
| `sp_pf_cbo`, `pa_cbocod` | `sp_pf_cbo_ocupacoes` | `000000` = item sem profissional; estrutura da CBO 2002: `grande_grupo_*`, `subgrupo_principal_*`, `subgrupo_*`, `familia_*` (código e nome); `saude` = profissional de saúde segundo o CNES |
| `sp_financ` | `sp_financ_financiamentos` | financiamento do item (difere do da AIH em ~1–2% dos itens) |
| `sp_co_faec` | `sp_co_faec_subtipos` | `0` = não é FAEC |

Medidas: `sp_qtd_ato`, `sp_qt_proc` e o valor **em centavos** `sp_valato_cent` (inteiro, para
economizar espaço). Em reais: `sp_valato_cent / 100.0`; `sum(sp_valato_cent) / 100.0` é exato.

**A soma dos itens fecha com o RD:** por AIH, `sum(sp_valato)` = `rd.val_tot`; somando só os
itens SH (`in_tp_val` 1, 3, 5) = `rd.val_sh`, e só os SP (2, 4, 6) = `rd.val_sp`.

**Metade dos itens tem valor zero:** são exames e consultas apenas registrados na AIH
(hemograma, creatinina, consulta especializada...). Servem para contar o que foi feito; para
valores, filtre `sp_valato_cent > 0` ou simplesmente some.

**Exames feitos nas internações por pneumonia (2024):**

```sql
SELECT lpad(p.codigo::text, 10, '0') AS codigo, p.nome, count(DISTINCT (s.uf_arquivo, s.n_aih, s.dt_saida)) AS aih, sum(s.sp_qtd_ato) AS qtd
FROM sp s
JOIN rd r USING (ano_arquivo, uf_arquivo, n_aih, dt_saida)
JOIN sp_atoprof_procedimentos p ON p.codigo = s.sp_atoprof
WHERE s.ano_arquivo = 2024 AND r.ano_arquivo = 2024
  AND r.diag_princ BETWEEN 'J12' AND 'J189' AND p.grupo_codigo = 2      -- grupo 02: diagnóstico
GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 20;
```

**Valor pago a profissionais por grande grupo da CBO e UF do hospital:**

```sql
SELECT s.uf_arquivo, o.grande_grupo_nome, sum(s.sp_valato_cent) / 100.0 AS valor
FROM sp s
JOIN sp_pf_cbo_ocupacoes o ON o.codigo = s.sp_pf_cbo
JOIN in_tp_val_tipos t ON t.codigo = s.in_tp_val
WHERE s.ano_arquivo = 2025 AND t.componente = 'SP'
GROUP BY 1, 2 ORDER BY 1, 3 DESC;
```

**Composição do valor das AIH de um hospital (SH x SP, SUS x complementos):**

```sql
SELECT t.componente, t.origem, sum(s.sp_valato_cent) / 100.0 AS valor
FROM sp s
JOIN rd r USING (ano_arquivo, uf_arquivo, n_aih, dt_saida)
JOIN in_tp_val_tipos t ON t.codigo = s.in_tp_val
WHERE s.ano_arquivo = 2025 AND r.ano_arquivo = 2025 AND s.uf_arquivo = 'MG' AND r.uf_arquivo = 'MG'
  AND r.cnes = 1234567                                 -- código CNES do hospital
GROUP BY 1, 2 ORDER BY 1, 2;
```

O `sp` de um ano em todo o Brasil (~200 milhões de itens) é lido em menos de 1 s; os 10 anos, em
poucos segundos. Juntar com o `rd` custa mais: **sempre** filtre `ano_arquivo` (e, se der,
`uf_arquivo`) nas duas tabelas.

## 7. Receitas

**Contar internações como o TabNet** (não conta AIH de longa permanência, `ident = 5`):

```sql
SELECT r.ano_arquivo, count(*) AS internacoes,
       count(*) FILTER (WHERE r.morte) AS obitos,
       round(100.0 * count(*) FILTER (WHERE r.morte) / count(*), 2) AS taxa_mortalidade,
       sum(r.val_tot) AS valor_total,
       round(avg(r.dias_perm), 1) AS media_permanencia
FROM rd r
WHERE r.ident = 1
GROUP BY 1 ORDER BY 1;
```

**Top 10 causas (capítulo CID) por região de saúde de residência:**

```sql
SELECT m.regiao_saude_nome, c.capitulo, count(*) n
FROM rd r
JOIN munic_res_municipios m ON m.codigo = r.munic_res
JOIN diag_princ_cid10   c ON c.codigo = r.diag_princ
WHERE r.ano_arquivo = 2024 AND m.uf_sigla = 'MG' AND r.ident = 1
GROUP BY 1, 2 ORDER BY 1, 3 DESC;
```

**Internações por Condições Sensíveis à Atenção Primária (ICSAP):**

```sql
SELECT c.icsap_grupo, count(*)
FROM rd r JOIN diag_princ_cid10 c ON c.codigo = r.diag_princ
WHERE r.ano_arquivo = 2024 AND r.ident = 1 AND c.icsap_grupo IS NOT NULL
GROUP BY 1 ORDER BY 2 DESC;
```

**Partos normais x cesáreos por UF do hospital:**

```sql
SELECT u.codigo AS uf, p.nome, count(*)
FROM rd r
JOIN proc_rea_procedimentos p ON p.codigo = r.proc_rea
JOIN uf_arquivo_unidades_federacao u ON u.codigo = r.uf_arquivo
WHERE r.ano_arquivo = 2024 AND p.forma_codigo IN (31001, 41101)   -- 03.10.01 parto / 04.11.01 cesariana
GROUP BY 1, 2 ORDER BY 1, 2;
```

**Hospitais universitários federais (MEC/EBSERH):**

```sql
SELECT e.nome, count(*) aih, sum(r.val_tot) valor
FROM rd r JOIN cnes_estabelecimentos e ON e.codigo = r.cnes
WHERE r.ano_arquivo = 2024 AND e.tipo_hospital_codigo IN (1, 2)
GROUP BY 1 ORDER BY 2 DESC;
```

**Fluxo residência → internação (pacientes atendidos fora do município):**

```sql
SELECT mr.nome AS residencia, mm.nome AS internacao, count(*)
FROM rd r
JOIN munic_res_municipios mr ON mr.codigo = r.munic_res
JOIN munic_mov_municipios mm ON mm.codigo = r.munic_mov
WHERE r.ano_arquivo = 2024 AND r.uf_arquivo = 'BA' AND r.munic_res <> r.munic_mov
GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 20;
```

**Qualquer diagnóstico (principal ou secundário) de uma lista de CIDs:**

```sql
WHERE 'E11' IN (left(r.diag_princ,3), left(r.diagsec1,3), left(r.diagsec2,3) /* ... */)
-- ou, por categoria, usando a tabela:
JOIN diag_princ_cid10 c ON c.codigo = r.diag_princ AND c.categoria_codigo BETWEEN 'E10' AND 'E14'
```

**Série mensal (competência) de um procedimento:**

```sql
SELECT r.competencia, count(*)
FROM rd r
WHERE r.proc_rea = 303140151 AND r.ano_arquivo >= 2022
GROUP BY 1 ORDER BY 1;
```

## 8. Cuidados de interpretação

* **`rd`: 1 linha = 1 AIH paga**, não 1 pessoa; **`sp`: 1 linha = 1 item da AIH** — para contar
  AIH a partir do `sp`, use `count(DISTINCT (uf_arquivo, n_aih, dt_saida))` ou, melhor, conte no `rd`. Internações longas geram várias AIH (`ident = 5`,
  `seq_aih5`). O mesmo paciente pode ter várias internações (não há identificador de pessoa).
* `sexo = 3` é o código antigo de feminino (a tabela já o rotula assim).
* `val_tot` já inclui os complementos federal e do gestor (`val_*_fed`, `val_*_ges`).
* Alguns CIDs recentes (ex.: U09, U10, N18.3, C82.3, A97) ainda não constam do `CID10.DBF` do
  TabWin; a descrição deles vem das atualizações da CID-10 pela OMS — veja `fonte_descricao`.
  Códigos de 1 letra (ex.: `A`) vêm de campos truncados na origem (`diagsec9`).
* Nomes de estabelecimentos ausentes no TAB_SIH são buscados na API de dados abertos do CNES
  (Ministério da Saúde) — coluna `fonte_nome` em `cnes_estabelecimentos`; detalhes em
  `sih_ctl.consulta_externa`.
* Os dados do ano corrente (e às vezes de anos anteriores) são **reprocessados pelo DATASUS**;
  a automação recarrega automaticamente os arquivos alterados, então números recentes podem mudar.

## 9. Desempenho

* Filtre sempre por `ano_arquivo` (e, se possível, `uf_arquivo`) — veja a seção 4.
* Não há índices: o Parquet é colunar (cada consulta lê só as colunas que usa) e guarda mínimo e
  máximo de cada coluna a cada ~120 mil linhas, o que já descarta blocos em filtros seletivos.
* O DuckDB usa 6 threads e até 4 GB de memória (`[duckdb]` em `dados/bi.toml`); acima disso, usa disco
  em `dados/tmp/duckdb`. Numa sessão: `SET threads = 12;`.
* Resultado que você consulta toda hora? Grave num Parquet e leia dele:
  `COPY (SELECT ...) TO 'meu_resumo.parquet' (FORMAT parquet);` e
  `SELECT * FROM 'meu_resumo.parquet';` (refaça depois de cada sincronização).

## 10. Saber o que está carregado

`sih_ctl` é uma cópia, feita ao abrir o `tabsus sql`, do controle do armazém (`dados/armazem/controle.sqlite`).

```sql
SELECT * FROM sih_ctl.vw_situacao ORDER BY prefixo, ano, uf;           -- arquivos e linhas por tabela x ano x UF
SELECT * FROM sih_ctl.arquivo WHERE erro IS NOT NULL;                  -- falhas
SELECT * FROM sih_ctl.execucao ORDER BY id DESC LIMIT 10;              -- histórico das execuções
SELECT * FROM sih_ctl.vw_eventos LIMIT 50;                             -- inclusões, recargas, remoções
SELECT arquivo_id, json_extract(detalhes, '$.valores_invalidos') AS invalidos   -- valores fora do tipo (viraram NULL)
  FROM sih_ctl.evento WHERE json_extract(detalhes, '$.valores_invalidos')::VARCHAR NOT IN ('{}', 'null');
```

Para saber de que arquivo veio uma linha: `arquivo_id` → `sih_ctl.arquivo.id` (RDUFAAMM ou SPUFAAMM).

Ou, no terminal: `tabsus status`.
