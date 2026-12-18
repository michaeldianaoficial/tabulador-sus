# Tabulador SUS

> Projeto independente, gratuito e de código aberto. **Não é um produto oficial** do Ministério da Saúde nem do
> DATASUS e não tem vínculo com eles. A cruz do SUS no ícone só indica a origem dos dados.

Se você, como eu, faz tabulações complexas com os dados que o DATASUS publica para o TabWin, sabe quanto tempo se
perde baixando arquivos e cruzando tudo em outras ferramentas, como bancos de dados. Parte da solução está aqui.
Ela nasceu de muita análise de negócio da minha parte e do trabalho de um grande desenvolvedor chamado Claude.

O Tabulador SUS é um tabulador simples, rápido e eficiente para os dados oficiais de atendimentos do SUS. Você
monta as tabelas arrastando e soltando variáveis. Também pode ligar um modelo de inteligência artificial (IA), na
nuvem ou no seu próprio computador, e perguntar em português comum, por exemplo: "quantas internações por saúde
mental aconteceram de 2016 a 2025 em Minas Gerais, por ano?".

Os resultados aparecem em tabelas, gráficos, mapas, pirâmide etária, mapa de fluxos e outras visualizações simples.
Tudo pode ser exportado para Excel, CSV ou PDF.

O programa baixa sozinho os arquivos do servidor do DATASUS e os converte para o formato Parquet. Esse formato
deixa as consultas rápidas e ocupa pouco espaço em disco.

Outro diferencial: muitas informações dos arquivos do TabWin estão desatualizadas. Troquei essas informações por
fontes oficiais atuais, como a população do Censo 2022, a regionalização do Ministério da Saúde e as tabelas
oficiais completas da CID-10, da Tabela SUS (SIGTAP) e da Classificação Brasileira de Ocupações (CBO). Também
acrescentei outras informações úteis, como a taxa de ocupação de leitos e os índices de vulnerabilidade social
(IVS) e de desenvolvimento humano (IDHM) dos municípios.

Por enquanto, estão disponíveis:

- as **internações** do SIH/SUS (as AIHs). Os arquivos RD e SP ficam num só conjunto, o que facilita os
  cruzamentos, inclusive com o cadastro de estabelecimentos (CNES) para calcular a **ocupação de leitos**;
- os **atendimentos ambulatoriais** do SIA/SUS;
- os **atendimentos da Atenção Primária** (SIAPS), em tabelas já resumidas por município e mês. O programa não
  baixa essas tabelas: elas aparecem no painel quando os arquivos estão na pasta de dados (veja abaixo).

E aguardem novidades em breve.

Todos os dados usados são públicos e vêm dos sites oficiais dos órgãos e instituições responsáveis.

> Quer consultar os dados com SQL? Leia o **[guia de pesquisas](GUIA_PESQUISAS.md)**.
> Quer saber de onde vem cada número? Veja as **[fichas técnicas](docs/fichas/README.md)**.

## O que você consegue fazer

- **Tabular arrastando e soltando:** coloque variáveis em linhas, colunas, valores e filtros. As consultas
  comuns ficam prontas em menos de um segundo.
- **Ver de várias formas:** tabela, barras, linhas, áreas, pizza, pirâmide etária, mapa por município, região de
  saúde ou UF, e mapa de fluxos (onde o paciente mora × onde foi atendido).
- **Descer nos detalhes:** clique numa região para ver os municípios, num capítulo da CID para ver as doenças, ou
  num número para ver os registros que formam aquele número.
- **Perguntar em português:** o assistente de IA monta a análise para você. A análise fica na tela, e você pode
  conferir e mudar o que quiser.
- **Manter tudo atualizado:** uma vez por dia, o programa confere o servidor do DATASUS e baixa só o que mudou.
- **Usar no computador ou na rede de casa:** o painel abre numa janela própria ou no navegador. Outros
  computadores e celulares da mesma rede também podem acessar.

## Dados disponíveis

| Conjunto | Fonte | O que cada registro representa |
|---|---|---|
| Internações | SIH/SUS, arquivos RD (AIH) e SP (itens da AIH) | uma AIH (autorização de internação hospitalar) ou um item dela |
| Ocupação de leitos | SIH/SUS + leitos do CNES | um estabelecimento, num tipo de leito, num mês |
| Produção ambulatorial | SIA/SUS, arquivos PA | a produção de um procedimento ambulatorial |
| Atenção Primária | SIAPS (Ministério da Saúde) | a quantidade de atendimentos, visitas ou atividades num município e mês |

Você escolhe o período (a partir de 2008) e as UFs. Para ter uma ideia do tamanho: as internações de todo o
Brasil de 2016 a 2026 têm 1,9 bilhão de linhas e ocupam 11 GB. A produção ambulatorial do mesmo período tem 5,5
bilhões de linhas e ocupa 41 GB. Mesmo assim, as internações inteiras são lidas em menos de 1 segundo.

## Como instalar

