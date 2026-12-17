# Componentes de terceiros

O Tabulador SUS é distribuído sob a licença AGPL-3.0 ou posterior (arquivo `LICENSE`). Inclui ou usa:

| Componente | Versão | Licença | Onde |
|---|---|---|---|
| Apache ECharts | 5.6.1 | Apache-2.0 | `tabsus/bi/static/vendor/echarts.min.js` |
| SortableJS | 1.15.6 | MIT | `tabsus/bi/static/vendor/Sortable.min.js` |
| Algoritmo "blast" (descompressão PKWare DCL), de Mark Adler | — | zlib | reimplementado em `rust/src/blast.rs` |
| PyO3 | 0.25 | Apache-2.0 / MIT | ligação do módulo Rust com o Python |
| DuckDB | ≥ 1.4 | MIT | dependência Python |
| FastAPI, Starlette, Uvicorn, Pydantic | — | MIT / BSD-3-Clause | dependências Python |
| openpyxl, xlrd | — | MIT / BSD | dependências Python |
| Anthropic Python SDK (`anthropic`) | — | MIT | assistente com o Claude, dependência opcional |
| pywebview | ≥ 5 | BSD-3-Clause | janela própria (`tabsus app`), dependência opcional |
| PyQt6, PyQt6-WebEngine, QtPy | ≥ 6 | GPL-3.0 (PyQt6), MIT (QtPy) | componente web da janela no Linux, dependência opcional; a GPL-3.0 é compatível com a AGPL-3.0 |

## Símbolo do SUS

O ícone do programa (`tabsus/bi/static/icone.svg` e as versões em `instaladores/`) traz a cruz do SUS, símbolo do
Sistema Único de Saúde, usada como ilustração para indicar a origem dos dados. O símbolo pertence ao poder público e
**não** é coberto pela licença AGPL deste projeto. O desenho da cruz vem do arquivo
[SUS apenas preenchimento.svg](https://commons.wikimedia.org/wiki/File:SUS_apenas_preenchimento.svg) do Wikimedia
Commons, na cor do Manual de Identidade Visual do SUS (RGB 0, 91, 170). O projeto é independente e não tem vínculo
com o Ministério da Saúde.

## Dados

Os dados não acompanham o programa: cada instalação os baixa das fontes oficiais (DATASUS, Ministério da
Saúde, IBGE, IPEA, Fundação Cultural Palmares). As tabelas de referência em `referencias/` são extraídas
dessas fontes, com a origem e a data registradas em `referencias/fontes.json`.