Baixe o instalador na **[página de versões](https://github.com/michaeldianaoficial/tabulador-sus/releases)**.

- **Windows:** `tabulador-sus-<versão>-windows-x64.exe`.
  - Instala só para o seu usuário. Não precisa de administrador nem de Python.
  - Cria o atalho "Tabulador SUS" no menu Iniciar. Se você marcar, também cria a atualização diária dos dados
    (às 14h).
  - O instalador não tem assinatura digital. O Windows pode mostrar um aviso: clique em "Mais informações" e
    depois em "Executar assim mesmo".
- **macOS:** `tabulador-sus-<versão>-macos-arm64.dmg` (Macs com chip Apple, de 2020 em diante) ou
  `tabulador-sus-<versão>-macos-intel.dmg` (Macs com processador Intel).
  - Abra o `.dmg` e arraste "Tabulador SUS" para a pasta Aplicativos. Não precisa de Python.
  - O aplicativo não tem a certificação da Apple. Na primeira vez, o macOS vai bloquear a abertura. Para liberar:
    abra **Ajustes do Sistema › Privacidade e Segurança** e clique em **Abrir Mesmo Assim**.
  - A atualização dos dados roda pelo painel ("Gerenciar dados"). Pelo Terminal:
    `"/Applications/Tabulador SUS.app/Contents/MacOS/tabsus" sync`.
- **Linux, qualquer distribuição (Flatpak):** `tabulador-sus-<versão>.flatpak`.
  - Instale com `flatpak install --user tabulador-sus-<versão>.flatpak` e abra "Tabulador SUS" no menu.
  - A atualização dos dados roda pelo painel ("Gerenciar dados") ou pelo terminal:
    `flatpak run --command=tabsus io.github.michaeldianaoficial.TabuladorSUS sync`.
- **Linux, Fedora:** `tabulador-sus-<versão>-linux-x86_64.tar.gz`. Extraia e rode `systemd/instalar-fedora.sh`.
  Ele instala tudo, inclusive a atualização diária. Use `--so-painel` para instalar só o painel.

### A partir do código

```bash
git clone https://github.com/michaeldianaoficial/tabulador-sus && cd tabulador-sus
python3 -m venv ~/.local/share/virtualenvs/tabsus
~/.local/share/virtualenvs/tabsus/bin/pip install -e ".[web,app]"
tools/compilar_rust.sh            # módulo que lê os arquivos DBC (Fedora: sudo dnf install rust cargo gcc)
tabsus sync                       # primeira carga, direto do servidor do DATASUS
systemd/instalar.sh               # atualização diária (Linux, systemd)
systemd/instalar-web.sh           # painel como serviço, na porta 8050
```

Requisitos: Python 3.11 ou mais recente e Rust. Nos exemplos deste documento, `tabsus` é
`~/.local/share/virtualenvs/tabsus/bin/tabsus` (ou o comando com o ambiente ativado).

### Onde ficam os arquivos

| O quê | Linux | macOS | Windows | Para mudar |
|---|---|---|---|---|
| Dados (armazém, registros de uso, análises salvas) | `~/.local/share/tabsus` | `~/Library/Application Support/tabsus` | `%LOCALAPPDATA%\tabsus` | `TABSUS_DADOS` |
| Configuração | `~/.config/tabsus` | `~/Library/Application Support/tabsus` | `%APPDATA%\tabsus` | `TABSUS_CONFIG_DIR` |

A pasta de dados basta para levar tudo para outro computador. Copie a pasta inteira, menos `bi.sqlite` (análises
salvas), `bi.toml` (chave antiga do assistente), registros de uso e temporários. Faça a cópia com o painel e a
atualização parados, porque o `armazem/controle.sqlite` não pode ser copiado no meio de uma gravação.

## Primeiros passos

1. **Abra o Tabulador SUS** pelo atalho do menu. Na primeira vez, ele abre direto em **Gerenciar dados**.
2. **Escolha os dados:** marque os conjuntos, o período e as UFs. A tela mostra quanto vai baixar, quanto espaço
   vai ocupar e quanto espaço livre há no disco. Clique em **Gravar e baixar agora**. Dá para acompanhar o
   andamento e cancelar. Depois disso, a atualização diária segue a sua escolha.
3. **Ajuste o uso do computador** em **⋯ › Uso da máquina**. O padrão é o perfil Econômico, que funciona em
   computadores com 8 GB de memória. A tela sugere o perfil adequado para a sua máquina.
4. **Monte a primeira tabela:** arraste "Ano" para Linhas e veja a quantidade de internações por ano.

Para abrir no navegador em vez da janela, use `tabsus app --navegador` ou, com o serviço ligado,
`http://localhost:8050`. Para abrir na rede de casa: `tabsus web` e, nos outros aparelhos,
`http://IP-do-computador:8050`.

**Não há login.** Use a rede local só em redes de confiança. Para acessar de fora de casa, use uma VPN (como
Tailscale ou WireGuard). Não abra a porta no roteador.

## Como fazer uma tabulação

A tela tem quatro áreas:

- **Linhas** e **Colunas:** as variáveis que dividem a tabela (ano, município, sexo, diagnóstico…).
- **Valores:** o que é contado ou somado. Há **métricas prontas**, como quantidade de AIHs, valor pago, média de
  permanência e taxa de mortalidade. Também dá para somar, tirar média, mediana, mínimo, máximo ou contar valores
  diferentes de qualquer variável numérica.
- **Filtros:** o que entra na conta. Você combina filtros com "todos" (E) ou "qualquer" (OU) e escolhe códigos
  numa lista com busca, procura por texto, compara números e datas ou seleciona os campos vazios.

Acima delas fica o **recorte** (anos e UFs), que vale para a análise inteira. Quanto menor o recorte, menos
arquivos o programa precisa ler.

Outras funções:

- **Consultas automáticas:** as consultas rápidas rodam sozinhas a cada mudança. Se uma consulta for demorar mais
  de uns 8 segundos, o painel avisa quantas linhas vai ler e espera você clicar em **Executar**. Também dá para
  cancelar.
- **Clique num rótulo** (célula, cabeçalho, barra ou área do mapa) para:
  - descer um nível: região › UF › macrorregião › região de saúde › município › estabelecimento; capítulo da CID
    › grupo › categoria › código; grupo de procedimento › subgrupo › forma › procedimento; ano › mês › dia;
  - mostrar só aquele valor ou excluí-lo;
  - ver os registros (até 500), com descrições, e baixar em CSV.
- **Clique num número** para ver os registros daquela célula.
- **Mostrar como:** valor, porcentagem do total, da linha ou da coluna, variação ou diferença em relação à
  coluna anterior (por exemplo, de um ano para o outro).
- **Mapas:** por município (de residência ou do estabelecimento), região ou UF, com 7 faixas de cor. As malhas do
  IBGE são baixadas uma só vez.
- **Fluxos de atendimento** (botão *Fluxos*): mostra quanto cada lugar atende a própria população e para onde os
  pacientes vão. Traz indicadores, mapa com setas entre residência e atendimento, diagrama dos 30 maiores fluxos e
  rankings de polos de atração e de evasão. Funciona por município, região de saúde, macrorregião ou UF.
- **Exportar:** Excel (com números de verdade), CSV (separador `;` e vírgula decimal) e PDF (pela impressão do
  navegador). Todos levam título, fonte, recorte e filtros. A tela mostra até 20 mil linhas, mas o Excel e o CSV
  levam todas. Se o resultado passar do que uma planilha do Excel aceita (1.048.576 linhas ou 16.384 colunas), o
  programa avisa e não gera o arquivo: use o CSV, que não tem limite.
- **Também:** salvar análises em pastas, histórico, desfazer e refazer (Ctrl+Z e Ctrl+Y) e ver a consulta SQL
  gerada. A análise em andamento não se perde se a página for recarregada.
- **Ficha técnica** (menu ⋯): de onde vêm os dados, o que cada registro representa, como cada métrica é
  calculada e de onde vem cada variável. As mesmas fichas estão em [docs/fichas](docs/fichas/README.md).
- **Avisos de atualização** (menu ⋯): avisam quando sai versão nova da Tabela SUS, das tabelas auxiliares do
  DATASUS, do cadastro do CNES ou de outra referência oficial.

### Internações: AIH e itens da AIH juntos

O RD (a AIH) e o SP (os itens da AIH: procedimentos e atos dos profissionais) aparecem juntos como
**Internações**. As métricas da AIH (quantidade de AIHs, valores, permanência, óbitos) são calculadas no RD. As
métricas dos itens (quantidade de procedimentos e de atos, valor dos itens) ficam num grupo próprio e são
calculadas no SP. As duas partes são ligadas pelo ano e UF do arquivo, pelo número da AIH e pela data de saída.

As variáveis da pasta *Item da AIH* (procedimento do item e ocupação do profissional) funcionam assim:

- com métricas da AIH, servem só como filtro: escolhem as internações com algum item que atenda ao filtro, sem
  contar a mesma internação duas vezes;
- com métricas dos itens, valem item a item e podem ir para Linhas e Colunas.

Métricas dos dois grupos não se misturam na mesma tabela. O painel avisa quando isso acontece.

## Perguntas em linguagem natural (assistente de IA)

Escreva a pergunta na barra do topo, como "quais as 10 principais causas de internação de idosos em Sergipe em
2024?". O caminho é este:

1. **O programa escolhe, sem IA, o que enviar:** o conjunto de dados certo, pelas palavras da pergunta, com todas
   as variáveis dele. As categorias pequenas vão com os códigos e os nomes, como especialidade do leito, capítulo
   da CID-10 e caráter da internação. O programa também reconhece as UFs e os anos citados ("em Minas Gerais em
   2025") e avisa o modelo.
2. **O modelo de IA devolve só a "receita" da análise,** num formato estruturado (JSON). Ele nunca escreve SQL.
3. **O programa confere a receita** com o mesmo motor do painel. Corrige sozinho alguns erros comuns de modelos
   pequenos. Se ainda houver erro, pede ao modelo mais uma tentativa, dizendo o que estava errado.
4. **A análise aparece montada na tela,** e você pode mudar o que quiser.
5. **O programa escreve um resumo** do resultado (total, maiores grupos ou começo e fim da série). O botão
   **Comentário da IA** pede ao modelo um comentário, enviando só as 20 primeiras linhas e os totais.

**O que vai para o modelo:** a pergunta, os nomes das variáveis e das categorias e, no comentário, o resultado já resumido.
Registros individuais nunca são enviados. Com um modelo local, nada sai do seu computador.

**Como configurar:** menu **⋯ › Assistente de IA**. Monte uma fila de modelos em ordem de preferência. Se o
primeiro estiver no limite de uso, ocupado ou fora do ar, o assistente passa para o seguinte. Cada item tem
botões para listar os modelos disponíveis e para testar.

| Provedor | O que pede |
|---|---|
| Anthropic (Claude) | chave; usa o SDK oficial (`pip install -e ".[ia]"`) |
| Google Gemini (AI Studio) | chave |
| Google Gemini (Vertex AI) | projeto e região; token do `gcloud auth login` |
| Amazon Bedrock (Amazon Nova e outros) | chave de API do Bedrock e região |
| OpenAI (ChatGPT), Mistral, xAI (Grok), DeepSeek, Groq, OpenRouter, Together, Moonshot (Kimi), MiniMax, Alibaba (Qwen) | chave |
| Ollama e LM Studio (modelo local) | nada: "Procurar modelos locais" encontra os modelos instalados |
| Outro serviço compatível com a API de chat da OpenAI | endereço (e chave, se houver) |

Modelos abertos como Llama, Qwen, Gemma e Granite entram pelos serviços compatíveis ou rodando no Ollama ou no LM
Studio. A fila fica em `assistente.json`, na pasta de configuração, que só o seu usuário consegue ler. As chaves
nunca voltam para a tela. A fila só pode ser mudada no próprio computador onde o programa está instalado.

**Modelo rápido:** marque um modelo pequeno ou barato como "rápido". Ele monta a análise primeiro, e os demais só
entram se a resposta dele não passar na conferência.

**Sem configurar nada (modo manual):** funciona com qualquer chat de IA (Claude, ChatGPT, Gemini e outros).
Copie o pedido que o programa prepara, cole no chat, cole a resposta de volta e clique em "Aplicar análise".

**Modelo no próprio computador:** instale o [Ollama](https://ollama.com) e um modelo. Num computador sem placa
de vídeo dedicada, com 16 GB de memória, o `qwen3:4b` monta cada análise em cerca de 2 minutos (mediana), e
algumas perguntas passam do limite de 3 minutos. Na nossa bateria de 36 perguntas, ele acertou o conjunto e as
variáveis em 24. Para mais acertos, coloque um modelo maior ou de nuvem depois dele na fila.

## Por que foi feito assim

Algumas escolhas deste projeto não são óbvias. Aqui está o motivo de cada uma.

- **Parquet e DuckDB, sem servidor de banco de dados.** A primeira versão usava PostgreSQL. Trocamos por
  arquivos Parquet lidos pelo DuckDB porque ocupam bem menos espaço, são mais rápidos para somar bilhões de
  linhas e não exigem instalar nem manter um servidor. Cada arquivo do DATASUS vira um arquivo Parquet, separado
  por ano e UF. Assim, uma consulta de um ano e uma UF lê só aquele pedaço.
- **Leitura própria dos arquivos DBC.** Os arquivos do DATASUS vêm num formato compactado (DBC) que normalmente
  exige o TabWin. Escrevemos um leitor em Rust que abre esses arquivos direto, sem TabWin e sem Windows.
- **Dados a partir de 2008.** É quando começa a Tabela SUS (SIGTAP) atual e os layouts dos arquivos se
  estabilizam. Antes disso, os códigos de procedimento são outros e os cruzamentos não seriam confiáveis.
- **Tabelas auxiliares reorganizadas.** O TabWin usa centenas de arquivos de conversão (CNV). Aqui, cada assunto
  vira uma tabela só, com as classificações em colunas: o município já traz a região de saúde, a macrorregião, a
  população e os índices. Todo código que aparece nos dados entra na tabela, para nenhum registro sumir num
  cruzamento.
- **Nomes por extenso e fontes oficiais.** Os arquivos do TabWin cortam nomes e trazem informações antigas. Aqui
  os nomes vêm das tabelas oficiais completas, e as informações vêm da fonte original (IBGE, Ministério da
  Saúde, Ministério do Trabalho, IPEA, Fundação Palmares, CONCLA). Uma verificação automática procura nomes
  cortados.
- **RD e SP num só conjunto.** Assim dá para perguntar, por exemplo, quantas internações tiveram um certo
  procedimento, sem contar a mesma internação duas vezes.
- **Atenção Primária sem download pelo programa.** O SIAPS não publica microdados, só um painel com tabelas
  resumidas. O Tabulador SUS não consulta esse painel: ele só lê as tabelas que estiverem na pasta de dados, no
  formato descrito mais abaixo.
- **Sem login.** O programa foi pensado para uso pessoal ou numa rede de confiança, e isso deixa o uso mais
  simples. Para acessar de fora, a recomendação é uma VPN.
- **A IA nunca escreve SQL.** Ela só descreve a análise, e o programa confere tudo antes de rodar. Isso evita
  consultas erradas ou perigosas e permite usar qualquer modelo, inclusive pequenos e locais.
- **Acertar primeiro, economizar depois.** Cada pergunta envia em média uns 20 mil caracteres (cerca de 6 mil
  tokens): o conjunto escolhido inteiro, com os códigos das categorias pequenas. Já mandamos só as 25 variáveis
  "mais ligadas" às palavras da pergunta (uns 6 mil caracteres), mas o modelo errava quando a pergunta usava
  outras palavras. Em "internações por saúde mental", por exemplo, o capítulo da CID-10 ficava de fora, e o modelo
  improvisava com a especialidade do leito. Para não gastar à toa, o programa manda um conjunto só (os demais
  ficam de fora), usa apelidos curtos para as variáveis, reaproveita perguntas repetidas e escreve o resumo sem
  chamar a IA. O Ollama é opcional: sem ele, o assistente funciona com modelos na nuvem ou pelo modo manual.
- **Software livre.** O código é aberto (licença AGPL), para que outras pessoas possam usar, conferir e melhorar.

---

## Referência técnica

Esta parte é para quem vai manter o programa, automatizar tarefas ou entender os detalhes.

### Comandos

| Comando | O que faz |
|---|---|
| `tabsus sync` | Sincronização completa: expurgo, novos, atualizados, removidos e auxiliares |
| `tabsus sync --dry-run` | Mostra o plano (novos/atualizados/ausentes) sem alterar nada |
| `tabsus sync --ufs SP,RJ --anos 2025,2026` | Restringe o escopo |
| `tabsus sync --arquivos RDSP2501.dbc --forcar` | Força a recarga de um arquivo |
| `tabsus sync --tabelas sp [--forcar]` | Só uma das tabelas de dados (`rd`, `sp`); com `--forcar`, recarrega todos os arquivos dela (ex.: após mudar tipos ou campos) |
| `tabsus sync --origem diretorio [--apagar-origem]` | Lê de uma pasta local (`origem.dados`/`origem.auxiliares`) em vez do FTP; opcionalmente apaga cada arquivo assim que ele é carregado |
| `tabsus automatico` | O que o timer executa: sincroniza, regera o catálogo do Tabulador SUS e notifica |
| `tabsus dominios [--forcar]` | (Re)constrói só as tabelas auxiliares |
| `tabsus status` | Arquivos e linhas por tabela, última sincronização |
| `tabsus sql ["consulta"] [-f arquivo.sql] [--csv saida.csv]` | SQL à mão no DuckDB (sem consulta: modo interativo) |
| `tabsus referencias ...` | Atualiza as referências oficiais (ver "Tabelas auxiliares") |
| `tabsus web [metadados\|assistente]` | Painel na rede local; `metadados` refaz o catálogo, `assistente` testa a IA |

### Automação

O timer de usuário `tabsus-sync.timer` dispara todo dia às 14:00 (ou logo após o login, se a máquina
estava desligada nesse horário) e roda `tabsus automatico`, que:

1. não faz nada se a última sincronização completa tiver menos de 20 h (`dados/ultima_sincronizacao`,
   atualizado também por `tabsus sync` manual);
2. roda a sincronização completa (RD e SP, depois as auxiliares) e regera o catálogo do Tabulador SUS;
3. mostra uma notificação com o resultado, por tabela — intervalo de competências **incluídas**, **atualizadas** e
   **eliminadas** (arquivos, UFs e nº de AIH), além de erros.

Outro horário: `systemd/instalar.sh 08:30:00`.

### Escolha dos dados e uso da máquina

No painel, menu **⋯ → Gerenciar dados…** (ou o endereço `http://localhost:8050/#dados`): marque os conjuntos
(internações RD e SP, produção ambulatorial PA, ocupação de leitos), o período (a partir de 2008) e as UFs. O
diálogo mostra o que já está no computador, quanto falta baixar (pela listagem do FTP do DATASUS), quanto espaço
será ocupado ou liberado e o espaço livre no disco. **Gravar e baixar agora** roda `tabsus sync` em segundo plano,
com o andamento na tela e a opção de cancelar; depois, a atualização diária segue a escolha. O SP e a ocupação
seguem o período e as UFs do RD. A escolha fica em `preferencias.json`, na pasta de configuração.

Menu **⋯ → Uso da máquina…** (`#maquina`): perfil de quanto do computador o Tabulador SUS pode usar. O padrão é
o Econômico; o diálogo sugere o perfil que cabe na máquina.

| Perfil | Para | Núcleos | Memória das consultas | Arquivos por vez na carga |
|---|---|---|---|---|
| Econômico (padrão) | 8 GB de RAM | 1 | 2 GB | 1 |
| Moderado | 16 GB, 4 a 6 núcleos | 3 | 5 GB | 2 |
| Intermediário | 24 GB, 8 núcleos | 4 | 8 GB | 3 |
| Avançado | 32 GB, 10 a 12 núcleos | 6 | 12 GB | 4 |
| Estação de trabalho | 64 GB, 16 núcleos ou mais | 10 | 24 GB | 6 |

Há ainda o Personalizado, com os três limites à mão. Os limites valem para todas as conexões do DuckDB (painel,
carga, auxiliares, ocupação); na carga, a memória é dividida entre os arquivos convertidos ao mesmo tempo. As
cargas rodam com prioridade baixa no sistema (`nice` no Linux e no macOS, abaixo do normal no Windows).

### O que o `sync` faz, em ordem

1. **Trava** (arquivo `dados/armazem/.trava`): duas execuções nunca rodam juntas (a segunda sai com código 75).
2. **Expurgo**: o que ficou fora do período ou das UFs escolhidos em "Gerenciar dados" é removido (pastas
   `ano_arquivo=<AAAA>` e `uf_arquivo=<UF>`). Sem escolha gravada, vale a janela `ano atual − anos_anteriores`.
3. **Listagem do FTP** (um `LIST`; horário de Brasília convertido para UTC, inclusive o antigo horário de
   verão) e plano:
   - **novo**: arquivo da janela ainda não carregado → inclusão;
   - **possivelmente atualizado**: tamanho ou data diferem do registrado → baixa e calcula o SHA-256; se o
     conteúdo for o mesmo, só atualiza os metadados (`sem_alteracao`); se mudou, **o Parquet daquele
     arquivo é refeito**;
   - **ausente**: carregado mas sumiu do FTP → o Parquet é apagado, com trava de segurança se a
     listagem vier incompleta (`min_arquivos_listagem`).
4. **Carga paralela, com disco limitado**: cada worker baixa **um** arquivo, converte e apaga o DBC; o disco
   nunca guarda mais que `workers` arquivos. Por arquivo: `tabsus._dbc` (Rust: descomprime o DBC e emite texto já
   tipado, validado e em UTF-8) → DuckDB → Parquet temporário, que substitui o anterior de
   uma vez; só depois o controle é atualizado. Se algo falhar, nada muda e o arquivo é retentado na
   próxima execução. Campo novo no layout (ex.: `FONTE_ORC`, 03/2025) entra no fim do esquema, e os
   Parquet antigos são reescritos com a coluna nula, para que todos tenham o mesmo esquema.
5. **Tabelas auxiliares**: reconstruídas se o `TAB_SIH.zip` mudou, se entraram dados ou se a lógica mudou
   (ver abaixo).

### Tabela de dados `sih.rd`

- **Um Parquet por arquivo do DATASUS**, em `fatos/rd/ano_arquivo=<AAAA>/uf_arquivo=<UF>/RDUFAAMM.parquet`
  (297 pastas para 11 anos × 27 UFs). Consultas com filtro de ano/UF abrem só os arquivos necessários.
- **Campos não importados** (`tabela.campos_excluidos`, 50 dos 114 do DBF): sem uso analítico
  (`remessa`, `nasc`, `cgc_hosp`, `cnpj_mant`, `uf_zi`, `espec`, `marca_uti`, `gestor_*`, `aud_just`...) ou
  sempre vazios/zerados na disseminação (`val_sadt`, `uti_mes_in`, `rubrica`, `diag_secun`...). Para voltar
  a importar um campo, tire-o da lista e rode `tabsus sync --tabelas rd --forcar`.
- **Colunas técnicas**: `arquivo_id` (→ `arquivo` do controle), `ano_arquivo` e `uf_arquivo` (do caminho).
  **Calculadas na leitura** (não ocupam disco): `competencia` e `idade_anos`.
- **Tipos** (definidos a partir do perfil dos 134 mi de AIH 2016-2026):
  - códigos numéricos de largura fixa (`tabela.campos_numericos`: `munic_res`, `proc_rea`, `n_aih`,
    `cnes`, `cep`, `sexo`, `raca_cor`...) → `smallint`/`integer`/`bigint` pelo nº de
    dígitos (`proc_rea`/`proc_solic` → `integer`, ajuste em `tabela.tipos`); zeros à esquerda:
    `lpad(proc_rea::text, 10, '0')`;
  - datas → `date`; valores → `decimal` com as casas do DBF; indicador 0/1 (`morte`) → `boolean`;
  - CID-10, CBO e etnia → `text` (há letras); `"0000"` em CID = não preenchido → `NULL`.
  - Vazio vira `NULL`. Valor que não cabe no tipo vira `NULL` e é contado em
    `detalhes.valores_invalidos` do evento da carga.
- Textos em UTF-8 (os DBF do DATASUS são CP850). Comentário descritivo em todas as colunas
  (`duckdb_columns()`); dicionário na tabela `campo` do controle.

### Tabela de dados `sih.sp`

Itens de cada AIH (~1,8 bilhão de linhas em 2016–2026, 7,7 GB). Só ficam os campos do item; os da
internação (repetidos em todas as linhas do arquivo SP e idênticos aos do RD) vêm da junção
`sp JOIN rd USING (ano_arquivo, uf_arquivo, n_aih, dt_saida)` — chave única no RD.

- **Campos importados** (`conjuntos.sp.tabela.campos_incluidos`): `SP_NAIH` → `n_aih`, `SP_DTSAIDA` →
  `dt_saida`, `SP_ATOPROF`, `IN_TP_VAL`, `SP_QTD_ATO`, `SP_QT_PROC`, `SP_VALATO`, `SP_FINANC`, `SP_CO_FAEC`,
  `SP_PF_CBO`. Não importados: os que repetem o RD (`SP_GESTOR`, `SP_UF`, `SP_AA`, `SP_MM`, `SP_CNES`,
  `SP_PROCREA`, `SP_DTINTER`, `SP_M_HOSP`, `SP_M_PAC`, `SP_DES_HOS`, `SP_DES_PAC`, `SP_CIDPRI`,
  `SP_COMPLEX`, `FONTE_ORC`, `SP_U_AIH`, `SEQUENCIA`, `REMESSA`), os sempre vazios (`SP_NUM_PR`, `SP_TIPO`,
  `SP_TP_ATO`, `SP_CIDSEC`) e, por decisão de uso, `SERV_CLA`, `SP_PTSP`, `SP_PF_DOC`, `SP_CPFCGC`,
  `SP_PJ_DOC` e `SP_NF`.
- `SP_VALATO` é guardado em centavos (`sp_valato_cent integer`; em R$: `sp_valato_cent / 100.0`) e
  `SP_CO_FAEC` vazio vira `0`.
- Mesma organização do RD (`fatos/sp/ano_arquivo=<AAAA>/uf_arquivo=<UF>/SPUFAAMM.parquet`).
- Domínios: `sp_atoprof_procedimentos`, `sp_financ_financiamentos`, `sp_co_faec_subtipos` (cópias dos
  domínios do RD), `in_tp_val_tipos` (componente SH/SP e origem SUS/complemento) e `sp_pf_cbo_ocupacoes`
  (CBO com grande grupo, família, categoria e `medico`).

### Tabela de dados `sia.pa`

Produção ambulatorial do SIA/SUS (~5,5 bilhões de linhas em 2016–2026, 41 GB): boletins de produção
ambulatorial (BPA consolidado e individualizado), autorizações de procedimento ambulatorial (APAC) e
registros das ações ambulatoriais de saúde (RAAS). Cada linha é a produção de um procedimento: a
medida é a **quantidade aprovada** (`pa_qtdapr`), não o número de linhas.

- **Campos importados** (37 dos 62; `conjuntos.pa.tabela.campos_incluidos`, escolhidos um a um):
  estabelecimento, gestão, município, natureza jurídica, meses de processamento e de atendimento,
  procedimento, financiamento (tipo, subtipo, fonte), complexidade, instrumento, número da autorização,
  caráter de atendimento, CBO, motivo de saída e indicadores da APAC, CIDs, idade, sexo, raça/cor,
  etnia, município de residência, residência em outra UF/município, quantidades e valores. Fora:
  documentos e identificadores de pessoas (CNPJ/CPF, CNS do profissional) e campos de controle interno.
- Valores em centavos (`pa_valpro_cent`, `pa_valapr_cent`, `pa_vl_cf_cent`, `pa_vl_cl_cent`).
- Colunas calculadas na leitura: `processamento` e `competencia` (meses de processamento e de
  atendimento), `idade_anos` e `pa_financ_subtipo` (tipo × 10000 + subtipo, como no `TP_FINAN.CNV`).
- Arquivos grandes vêm em partes (`PASP2501a.dbc`, `PASP2501b.dbc`...): cada parte vira um Parquet em
  `fatos/pa/ano_arquivo=<AAAA>/uf_arquivo=<UF>/`; o ano é o de processamento.
- Domínios: os do SIH (municípios, estabelecimentos, procedimentos, CID-10, CBO, natureza jurídica,
  etnia, financiamento) por visões `pa_<coluna>_<assunto>`, e os próprios do SIA
  (`pa_nivcpl_complexidades`, `pa_docorig_instrumentos`, `pa_catend_carater`, `pa_motsai_motivos`,
  `pa_sexo_sexos`, `pa_racacor_racas`, `pa_ufdif_residencia`, `pa_mndif_residencia`) a partir do TAB_SIA.

### Estabelecimentos (base completa do CNES)

`sih_aux.cnes_estabelecimentos` vem da base completa do CNES publicada ao fim de cada competência
(`ftp.datasus.gov.br/cnes/BASE_DE_DADOS_CNES_AAAAMM.ZIP`, a mesma da página de downloads de
estabelecimentos.saude.gov.br), na competência mais recente, inclusive desativados: atributos
escolhidos, mantenedora, documento do proprietário, subtipo e leitos existentes e SUS por grupo. Só as
tabelas usadas são lidas de dentro do ZIP (cerca de 96 MB por mês), e só quando sai competência nova.
Estabelecimento presente nos dados e ausente da base atual: base completa da competência do último
registro dele nos dados; se não estiver lá, arquivos do CNES do TabWin (ST e LT) da mesma competência
(da anterior, se a base daquela competência estiver danificada no FTP) e o cadastro do TabWin
(`CADGERBR`, que guarda os excluídos). O controle registra a origem de cada um (`cnes_procurado`).

### Ocupação de leitos SUS: `sih.ocupacao`

Tabela agregada por estabelecimento × modalidade do leito × mês, refeita na sincronização diária para os anos
cujo RD, SP ou leitos do CNES mudaram (`tabsus ocupacao` faz o mesmo à mão; `--forcar` refaz tudo). Código em
`tabsus/ocupacao.py`.

- **Leitos:** arquivos mensais do CNES do TabWin (`/dissemin/publicos/CNES/200508_/Dados/LT`, `LTUFAAMM.dbc`),
  guardados em `fatos/cnes_leitos/` (leitos existentes e SUS por estabelecimento e tipo de leito). As
  modalidades (domínio `sih_aux.ocupacao_modalidades`) partem dos grupos de leitos do cadastro do CNES, com duas
  mudanças pedidas em 2026-12-06: queimado pediátrico (CNES 89 e 91, especialidades 89 e 91) vai para a
  pediatria, e o suporte ventilatório pulmonar (covid-19) é modalidade própria (CNES 96; diárias 08.02.01.031-8
  e 08.02.01.032-6).
- **Pacientes-dia:** UTI, cuidados intermediários e unidade coronariana pelas diárias do SP (grupo 08.02.01,
  `sp_qt_proc`: cada diária tem uma linha por tipo de valor e só a primeira traz a quantidade); demais leitos
  pelos dias de permanência da AIH (mínimo 1) menos esses dias, na modalidade da especialidade do leito
  (`rd.espec`, de volta ao RD em 2026-12-04).
- **Taxa de ocupação** = pacientes-dia ÷ leitos-dia × 100, soma ÷ soma no recorte (SUS ou existentes), só nos
  leitos de internação; o hospital-dia (leito de observação, Portaria SAS/MS 312/2002) tem taxa própria.
- **Especialidade 17** (2020–2022, sem descrição no `LEITOS.CNV`): UTI em hospital de campanha da covid-19, com
  diárias 08.02.01.029-6 e 08.02.01.030-0; vai para UTI adulto.
- **Leitos SUS / existentes no CNES:** quantidade cadastrada na modalidade (num mês, a do mês; em vários meses, a
  média mensal).
- **De-para** (`sih_aux.ocupacao_tipos_leito`): cada tipo de leito do CNES (CODLEITO, nomes do `Esp_leit.CNV` do
  TAB_CNES), a modalidade e de onde vêm os pacientes-dia no SIH (diárias SIGTAP do SP ou especialidades do leito
  do RD). Estabelecimento e Local têm as mesmas variáveis do RD; natureza jurídica e gestão vêm do cadastro do
  CNES (a gestão dupla fica sem informação).
- **Ressalvas:** a AIH entra no mês de processamento (a taxa anual é mais estável); só conta o que foi cobrado
  do SUS; cuidados intermediários adulto não têm diária cobrada no SIH (taxa 0).

### Atenção Primária (SIAPS): tabelas `aps.*`

O SIAPS (Ministério da Saúde) não publica microdados, só o painel público "Práticas assistenciais"
(siaps.saude.gov.br/publico/praticas-assistenciais), com tabelas resumidas por município e competência. O Tabulador
SUS **não baixa** essas tabelas. Quando os arquivos estão na pasta de dados, cada tabela vira um conjunto do painel
(`tabsus/aps.py`):

```
dados/armazem/fatos/aps_<tabela>/ano_arquivo=AAAA/AAAAMM.parquet
```

Cada arquivo tem `competencia` (DATE, 1º dia do mês), as colunas da tabela e `quantidade` (BIGINT). Só medidas
de quantidade (atendimentos, procedimentos, visitas, atividades); as de pessoas únicas não se somam entre meses e
municípios.

| Tabela | Colunas (além de competência e quantidade) |
|---|---|
| `ai_diagnostico` | `municipio`, `diagnostico` (`CID10:E100`, `CIAP2:K86`), `faixa_etaria` (1 a 12; 99 = sem informação), `sexo` (M, F, I) |
| `od_faixa_sexo` | `municipio`, `faixa_etaria`, `sexo` |
| `pr_procedimento` | `municipio`, `procedimento` (código SIGTAP), `faixa_etaria`, `sexo` (sem faixa ou sem sexo: 99 e I) |
| `vd_desfecho` | `municipio`, `desfecho_visita`, `faixa_etaria`, `sexo` |
| `ac_tipo` | `municipio`, `tipo_atividade` (1 a 7, os tipos da ficha de atividade coletiva) |

`municipio` é o código IBGE de 6 dígitos. Prefixos: `ai` atendimentos individuais, `od` odontológicos, `pr`
procedimentos, `vd` visitas domiciliares, `ac` atividades coletivas. Faixas etárias são as 12 da fonte (não há
idade em anos). Um atendimento com vários problemas conta em cada código; o painel do SIAPS, ao filtrar um capítulo
inteiro, soma também os códigos equivalentes da outra classificação (CID ↔ CIAP), o que aqui não se faz. Se existir,
`dados/armazem/siaps/catalogos.json` (catálogo do SIAPS) completa os nomes dos diagnósticos CIAP2 e das categorias
profissionais. Depois de acrescentar arquivos, refaça o catálogo do painel (`tabsus web metadados`).

Domínios em `sih_aux`: `aps_diagnosticos` (CID-10 com as descrições oficiais revisadas; CIAP2 do catálogo do SIAPS,
por extenso), `aps_faixas_etarias`, `aps_nacionalidades`, `aps_categorias_profissionais`, `aps_tipos_equipe`,
`aps_motivos_visita`, `aps_desfechos_visita`, `aps_tipos_atividade`; compartilhados: municípios, sexo, raça/cor, UF e SIGTAP.

### Tabelas auxiliares `sih_aux`

Não são cópias dos CNV/DBF do TabWin: cada domínio vira **uma** tabela `<coluna>_<assunto>` com chave
`codigo` **no mesmo tipo da coluna do RD**, e as classificações viram colunas. Colunas que compartilham
domínio ganham views com o nome da regra (`munic_mov_municipios`, `diagsec3_cid10`,
`proc_solic_procedimentos`...). Todo código presente nos dados entra na auxiliar (com descrição NULL quando
o DATASUS não o documenta), então `JOIN` simples não perde linhas. Exemplos:

| Tabela | O que reúne |
|---|---|
| `munic_res_municipios` | regionalização do Ministério da Saúde; IBGE (regiões metropolitanas, Amazônia Legal, Semiárido, Pantanal, fronteira, quilombos, indígenas, favelas, população 2022); Fundação Palmares; faixas de IVS e IDHM (IPEA) |
| `cnes_estabelecimentos` | TCNESBR + 27 TCNES<UF>; `tipo_hospital` (HU do MEC gerido pela EBSERH, HU do MEC, Hospital Federal) de HUF_MEC + HUF_FILIAL + HOSFEDRJ |
| `proc_rea_procedimentos` | Tabela SUS (SIGTAP) desde 01/2008: grupo, subgrupo, forma de organização, complexidade, financiamento, valores (serviço hospitalar, ambulatorial e profissional), situação e competência de exclusão |
| `diag_princ_cid10` | CID-10 com nomes oficiais completos: categoria, grupo, capítulo, agravos de notificação e ICSAP |
| `idade_anos_faixas` | faixas da pirâmide etária do IBGE como intervalos de `idade_anos` |

**Nomes por extenso:** nenhuma descrição abreviada ou cortada.
- **CID-10, SIGTAP e CBO:** vêm das tabelas oficiais completas, em `referencias/`.
- **O que não tem fonte completa** (regiões metropolitanas, hospitais universitários, tabelas pequenas
  do TabWin): vem de um dicionário revisado em `tabsus/expansoes.py`.
- **Verificação:** `python tests/validar_textos.py` procura sobras.

**Referências oficiais, em duas camadas:** a cópia que acompanha o programa (`referencias/` no código,
versionada) e as atualizações baixadas depois (`dados/referencias/`), que têm prioridade. A construção das
auxiliares só lê esses CSVs e não depende de internet. Fonte e data de cada um estão em `fontes.json`.
`tabsus referencias atualizar --embutidas` grava na cópia do código (para publicar uma nova versão).

**Tabela SUS (SIGTAP):** lida do FTP do DATASUS (`TabelaUnificada_AAAAMM`, a versão mais recente de cada
competência), desde 01/2008, de forma incremental: a sincronização diária só lê as competências novas.
Fica um registro por procedimento, com os atributos (nome, complexidade, financiamento, valores) da
competência mais recente em que ele aparece. Procedimento que some da tabela recebe a competência da
exclusão (`excluido_em`), para comparação histórica; se voltar, a marcação sai. `tabsus referencias
atualizar --itens sigtap` faz o mesmo à mão; com a função `referencias.sigtap(forcar=True)`, relê tudo.

```bash
tabsus referencias atualizar               # CID-10, SIGTAP, IBGE (quilombolas, indígenas, favelas, fronteira, Amazônia Legal,
                                          # Semiárido, regiões metropolitanas, Pantanal), Palmares
tabsus referencias ivs ~/Downloads/basecompletamunicipal.zip  # IVS e IDHM do Atlas do IPEA (download manual)
tabsus referencias regionalizacao ARQUIVO.xlsx  # "Exportar Dados XLSX" do painel Regionalização no SUS (Ministério da Saúde)
tabsus dominios --forcar                   # aplica nas auxiliares
```

Construção: os domínios são montados num DuckDB em memória e gravados em `auxiliares.novo/`, que
substitui `auxiliares/` de uma vez. Os códigos presentes nos dados são lidos dos Parquet (todo código
dos fatos entra na auxiliar).

**Complementos externos** (`tabsus/complementos.py`, `carga.consultar_apis`): CIDs incluídos pela OMS depois
da tabela do TabWin (U09, U10, A97, N18.3...) recebem descrição curada (`fonte_descricao`); CNES sem
nome no TAB_SIH são consultados uma única vez na API pública do CNES (`apidadosabertos.saude.gov.br`) e
guardados na tabela `consulta_externa` do controle. O nome do DATASUS sempre tem prioridade;
`fonte_nome` indica a origem.

### Armazém (`dados/armazem`) e controle

| Caminho | Conteúdo |
|---|---|
| `fatos/<tabela>/ano_arquivo=<AAAA>/uf_arquivo=<UF>/<NOME>.parquet` | Um Parquet por DBC (zstd nível 9). Todas as colunas da tabela `campo`, na mesma ordem; `ano_arquivo` e `uf_arquivo` vêm do caminho |
| `auxiliares/<tabela>.parquet` | Uma tabela auxiliar (domínio) por arquivo; as "views" (ex.: `munic_mov_municipios`) são cópias da tabela de origem |
| `auxiliares/dicionario.json` | Estrutura das auxiliares: colunas, tipos, comentários, chave primária, tabela de origem das views, pacote TAB_SIH usado |
| `controle.sqlite` | Controle da importação (tabelas abaixo) |

O controle fica em SQLite (não no DuckDB) porque o BI e o `tabsus sql` leem enquanto a sincronização
grava. No `tabsus sql`, uma cópia dele aparece no esquema `sih_ctl`.

| Tabela | Conteúdo |
|---|---|
| `arquivo` | Um registro por `.dbc`: situação (`pendente/carregado/erro/removido/expurgado`), tamanho/data no FTP, SHA-256, linhas, nº de versões, datas, último erro |
| `evento` | Histórico por arquivo: `inclusao`, `atualizacao`, `sem_alteracao`, `remocao`, `expurgo`, `erro`, `uniformizacao`, `auxiliares` |
| `execucao` | Cada execução do sincronizador, parâmetros e resumo (JSON) |
| `campo` | Dicionário das colunas do RD e do SP (ordem no Parquet, campo do DBF, tipo/tamanho/posição, tipo, descrição) |
| `pacote_auxiliar` | Hash do `TAB_SIH` (e versão da lógica) usado nas auxiliares |
| `consulta_externa` | Cache das consultas a APIs públicas (não é recriado) |

```sql
-- tabsus sql
SELECT * FROM sih_ctl.vw_eventos LIMIT 20;                       -- o que aconteceu por último
SELECT * FROM sih_ctl.arquivo WHERE erro IS NOT NULL;            -- arquivos com problema
SELECT nome, versao, ultima_carga FROM sih_ctl.arquivo WHERE versao > 1 ORDER BY ultima_carga DESC;  -- reprocessados pelo DATASUS
```


### Painel: como funciona por dentro

```bash
pip install -e ".[web]"            # dependências (FastAPI, uvicorn, openpyxl)
systemd/instalar-web.sh            # serviço de usuário na porta 8050 (sobe com a sessão)
tabsus web                         # ou: servidor em primeiro plano
tabsus web metadados               # redescobre variáveis e confere as ligações (a carga diária já faz)
python tests/validar_bi.py         # conferência: motor × SQL escrito à mão (25 casos)
python tests/validar_exportacao.py # exportação completa × a da tela (precisa do Node)
python tests/validar_assistente.py # bateria de 30 perguntas do assistente (--modelo: testa um modelo de verdade)
```

**Manutenção:**
- **Coluna nova no layout do DATASUS:** aparece sozinha em "Outros" depois de `tabsus web metadados`
  (ou do sync diário). Para dar rótulo e pasta, edite `tabsus/bi/modelo.toml`.
- **Nova tabela auxiliar:** basta o comentário da coluna dizer "Ver sih_aux.tabela"; a ligação é
  validada antes do uso.
- **Hierarquias, métricas prontas e mapas:** também ficam no `modelo.toml`.
- **Depois de mudar o código ou o modelo:** `systemctl --user restart tabsus-web`.
- **Logs:** `journalctl --user -u tabsus-web -f`.

Como funciona:

- **Banco de leitura:** cada processo abre um DuckDB em memória. `sih.rd` e `sih.sp` são views
  sobre os Parquet do armazém (arquivos novos da sincronização entram na consulta seguinte), e
  `sih_aux.*` são carregadas dos Parquet de `auxiliares/` (poucos MB). Nada é gravado nos dados.
  Análises, histórico e classificações ficam em `dados/bi.sqlite`. Opcional, em `dados/bi.toml`:
  `[duckdb]` com `threads` (padrão 6) e `memoria` (padrão "4GB"; acima disso usa `dados/tmp/duckdb`).
- **Variáveis descobertas do armazém:** colunas, tipos e comentários dos fatos (tabela `campo` do
  controle) e das auxiliares (`dicionario.json`). A ligação com cada auxiliar vem do comentário da
  coluna ("Ver sih_aux.x") e só é usada depois de validada: tipos compatíveis, chave única e
  cobertura numa amostra do último ano (menu ⋯ → Diagnóstico). Os atributos das auxiliares viram
  variáveis próprias, como Município de residência › Região de saúde.
- **Modelo semântico:** `tabsus/bi/modelo.toml` dá rótulos, pastas, a ligação SP → RD, as faixas
  etárias, as métricas prontas e as regras de classificação. Coluna nova aparece sozinha em "Outros".
  A classificação de qualquer variável pode ser corrigida na interface (⋯ → Classificar como).
- **Sem contagem dupla:** no SP, as variáveis do RD entram como dimensão (cada item tem uma AIH), mas
  soma e média só valem para colunas do próprio fato. No RD, as colunas do SP só podem ser filtro
  ("internações com algum item que…", via EXISTS).
- **Totais corretos:** os totais vêm de GROUPING SETS, então estão certos também para contagem
  distinta e mediana.
- **Segurança das consultas:** os valores vão sempre como parâmetros vinculados, e os identificadores
  só vêm do catálogo.

**Detalhes do assistente:**

- O início do pedido (as instruções) é sempre igual. O Claude guarda essa parte no cache de prompt; Gemini e
  OpenAI fazem isso sozinhos; o Ollama mantém o modelo carregado por 5 minutos.
- A resposta tem formato obrigatório. No Ollama, o esquema JSON lista só os apelidos e as métricas enviados, com
  todos os campos em ordem fixa (a explicação vem primeiro). Nos demais provedores, a resposta é JSON e tem limite
  de tamanho.
- No Ollama, o pedido vai pela API própria, sem o modo de raciocínio (do qwen3 e parecidos), com janela de
  contexto em degraus fixos (8, 16 ou 32 mil tokens, conforme o tamanho do pedido; o das internações usa 16 mil).
  Mudar a janela a cada pedido obrigaria o Ollama a recarregar o modelo.
- Correções feitas pelo programa, sem nova chamada: categoria colocada em "valores" vai para as linhas;
  agrupamento de data aplicado a uma variável que não é data é descartado; nomes de categorias nos filtros viram
  códigos; UF e anos citados na pergunta completam o recorte, se o modelo os esquecer; filtro de município pelo
  código da UF ("começa com 31") vira o recorte da UF.
- Pergunta repetida (mesmas palavras e mesmo catálogo) reaproveita a análise. Os números são sempre recalculados.
- Código: `tabsus/bi/contexto.py` (escolha do conjunto, códigos das categorias, UFs e anos citados, apelidos,
  esquema), `assistente.py`
  (instruções, conferência, resumo) e `provedores.py` (chamadas a cada provedor).

### Estrutura do projeto

```
tabsus/        cli, ingestao (sincronização FTP → Parquet), armazem (layout e controle SQLite),
              auxiliares + dominios + complementos (tabelas auxiliares), schema (regras de tipos),
              cnv, dbf, fonte (FTP/diretório), config, comentarios, textenc, referencias, expansoes,
              automacao (timer), avisos (avisos de atualização)
tabsus/bi/     Tabulador SUS (web): conexao (DuckDB sobre o armazém), sql (composição segura de SQL),
              metadados (descoberta/validação), motor (spec → SQL), app (API), exportacao (CSV e Excel
              completos), fichas (fichas técnicas),
              assistente + contexto + provedores (perguntas em linguagem natural), armazenamento
              (SQLite), modelo.toml (modelo semântico), static/ (interface; vendor: SortableJS, ECharts)
rust/         leitura de DBC/DBF (módulo tabsus._dbc, PyO3); tools/compilar_rust.sh compila
systemd/      serviço + timer de usuário e instaladores (Fedora)
instaladores/ instalador do Windows (Inno Setup); .github/workflows/instaladores.yml gera os pacotes
docs/fichas/  fichas técnicas dos conjuntos (geradas por tabsus web fichas)
tests/        validar_bi.py (motor × SQL à mão), validar_exportacao.py, validar_textos.py, validar_assistente.py (bateria de perguntas)
GUIA_PESQUISAS.md   guia de consulta (lógica de cruzamento, receitas)
referencias/  referências oficiais (CID-10, SIGTAP, IBGE, Palmares, IPEA) em CSV + fontes.json
```

## Licença

Tabulador SUS é software livre. Você pode usar, estudar, alterar e redistribuir nos termos da
[GNU Affero General Public License, versão 3 ou posterior](LICENSE) (AGPL-3.0-or-later). Quem distribuir uma versão
alterada, ou oferecê-la a outras pessoas pela rede, precisa disponibilizar o código-fonte dessa versão sob a mesma
licença. Componentes de terceiros: [TERCEIROS.md](TERCEIROS.md).
