// SPDX-License-Identifier: AGPL-3.0-or-later
// Tabulador SUS — interface de exploração (arrastar e soltar).
// O navegador só monta a especificação (ids de variáveis + valores); o servidor gera o SQL.

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
function E(tag, attrs = {}, ...filhos) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k === 'dataset') Object.assign(el.dataset, v);
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'html') el.innerHTML = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const f of filhos.flat()) if (f !== null && f !== undefined && f !== false) el.append(f.nodeType ? f : String(f));
  return el;
}

// ------------------------------------------------------------------ formatação
const NF0 = new Intl.NumberFormat('pt-BR', {maximumFractionDigits: 0});
const NF2 = new Intl.NumberFormat('pt-BR', {minimumFractionDigits: 2, maximumFractionDigits: 2});
const NF1 = new Intl.NumberFormat('pt-BR', {minimumFractionDigits: 1, maximumFractionDigits: 1});
const MESES = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez'];
const DIAS = ['', 'segunda', 'terça', 'quarta', 'quinta', 'sexta', 'sábado', 'domingo'];
const NOMES_AGREG = {soma: 'Soma', media: 'Média', mediana: 'Mediana', minimo: 'Mínimo', maximo: 'Máximo', contagem_distinta: 'Contagem distinta'};
const GRAOS = {mes: 'Mês/ano', ano: 'Ano', trimestre: 'Trimestre', mes_do_ano: 'Mês do ano', dia: 'Dia', dia_semana: 'Dia da semana',
               inteiro: 'Parte inteira', exato: 'Valor exato'};
const NF4 = new Intl.NumberFormat('pt-BR', {maximumFractionDigits: 4});
const MOSTRAR = {valor: 'Valor', pct_total: '% do total', pct_linha: '% da linha', pct_coluna: '% da coluna',
                 var_ant: 'Variação % vs. anterior', dif_ant: 'Diferença vs. anterior'};
const PERCENTUAIS = new Set(['pct_total', 'pct_linha', 'pct_coluna']);
const NFC = new Intl.NumberFormat('pt-BR', {notation: 'compact', maximumFractionDigits: 1});
const MARCADORES = {categorica: 'Aa', geografica: 'Geo', numerica: '#', metrica: 'Σ', data: 'D', temporal: 'T', texto: 'Tx', identificador: 'ID'};
const ehTaxa = (m) => /\(%\)\s*$/.test(m?.rotulo || '');
const fmtData = (s) => { if (!s) return ''; const [a, m, d] = s.slice(0, 10).split('-'); return `${d}/${m}/${a}`; };

function fmtNumero(v, formato) {
  if (v === null || v === undefined) return '';
  if (formato === 'data') return fmtData(v);
  if (formato === 'inteiro') return NF0.format(v);
  if (formato === 'pct') return NF1.format(v) + '%';
  if (formato === 'taxa') return NF1.format(v);          // métricas "(%)": uma casa decimal, o "%" já está no nome
  if (formato === 'compacto') return NFC.format(v);   // eixos de gráfico (1,2 mi)
  return NF2.format(v);
}

// ------------------------------------------------------------------ API
async function api(url, opts = {}) {
  const o = {...opts, headers: {'Content-Type': 'application/json', ...(opts.headers || {})}};
  if (o.body && typeof o.body !== 'string') o.body = JSON.stringify(o.body);
  const r = await fetch(url, o);
  let dados = null;
  try { dados = await r.json(); } catch { /* sem corpo */ }
  if (!r.ok) { const e = new Error(dados?.erro || `erro ${r.status}`); e.status = r.status; e.dados = dados; throw e; }
  return dados;
}

function toast(msg, ms = 3200) {
  const t = $('#toast'); t.textContent = msg; t.classList.add('vis');
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.remove('vis'), ms);
}

// ------------------------------------------------------------------ estado
const VAGA = Math.random().toString(36).slice(2);
let CAT = null, VARS = new Map(), FATO = null;
let ATUALIZACOES = {};
let SISTEMA = {};   // por fato: {em: última carga (ISO), ate: última competência (AAAA-MM-01)}

// "atualizado em 03/12/2026 · dados até 10/2026" do fato escolhido
function textoAtualizacao(fid = FATO?.id) {
  const a = ATUALIZACOES[fid];
  if (!a || !a.em) return '';
  const em = new Date(a.em).toLocaleDateString('pt-BR');
  const ate = a.ate ? `${a.ate.slice(5, 7)}/${a.ate.slice(0, 4)}` : '';
  return `Atualizado em ${em}${ate ? ` · dados até ${ate}` : ''}`;
}
function renderAtualizacao() {
  const el = $('#atualizacao');
  if (!el) return;
  const a = ATUALIZACOES[FATO?.id];
  el.textContent = textoAtualizacao();
  el.title = a?.em ? `Última carga de dados deste conjunto: ${new Date(a.em).toLocaleString('pt-BR')}` : '';
}
let st = novoEstado();
let ultimo = null;           // última resposta
let pagina = 0;
const POR_PAGINA = 200;
const hist = {pilha: [], pos: -1};

function novoEstado(fato) {
  return {fato: fato || null, linhas: [], colunas: [], valores: [], filtros: {op: 'e', itens: []},
          recorte: {de: null, ate: null, ufs: []}, ordem: null, analise: null, visual: 'tabela', grafico_metrica: 0,
          fluxo_vista: 'mapa', fluxo_n: 300};
}

function snapshot() { return JSON.stringify({...st, analise: undefined}); }

// consultar = false: mudança só de apresentação (visual, "mostrar como"), sem nova consulta
function confirmar(mudou = true, consultar = true) {
  if (mudou) {
    const s = snapshot();
    if (hist.pilha[hist.pos] !== s) {
      hist.pilha = hist.pilha.slice(0, hist.pos + 1); hist.pilha.push(s);
      if (hist.pilha.length > 200) hist.pilha.shift();
      hist.pos = hist.pilha.length - 1;
    }
  }
  renderZonas(); renderRecorte(); atualizarBotoes();
  lembrar();
  if (consultar) agendar();
}

// última análise em andamento, só neste navegador (conveniência: sobrevive a recarregar a página)
function lembrar() { try { localStorage.setItem('tabsus.estado', JSON.stringify({...st, filtros: {...st.filtros, itens: st.filtros.itens.filter(f => !f._novo)}})); } catch { /* sem armazenamento */ } }
function lembrado() { try { return JSON.parse(localStorage.getItem('tabsus.estado') || 'null'); } catch { return null; } }

function restaurar(s) {
  const a = st.analise; st = {...novoEstado(), ...JSON.parse(s), analise: a};
  if (st.fato !== FATO?.id) escolherFato(st.fato, false);
  renderZonas(); renderRecorte(); atualizarBotoes(); agendar();
  if (ultimo) renderResultado();
}
function desfazer() { if (hist.pos > 0) restaurar(hist.pilha[--hist.pos]); }
function refazer() { if (hist.pos < hist.pilha.length - 1) restaurar(hist.pilha[++hist.pos]); }
function atualizarBotoes() {
  $('#bt-desfazer').disabled = hist.pos <= 0;
  $('#bt-refazer').disabled = hist.pos >= hist.pilha.length - 1;
  $('#nome-analise').textContent = st.analise ? `${st.analise.pasta ? st.analise.pasta + ' / ' : ''}${st.analise.nome}` : '';
}

// ------------------------------------------------------------------ catálogo e painel
const SISTEMAS = {SIH: 'Internações hospitalares (SIH)', SIA: 'Produção ambulatorial (SIA)', SIAPS: 'Atenção Primária (SIAPS)'};
async function carregarCatalogo() {
  CAT = await api('/api/catalogo');
  const sel = $('#sel-fato'); sel.innerHTML = '';
  const grupos = new Map();
  for (const f of CAT.fatos) {
    if (f.no_seletor === false) continue;   // SP: dentro de "Internações" (métricas dos itens da AIH)
    const g = SISTEMAS[f.sistema] || f.sistema;
    if (!grupos.has(g)) { grupos.set(g, E('optgroup', {label: g})); sel.append(grupos.get(g)); }
    grupos.get(g).append(E('option', {value: f.id, title: f.rotulo}, f.rotulo_curto || f.rotulo));
  }
  const salvo = (() => { try { return localStorage.getItem('tabsus.fato'); } catch { return null; } })();
  const visivel = id => CAT.fatos.some(f => f.id === id && f.no_seletor !== false);
  escolherFato(st.fato || (visivel(salvo) ? salvo : CAT.fatos.find(f => f.no_seletor !== false).id), false);
}

// valor mostrado quando nada foi escolhido: a métrica padrão do fato (PA: quantidade aprovada) ou registros
function valoresPadrao() {
  return FATO && FATO.valor_padrao ? [{tipo: 'metrica', id: FATO.valor_padrao}] : [{tipo: 'registros'}];
}

// análise em andamento de cada tabela de dados (nesta sessão): trocar de tabela e voltar não perde o trabalho
const porFato = new Map();
function escolherFato(fid, registrar = true) {
  FATO = CAT.fatos.find(f => f.id === fid) || CAT.fatos[0];
  VARS = new Map(FATO.vars.map(v => [v.id, v]));
  $('#sel-fato').value = FATO.id;
  renderAtualizacao();
  try { localStorage.setItem('tabsus.fato', FATO.id); } catch { /* sem armazenamento */ }
  if (st.fato !== FATO.id) {
    if (st.fato) porFato.set(st.fato, JSON.parse(snapshot()));
    const recorte = st.recorte, guardado = porFato.get(FATO.id);
    st = guardado ? {...novoEstado(FATO.id), ...guardado, recorte, analise: null} : {...novoEstado(FATO.id), recorte, analise: null};
    if (!guardado) st.valores = valoresPadrao();
  }
  if (!st.recorte.de) definirRecortePadrao();
  renderPainel();
  if (registrar) confirmar(); else { renderZonas(); renderRecorte(); }
}

// anos e UFs do recorte vêm do catálogo (limites das partições e domínio), sem consultar o banco
const anosDisponiveis = () => FATO?.recorte?.ano?.valores || [];
const ufsDisponiveis = () => FATO?.recorte?.uf?.valores || [];
function definirRecortePadrao() {
  const anos = anosDisponiveis();
  if (!anos.length || st.recorte.de) return;
  const ano = anos.length > 1 ? anos[anos.length - 2] : anos[0];   // último ano completo
  st.recorte.de = ano; st.recorte.ate = ano;
  hist.pilha = [snapshot()]; hist.pos = 0;
  renderRecorte(); agendar(); atualizarBotoes();
}

function arvorePastas(vars) {
  const raiz = {nome: '', filhos: new Map(), vars: []};
  for (const v of vars) {
    if (v.pai) continue;
    let no = raiz;
    for (const p of v.pasta) {
      if (!no.filhos.has(p)) no.filhos.set(p, {nome: p, filhos: new Map(), vars: []});
      no = no.filhos.get(p);
    }
    no.vars.push(v);
  }
  return raiz;
}

const abertas = new Set(['Métricas prontas', 'Período', 'Paciente']);
const FILHOS = new Map();   // id da variável → variáveis filhas (subitens)
function renderPainel() {
  const arv = $('#arvore'); arv.innerHTML = '';
  const busca = $('#busca').value.trim().toLowerCase();
  const filhosDe = FILHOS; filhosDe.clear();
  for (const v of FATO.vars) if (v.pai) { if (!filhosDe.has(v.pai)) filhosDe.set(v.pai, []); filhosDe.get(v.pai).push(v); }

  if (busca) {
    const termos = busca.split(/\s+/);
    const sem = (s) => s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();   // busca sem acentos
    const tb = termos.map(sem), frase = sem(busca);
    // relevância: frase no nome > todos os termos no nome > nome do pai > descrição/coluna; variáveis do próprio fato primeiro
    const pontos = (v) => {
      const nome = sem(v.rotulo), pai = sem(VARS.get(v.pai)?.rotulo || ''), resto = sem(`${v.descricao} ${v.origem} ${v.pasta.join(' ')}`);
      if (!tb.every(x => nome.includes(x) || pai.includes(x) || resto.includes(x))) return -1;
      return (nome.includes(frase) ? 100 : 0) + (nome.startsWith(frase) ? 20 : 0) + tb.filter(x => nome.includes(x)).length * 10
           + tb.filter(x => pai.includes(x)).length * 3 + (v.raiz && !v.pai ? 2 : 0);
    };
    const achou = FATO.vars.map(v => [pontos(v), v]).filter(([p]) => p >= 0).sort((a, b) => b[0] - a[0]).map(([, v]) => v);
    const lista = E('div', {class: 'lista-arrastar'});
    for (const m of metricasVisiveis()) if (m.rotulo.toLowerCase().includes(busca)) lista.append(itemMetrica(m));
    for (const v of achou.slice(0, 300)) lista.append(itemVar(v, null, true));
    if (!lista.children.length) lista.append(E('div', {class: 'vazio'}, 'Nenhuma variável encontrada.'));
    arv.append(lista); tornarArrastavel(lista);
    return;
  }
  const metricas = metricasVisiveis();
  const met = pasta('Métricas prontas', metricas.length);
  // métricas de outro grão (Internações: itens da AIH, do SP) em lista própria, com título
  const grupos = new Map();
  for (const m of metricas) { const g = m.grupo || ''; if (!grupos.has(g)) grupos.set(g, []); grupos.get(g).push(m); }
  for (const [g, ms] of grupos) {
    if (g) met.corpo.append(E('div', {class: 'subtitulo-metricas', title: 'Calculadas item a item; não se combinam com as métricas da AIH na mesma tabela'}, g));
    const lm = E('div', {class: 'lista-arrastar'});
    for (const m of ms) lm.append(itemMetrica(m));
    met.corpo.append(lm); tornarArrastavel(lm);
  }
  arv.append(met.el);

  const desenhar = (no, alvo, caminho) => {
    for (const [nome, sub] of no.filhos) {
      const chave = [...caminho, nome].join('›');
      const p = pasta(nome, contar(sub), chave);
      const lista = E('div', {class: 'lista-arrastar'});
      for (const v of sub.vars) lista.append(itemVar(v, filhosDe.get(v.id)));
      p.corpo.append(lista); tornarArrastavel(lista);
      desenhar(sub, p.corpo, [...caminho, nome]);
      alvo.append(p.el);
    }
  };
  desenhar(arvorePastas(FATO.vars), arv, []);
}
const metricasVisiveis = () => FATO.metricas.filter(m => !(FATO.ocultar_registros && m.id === 'registros'));
function contar(no) { let n = no.vars.length; for (const s of no.filhos.values()) n += contar(s); return n; }
function pasta(nome, n, chave = nome) {
  const el = E('div', {class: 'pasta' + (abertas.has(chave) || abertas.has(nome) ? ' aberta' : '')});
  const tit = E('div', {class: 'pasta-titulo', role: 'button', tabindex: 0}, E('span', {class: 'seta'}, '▸'), nome, E('span', {class: 'conta'}, n));
  const tg = () => { el.classList.toggle('aberta'); el.classList.contains('aberta') ? abertas.add(chave) : abertas.delete(chave); };
  tit.addEventListener('click', tg); tit.addEventListener('keydown', e => { if (e.key === 'Enter') tg(); });
  const corpo = E('div', {class: 'pasta-corpo'});
  el.append(tit, corpo);
  return {el, corpo};
}
function marcador(classe) {
  return E('span', {class: 'marcador', style: `--cor: var(--c-${classe})`, title: CAT.classes[classe] || classe}, MARCADORES[classe] || '?');
}
// teclado: Enter ou espaço adiciona (métrica em Valores, variável em Linhas); o botão ⋯ escolhe a zona
const teclaAdicionar = (fn) => (e) => { if ((e.key === 'Enter' || e.key === ' ') && e.target === e.currentTarget) { e.preventDefault(); fn(); } };
function itemMetrica(m) {
  const add = () => adicionar('valores', {kind: 'metrica', id: m.id});
  return E('div', {class: 'item', tabindex: 0, role: 'button', dataset: {kind: 'metrica', id: m.id}, title: `${m.rotulo}\n${m.descricao || 'Métrica pronta'}`,
                   ondblclick: add, onkeydown: teclaAdicionar(add), 'aria-label': `${m.rotulo}: Enter adiciona aos valores`},
           E('span', {class: 'exp'}), E('span', {class: 'marcador', style: '--cor: var(--c-metr-pronta)'}, 'Σ'), E('span', {class: 'nome'}, m.rotulo),
           E('button', {class: 'mais', title: 'Opções', 'aria-label': 'Opções', tabindex: -1, onclick: (e) => { e.stopPropagation(); popMetrica(m, e.currentTarget); }}, '⋯'));
}
function popMetrica(m, ancora) {
  abrirPop(ancora, E('div', {}, E('h4', {}, m.rotulo), E('p', {}, m.descricao || 'Métrica pronta.'),
    E('div', {class: 'linha'}, 'Adicionar a:', E('button', {onclick: () => { adicionar('valores', {kind: 'metrica', id: m.id}); fecharPop(); }}, 'Valores'))));
}
function itemVar(v, filhos, comCaminho = false) {
  const wrap = document.createDocumentFragment();   // item e filhos como irmãos: o Sortable só arrasta filhos diretos
  const exp = E('span', {class: 'exp'}, filhos?.length ? '▸' : '');
  const addVar = () => adicionar(soFiltro(v) ? 'filtros' : 'linhas', {kind: 'var', id: v.id});
  const it = E('div', {class: 'item' + (v.somente_filtro ? ' somente-filtro' : ''), dataset: {kind: 'var', id: v.id}, tabindex: 0, role: 'button',
                       'aria-label': `${v.rotulo}: Enter adiciona ${v.somente_filtro ? 'aos filtros' : 'às linhas'}; o menu Opções escolhe outra zona`,
                       onkeydown: (e) => { if (e.target !== e.currentTarget) return; if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); addVar(); }
                                           else if (e.key === 'ContextMenu' || (e.shiftKey && e.key === 'F10')) { e.preventDefault(); popVar(v, e.currentTarget); } },
                       title: `${v.rotulo}\n${v.descricao || ''}\n${v.origem}${v.somente_filtro ? '\n(só filtro com métricas da AIH: internações com algum item que atenda; com métricas dos itens, vale item a item e pode ir em Linhas ou Colunas)' : ''}`,
                       ondblclick: () => adicionar(soFiltro(v) ? 'filtros' : 'linhas', {kind: 'var', id: v.id})},
               exp, marcador(v.classe),
               E('span', {class: 'nome'}, v.rotulo, comCaminho ? E('span', {class: 'caminho'}, v.pasta.join(' › ') + (v.pai ? ' › ' + (VARS.get(v.pai)?.rotulo || '') : '')) : null),
               E('button', {class: 'mais', title: 'Opções', 'aria-label': 'Opções', onclick: (e) => { e.stopPropagation(); popVar(v, e.currentTarget); }}, '⋯'));
  wrap.append(it);
  if (filhos?.length) {
    const sub = E('div', {class: 'filhos lista-arrastar'});
    for (const f of filhos) sub.append(itemVar(f, FILHOS.get(f.id)));
    exp.addEventListener('click', (e) => { e.stopPropagation(); sub.classList.toggle('aberto'); exp.textContent = sub.classList.contains('aberto') ? '▾' : '▸'; });
    wrap.append(sub); tornarArrastavel(sub);
  }
  return wrap;
}

// destaca as zonas enquanto algo é arrastado (modo por ponteiro: funciona igual com mouse e toque)
const MARCA_ARRASTO = {onStart: () => document.body.classList.add('arrastando'),
                       onEnd: () => document.body.classList.toggle('arrastando', false)};

function tornarArrastavel(lista) {
  new Sortable(lista, {group: {name: 'campo', pull: 'clone', put: false}, sort: false, animation: 120,
                       draggable: '.item', delay: 120, delayOnTouchOnly: true, fallbackTolerance: 4, forceFallback: true,
                       ...MARCA_ARRASTO});
}

// ------------------------------------------------------------------ popover de variável
function fecharPop() { $('#pop').hidden = true; }
function abrirPop(ancora, conteudo) {
  const pop = $('#pop'); pop.innerHTML = ''; pop.append(conteudo); pop.hidden = false;
  const r = ancora.getBoundingClientRect();
  const w = pop.offsetWidth, h = pop.offsetHeight;
  pop.style.left = Math.max(8, Math.min(window.innerWidth - w - 8, r.left)) + 'px';
  pop.style.top = (r.bottom + h + 8 > window.innerHeight ? Math.max(8, r.top - h - 4) : r.bottom + 4) + 'px';
}
document.addEventListener('mousedown', (e) => { if (!$('#pop').hidden && !$('#pop').contains(e.target) && !e.target.closest('.mais, .chip .txt, #pg-status')) fecharPop(); });

function popVar(v, ancora) {
  const zonas = soFiltro(v) ? ['filtros'] : ['linhas', 'colunas', 'valores', 'filtros'];
  const nomesZ = {linhas: 'Linhas', colunas: 'Colunas', valores: 'Valores', filtros: 'Filtros'};
  const sel = E('select', {}, Object.entries(CAT.classes).map(([k, n]) => E('option', {value: k, selected: k === v.classe}, n + (k === v.classe_auto ? ' (automática)' : ''))));
  sel.addEventListener('change', async () => {
    try { CAT = await api('/api/classificacao', {method: 'POST', body: {var: v.id, classe: sel.value}}); escolherFato(FATO.id, false); toast('Classificação atualizada'); }
    catch (e) { toast(e.message); }
    fecharPop();
  });
  abrirPop(ancora, E('div', {},
    E('h4', {}, v.rotulo), E('p', {}, v.descricao || ''), E('code', {}, v.origem + ' · ' + v.tipo),
    v.somente_filtro ? E('p', {class: 'nota'}, 'Só filtro: seleciona internações com algum item (SP) que atenda à condição, sem multiplicar a contagem.') : null,
    E('div', {class: 'linha'}, 'Adicionar a:', zonas.map(z => E('button', {onclick: () => { adicionar(z, {kind: 'var', id: v.id}); fecharPop(); }}, nomesZ[z]))),
    E('div', {class: 'linha'}, 'Classificar como:', sel)));
}

// ------------------------------------------------------------------ zonas
// Internações: com métricas dos itens da AIH em Valores, as variáveis do item deixam de ser só filtro
const usaItens = () => (st.valores || []).some(it => it.tipo === 'metrica' && FATO.metricas.find(m => m.id === it.id)?.grao);
const soFiltro = v => v.somente_filtro && !(v.id.includes(':!') && usaItens());
function novoItem(zona, {kind, id}) {
  if (kind === 'metrica') {
    if (zona !== 'valores') { toast('Métricas prontas vão em Valores'); return null; }
    return id === 'registros' ? {tipo: 'registros'} : {tipo: 'metrica', id};
  }
  const v = VARS.get(id); if (!v) return null;
  if (soFiltro(v) && zona !== 'filtros') {
    toast(v.id.includes(':!') ? `“${v.rotulo}” só vai em Linhas ou Colunas com uma métrica dos itens da AIH em Valores`
                              : `“${v.rotulo}” só pode ser filtro (evita contar a mesma internação várias vezes)`);
    return null;
  }
  if (zona === 'valores') {
    if (!v.agregacoes.length) { toast('Esta variável não admite métrica'); return null; }
    const pref = ['soma', 'contagem_distinta'].find(a => v.agregacoes.includes(a) && (a !== 'soma' || ['metrica'].includes(v.classe)));
    return {tipo: pref || v.agregacoes[0], var: id};
  }
  if (zona === 'filtros') return {var: id, op: v.lista ? 'em' : (v.tipo === 'date' ? 'entre' : (v.classe === 'texto' ? 'contem' : 'em')), valores: [], rotulos: {}, _novo: true};
  const d = {var: id};
  if (v.graos.length) d.grao = v.graos[0];   // datas: mês/ano; números com fração: parte inteira
  return d;
}

function adicionar(zona, origem, pos = null) {
  const it = novoItem(zona, origem); if (!it) return;
  const lista = zona === 'filtros' ? st.filtros.itens : st[zona];
  if (zona !== 'valores' && zona !== 'filtros' && [...st.linhas, ...st.colunas].some(d => d.var === it.var && d.grao === it.grao)) { toast('Já está nas dimensões'); return; }
  lista.splice(pos ?? lista.length, 0, it);
  if (zona === 'filtros') { confirmar(false); editarFiltro(it); return; }
  confirmar();
}

function listaZona(z) { return z === 'filtros' ? st.filtros.itens : st[z]; }

function iniciarZonas() {
  for (const el of $$('.zona-lista')) {
    new Sortable(el, {group: {name: 'campo', pull: true, put: true}, animation: 120, draggable: '.chip', filter: '.x, select', preventOnFilter: false,
      delay: 120, delayOnTouchOnly: true, fallbackTolerance: 4, forceFallback: true,
      onAdd: (evt) => {
        const destino = evt.to.dataset.zona, de = evt.from.dataset.zona;
        const kind = evt.item.dataset.kind, id = evt.item.dataset.id, idx = Number(evt.item.dataset.idx);
        if (de) evt.item.remove();
        if (de) {   // de outra zona: converte o item
          const item = listaZona(de)[idx];
          const vid = item.var;
          if (destino === 'filtros' || de === 'filtros' || destino === 'valores' || de === 'valores') {
            const novo = vid ? novoItem(destino, {kind: 'var', id: vid}) : (destino === 'valores' ? item : null);
            if (!novo) { renderZonas(); return; }
            listaZona(de).splice(idx, 1);
            listaZona(destino).splice(evt.newIndex, 0, novo);
            if (destino === 'filtros') { confirmar(false); editarFiltro(novo); return; }
          } else {
            listaZona(de).splice(idx, 1);
            listaZona(destino).splice(evt.newIndex, 0, item);
          }
          confirmar();
        } else {
          // veio do painel: devolve o original (com seus eventos) no lugar do clone
          if (evt.clone && evt.clone.parentNode) evt.clone.replaceWith(evt.item); else evt.item.remove();
          adicionar(destino, {kind, id}, evt.newIndex);
        }
      },
      onUpdate: (evt) => {
        const l = listaZona(evt.to.dataset.zona);
        const [x] = l.splice(evt.oldIndex, 1); l.splice(evt.newIndex, 0, x);
        confirmar();
      },
      ...MARCA_ARRASTO,
    });
  }
}

function descricaoValor(it) {
  if (it.tipo === 'registros') return FATO.metricas[0].descricao || FATO.metricas[0].rotulo;
  if (it.tipo === 'metrica') { const m = FATO.metricas.find(m => m.id === it.id); return m?.descricao || m?.rotulo || it.id; }
  return VARS.get(it.var)?.descricao || rotuloValor(it);
}
function rotuloValor(it) {
  if (it.tipo === 'registros') return FATO.metricas[0].rotulo;
  if (it.tipo === 'metrica') return FATO.metricas.find(m => m.id === it.id)?.rotulo || it.id;
  return `${NOMES_AGREG[it.tipo] || it.tipo} de ${VARS.get(it.var)?.rotulo || it.var}`;
}

function resumoFiltro(f) {
  const v = VARS.get(f.var); if (!v) return f.var;
  const nomes = {em: '', nao_em: 'não ', igual: '= ', diferente: '≠ ', maior: '> ', maior_igual: '≥ ', menor: '< ', menor_igual: '≤ ',
                 contem: 'contém ', comeca: 'começa com ', termina: 'termina com ', texto_igual: 'igual a ', nulo: 'vazio', nao_nulo: 'não vazio'};
  const fmt = (x) => x === null ? 'vazio' : (f.rotulos?.[String(x)] || (v.tipo === 'date' ? fmtData(String(x)) : (x === true ? 'Sim' : x === false ? 'Não' : String(x))));
  let txt;
  if (f.op === 'nulo' || f.op === 'nao_nulo') txt = nomes[f.op];
  else if (f.op === 'entre') txt = `${f.valores[0] != null ? fmt(f.valores[0]) : '…'} a ${f.valores[1] != null ? fmt(f.valores[1]) : '…'}`;
  else if (!f.valores?.length) txt = '(escolha valores)';
  else txt = nomes[f.op] + (f.valores.length > 3 ? `${f.valores.slice(0, 2).map(fmt).join(', ')} +${f.valores.length - 2}` : f.valores.map(fmt).join(', '));
  return [rotuloVar(v), txt];
}

function renderZonas() {
  for (const z of ['linhas', 'colunas', 'valores', 'filtros']) {
    const el = $(`.zona-lista[data-zona="${z}"]`); el.innerHTML = '';
    listaZona(z).forEach((it, i) => {
      const remover = E('button', {class: 'x', title: 'Remover', 'aria-label': 'Remover', onclick: () => { listaZona(z).splice(i, 1); confirmar(); }}, '✕');
      let chip;
      if (z === 'valores') {
        const v = it.var ? VARS.get(it.var) : null;
        const txt = E('span', {class: 'txt', title: `${descricaoValor(it)}\n(clique para mudar a operação)`, onclick: (e) => popValor(it, e.currentTarget)},
                      rotuloValor(it), it.mostrar && it.mostrar !== 'valor' ? E('small', {}, ` · ${MOSTRAR[it.mostrar]}`) : '');
        chip = E('div', {class: 'chip', dataset: {idx: i}}, v ? marcador(v.classe) : E('span', {class: 'marcador', style: '--cor: var(--c-metr-pronta)'}, 'Σ'), txt, remover);
      } else if (z === 'filtros') {
        const [n, t] = resumoFiltro(it);
        chip = E('div', {class: 'chip', dataset: {idx: i}}, marcador(VARS.get(it.var)?.classe || 'texto'),
                 E('span', {class: 'txt', title: `${VARS.get(it.var)?.descricao || ''}\n(clique para editar)`.trim(), onclick: () => editarFiltro(it)}, n, E('small', {}, ': ' + t)), remover);
      } else {
        const v = VARS.get(it.var);
        const graos = v?.graos?.length ? E('select', {title: 'Agrupar por', onchange: (e) => { it.grao = e.target.value; confirmar(); }},
                                          v.graos.map(g => E('option', {value: g, selected: g === it.grao}, GRAOS[g]))) : null;
        chip = E('div', {class: 'chip', dataset: {idx: i}}, marcador(v?.classe || 'texto'), E('span', {class: 'txt', title: v?.descricao || ''}, rotuloVar(v) || it.var), graos, remover);
      }
      el.append(chip);
    });
  }
  for (const b of $$('#combinar button')) b.classList.toggle('ativo', b.dataset.op === st.filtros.op);
}

function popValor(it, ancora) {
  const v = it.var ? VARS.get(it.var) : null;
  const ops = v ? v.agregacoes : [];
  const met = FATO.metricas.find(m => m.id === (it.tipo === 'registros' ? 'registros' : it.id));
  const aditivo = it.tipo === 'registros' || it.tipo === 'soma' || (met && ['registros', 'contagem'].includes(met.tipo));
  // percentuais de participação só para contagens e somas; comparação com o anterior vale para qualquer métrica
  const mostrar = E('select', {}, Object.entries(MOSTRAR).map(([k, n]) => E('option', {value: k, selected: (it.mostrar || 'valor') === k,
                                                                                        disabled: PERCENTUAIS.has(k) && !aditivo}, n)));
  mostrar.addEventListener('change', () => { it.mostrar = mostrar.value; confirmar(true, false); renderResultado(); fecharPop(); });
  abrirPop(ancora, E('div', {}, E('h4', {}, rotuloValor(it)),
    ops.length ? E('div', {class: 'linha'}, 'Operação:', E('select', {onchange: (e) => { it.tipo = e.target.value; if (it.tipo !== 'soma' && PERCENTUAIS.has(it.mostrar)) it.mostrar = 'valor'; confirmar(); fecharPop(); }},
                                                    ops.map(o => E('option', {value: o, selected: o === it.tipo}, NOMES_AGREG[o])))) : null,
    E('div', {class: 'linha'}, 'Mostrar como:', mostrar),
    E('p', {class: 'nota'}, '“Anterior” = coluna anterior na tabela dinâmica (ex.: ano anterior com Ano em Colunas) ou linha anterior na tabela simples.'),
    v ? E('p', {class: 'nota'}, v.raiz ? '' : 'Soma e média não estão disponíveis para colunas de outra tabela: cada registro repetiria o mesmo valor.') : null));
}

// ------------------------------------------------------------------ recorte (filtros globais)
function renderRecorte() {
  const el = $('#recorte'); el.innerHTML = '';
  if (!FATO) return;
  const anos = anosDisponiveis();
  const selAno = (k) => E('select', {onchange: (e) => { st.recorte[k] = Number(e.target.value); if (st.recorte.de > st.recorte.ate) { if (k === 'de') st.recorte.ate = st.recorte.de; else st.recorte.de = st.recorte.ate; } confirmar(); }},
                           anos.map(a => E('option', {value: a, selected: st.recorte[k] === a}, a)));
  const ufsTxt = st.recorte.ufs.length ? (st.recorte.ufs.length > 6 ? `${st.recorte.ufs.length} UFs` : st.recorte.ufs.join(', ')) : 'Brasil (todas)';
  el.append(
    E('span', {class: 'rotulo-mini'}, 'Recorte'),
    E('div', {class: 'grupo', title: 'Ano da competência (aplicado a toda a análise; poda partições)'}, 'Anos', selAno('de'), 'a', selAno('ate')),
    E('div', {class: 'grupo'}, 'UF do estabelecimento', E('button', {class: 'ufs', onclick: editarUFs}, ufsTxt)),
    E('span', {class: 'nota', title: `${NF0.format(FATO.linhas)} registros em ${FATO.particoes} partições (arquivos Parquet)`},
      `${quantas(FATO.linhas, 'registros')} na base`));
}

const REGIOES = [['Norte', 'RO AC AM RR PA AP TO'], ['Nordeste', 'MA PI CE RN PB PE AL SE BA'], ['Sudeste', 'MG ES RJ SP'],
                 ['Sul', 'PR SC RS'], ['Centro-Oeste', 'MS MT GO DF']];
function editarUFs() {
  const sel = new Set(st.recorte.ufs);
  const disp = new Map(ufsDisponiveis().map(u => [u.c, u.r]));
  const caixas = new Map();
  const busca = E('input', {type: 'search', placeholder: 'Buscar UF…', 'aria-label': 'Buscar UF'});
  const regioes = REGIOES.map(([nome, siglas]) => {
    const ufs = siglas.split(' ').filter(u => disp.has(u));
    const todas = E('input', {type: 'checkbox', 'aria-label': `Marcar toda a região ${nome}`});
    const acertar = () => { const n = ufs.filter(u => sel.has(u)).length; todas.checked = n === ufs.length; todas.indeterminate = n > 0 && n < ufs.length; };
    todas.addEventListener('change', () => { for (const u of ufs) { todas.checked ? sel.add(u) : sel.delete(u); caixas.get(u).checked = todas.checked; } acertar(); });
    const itens = ufs.map(u => { const c = E('input', {type: 'checkbox', checked: sel.has(u), onchange: (e) => { e.target.checked ? sel.add(u) : sel.delete(u); acertar(); }});
                                 caixas.set(u, c); return E('label', {dataset: {busca: `${u} ${disp.get(u)}`.toLowerCase()}}, c, E('b', {}, u), ' ', disp.get(u)); });
    acertar();
    return {el: E('fieldset', {class: 'regiao'}, E('legend', {}, E('label', {}, todas, nome)), E('div', {class: 'ufs-grade'}, itens)), acertar};
  });
  busca.addEventListener('input', () => { const t = busca.value.trim().toLowerCase(); for (const l of $$('.ufs-grade label', corpo)) l.hidden = t && !l.dataset.busca.includes(t); });
  const corpo = E('div', {class: 'dlg-ufs'}, E('div', {class: 'linha', style: 'display:flex; gap:8px; align-items:center'}, busca, E('span', {class: 'nota'}, 'Nenhuma marcada = Brasil inteiro.')),
    regioes.map(r => r.el),
    E('div', {class: 'linha', style: 'margin-top:8px'}, E('button', {type: 'button', onclick: () => { sel.clear(); caixas.forEach(c => { c.checked = false; }); regioes.forEach(r => r.acertar()); }}, 'Limpar')));
  dialogo('UF do estabelecimento', corpo, [['Cancelar'], ['Aplicar', () => { st.recorte.ufs = [...sel].sort(); confirmar(); }, true]], 'min(760px, calc(100vw - 24px))');
}

// ------------------------------------------------------------------ diálogo genérico
function dialogo(titulo, corpo, botoes, largura) {
  const dlg = $('#dlg'), f = $('#dlg-form'); f.innerHTML = '';
  if (largura) dlg.style.width = largura; else dlg.style.width = '';
  f.append(E('div', {class: 'dlg-topo'}, titulo), E('div', {class: 'dlg-corpo'}, corpo),
           E('div', {class: 'dlg-pe'}, botoes.map(([rot, fn, prim]) => E('button', {type: 'button', class: prim ? 'primario' : '',
             onclick: async () => { if (fn) { const r = await fn(); if (r === false) return; } dlg.close(); }}, rot))));
  dlg.showModal();
  return dlg;
}

// ------------------------------------------------------------------ editor de filtro
function editarFiltro(f) {
  const v = VARS.get(f.var); if (!v) return;
  const tmp = {op: f.op, valores: [...(f.valores || [])], rotulos: {...(f.rotulos || {})}};
  const corpo = E('div');
  const temLista = v.lista;
  const ops = temLista ? [['em', 'é um de'], ['nao_em', 'não é nenhum de']] : [];
  if (v.tem_rotulo || v.classe === 'texto') ops.push(['contem', 'texto contém'], ['comeca', 'texto começa com'], ['termina', 'texto termina com'], ['texto_igual', 'texto igual a']);
  if (!temLista && v.tipo !== 'text' && v.tipo !== 'boolean') ops.push(['em', 'é um de (lista)'], ['igual', '='], ['diferente', '≠'], ['maior', '>'], ['maior_igual', '≥'], ['menor', '<'], ['menor_igual', '≤'], ['entre', 'entre']);
  if (!temLista && v.tipo === 'text') ops.push(['em', 'é um de (lista)']);
  ops.push(['nulo', 'está vazio / ignorado'], ['nao_nulo', 'não está vazio']);
  const vistos = new Set(); const opsU = ops.filter(([k]) => !vistos.has(k) && vistos.add(k));
  if (!opsU.some(([k]) => k === tmp.op)) tmp.op = opsU[0][0];
  const selOp = E('select', {}, opsU.map(([k, n]) => E('option', {value: k, selected: k === tmp.op}, n)));
  const area = E('div');
  corpo.append(E('div', {}, E('p', {class: 'nota'}, v.descricao || v.origem),
                 v.somente_filtro ? E('p', {class: 'nota'}, 'Seleciona os registros que têm ALGUM item (SP) que atenda à condição.') : null,
                 E('label', {}, 'Condição'), selOp, area));
  const tipoInput = v.tipo === 'date' ? 'date' : (['smallint', 'integer', 'bigint', 'numeric'].includes(v.tipo) && !v.tem_rotulo ? 'number' : 'text');

  const desenhar = () => {
    area.innerHTML = '';
    const op = tmp.op;
    if (op === 'nulo' || op === 'nao_nulo') return;
    if (['contem', 'comeca', 'termina', 'texto_igual'].includes(op)) {
      const inp = E('input', {type: 'text', value: tmp.valores[0] ?? '', placeholder: 'texto (sem diferenciar maiúsculas)'});
      inp.addEventListener('input', () => { tmp.valores = [inp.value]; });
      area.append(E('label', {}, v.tem_rotulo ? 'Texto procurado na descrição' : 'Texto'), inp); setTimeout(() => inp.focus());
      return;
    }
    if (op === 'entre') {
      const a = E('input', {type: tipoInput, value: tmp.valores[0] ?? '', step: 'any'}), b = E('input', {type: tipoInput, value: tmp.valores[1] ?? '', step: 'any'});
      const upd = () => { tmp.valores = [a.value === '' ? null : a.value, b.value === '' ? null : b.value]; };
      a.addEventListener('input', upd); b.addEventListener('input', upd);
      area.append(E('label', {}, 'De (inclusive)'), a, E('label', {}, 'Até (inclusive)'), b);
      return;
    }
    if (['igual', 'diferente', 'maior', 'maior_igual', 'menor', 'menor_igual'].includes(op)) {
      const a = E('input', {type: tipoInput, value: tmp.valores[0] ?? '', step: 'any'});
      a.addEventListener('input', () => { tmp.valores = a.value === '' ? [] : [a.value]; });
      area.append(E('label', {}, 'Valor' + (v.escala ? ' (R$)' : '')), a); setTimeout(() => a.focus());
      return;
    }
    // lista de valores (em / nao_em)
    const selDiv = E('div', {class: 'selecionados'});
    const desenharSel = () => {
      selDiv.innerHTML = '';
      for (const x of tmp.valores) selDiv.append(E('span', {title: 'remover', onclick: () => { tmp.valores = tmp.valores.filter(y => y !== x); desenharSel(); marcar(); }},
        x === null ? 'vazio/ignorado' : (tmp.rotulos[String(x)] || (x === true ? 'Sim' : x === false ? 'Não' : String(x)))));
    };
    const lista = E('div', {class: 'lista-valores'});
    const nota = E('div', {class: 'nota'});
    const busca = E('input', {type: 'search', placeholder: 'buscar por código ou descrição…'});
    const manual = E('input', {type: tipoInput === 'date' ? 'date' : 'text', placeholder: 'ou digite um código e Enter (vários: separe por vírgula)'});
    const marcar = () => {
      // CID-10: categoria marcada inclui as subcategorias (o servidor expande; aqui só mostra)
      const cats = new Set(v.formato_codigo === 'cid' ? tmp.valores.filter(x => typeof x === 'string' && x.length === 3) : []);
      for (const c of $$('input[type=checkbox]', lista)) {
        const val = c.dataset.v === 'null' ? null : JSON.parse(c.dataset.v);
        const herdado = typeof val === 'string' && val.length === 4 && cats.has(val.slice(0, 3));
        c.checked = herdado || tmp.valores.some(x => JSON.stringify(x) === c.dataset.v);
        c.disabled = herdado;
        if (herdado) c.parentElement.title = 'Incluído pela categoria marcada';
      }
    };
    const alternar = (val, rot, on) => {
      const k = JSON.stringify(val);
      if (on) { if (!tmp.valores.some(x => JSON.stringify(x) === k)) tmp.valores.push(val); if (rot) tmp.rotulos[String(val)] = rot; }
      else tmp.valores = tmp.valores.filter(x => JSON.stringify(x) !== k);
      desenharSel(); marcar();
    };
    manual.addEventListener('keydown', (e) => {
      if (e.key !== 'Enter') return; e.preventDefault();
      for (const p of manual.value.split(',').map(s => s.trim()).filter(Boolean)) alternar(tipoInput === 'number' ? Number(p) : p, null, true);
      manual.value = ''; marcar();
    });
    // marcar / desmarcar de uma vez todos os valores listados (com a busca, só os encontrados)
    let visiveis = [], completo = true;
    const btTodos = E('button', {type: 'button', onclick: () => { for (const x of visiveis) alternar(x.c, x.rot, true); }}, 'Marcar todos');
    const btNenhum = E('button', {type: 'button', onclick: () => {
      const ks = new Set(visiveis.map(x => JSON.stringify(x.c)));
      tmp.valores = tmp.valores.filter(x => !ks.has(JSON.stringify(x))); desenharSel(); marcar();
    }}, 'Desmarcar todos');
    const barraTodos = E('div', {class: 'barra-todos'}, btTodos, btNenhum);
    const atualizarBarra = () => {
      btTodos.textContent = busca.value.trim() ? `Marcar os ${NF0.format(visiveis.length)} encontrados` : `Marcar todos (${NF0.format(visiveis.length)})`;
      btTodos.title = completo ? '' : 'A lista é parcial: só os valores mostrados serão marcados';
      btTodos.disabled = btNenhum.disabled = !visiveis.length;
    };
    let seq = 0;
    const buscar = async () => {
      const s = ++seq;
      lista.innerHTML = ''; lista.append(E('div', {class: 'vazio'}, E('span', {class: 'giro'})));
      try {
        const r = await api(`/api/valores?var=${encodeURIComponent(v.id)}&busca=${encodeURIComponent(busca.value)}`);
        if (s !== seq) return;
        lista.innerHTML = '';
        visiveis = []; completo = !!r.completo;
        for (const x of r.valores) {
          const rot = x.r ?? (x.c === true ? 'Sim' : x.c === false ? 'Não' : null);
          visiveis.push({c: x.c, rot});
          const cb = E('input', {type: 'checkbox', dataset: {v: JSON.stringify(x.c)}, onchange: (e) => alternar(x.c, rot, e.target.checked)});
          const txtC = v.grao_fixo === 'mes' ? textoDim(0, x.c, null, {var: v.id}) : v.tipo === 'date' ? fmtData(String(x.c)) : fmtCod(v, x.c);
          lista.append(E('label', {title: rot || ''}, cb, rot ? E('span', {}, v.mostrar_codigo ? E('span', {class: 'cod'}, txtC + ' - ') : '', rot) : E('span', {}, txtC)));
        }
        lista.append(E('label', {}, E('input', {type: 'checkbox', dataset: {v: 'null'}, onchange: (e) => alternar(null, null, e.target.checked)}), E('i', {}, 'vazio / ignorado')));
        marcar(); atualizarBarra();
        nota.textContent = r.nota || (r.completo ? '' : 'Lista parcial: refine a busca para ver outros valores; “Marcar todos” marca só os mostrados.');
      } catch (e) { lista.innerHTML = ''; lista.append(E('div', {class: 'vazio'}, e.message)); }
    };
    let t; busca.addEventListener('input', () => { clearTimeout(t); t = setTimeout(buscar, 250); });
    area.append(E('label', {}, 'Valores'), busca, barraTodos, lista, nota, manual, selDiv);
    desenharSel(); buscar(); setTimeout(() => busca.focus());
  };
  selOp.addEventListener('change', () => {
    const lista = (o) => ['em', 'nao_em'].includes(o);
    if (lista(selOp.value) !== lista(tmp.op) || ['entre', 'contem', 'comeca', 'termina', 'texto_igual', 'nulo', 'nao_nulo'].includes(selOp.value)) tmp.valores = [];
    tmp.op = selOp.value; desenhar();
  });
  desenhar();
  const remover = () => { st.filtros.itens = st.filtros.itens.filter(x => x !== f); };
  dialogo(`Filtro: ${v.rotulo}`, corpo, [
    ['Remover filtro', () => { remover(); confirmar(); }],
    ['Cancelar', () => { if (f._novo) { remover(); renderZonas(); } }],
    ['Aplicar', () => { Object.assign(f, tmp); delete f._novo; confirmar(); }, true],
  ]);
  $('#dlg').addEventListener('cancel', () => { if (f._novo) { remover(); renderZonas(); } }, {once: true});
}

// ------------------------------------------------------------------ especificação e execução
function especificacao() {
  const recorte = [];
  if (st.recorte.de != null && VARS.has(`${FATO.id}:ano_arquivo`)) recorte.push({var: `${FATO.id}:ano_arquivo`, op: 'entre', valores: [st.recorte.de, st.recorte.ate ?? st.recorte.de]});
  // uf_arquivo fica oculta no painel (não está em VARS): quem diz se o conjunto tem UF é o recorte do catálogo
  if (st.recorte.ufs.length && ufsDisponiveis().length) recorte.push({var: `${FATO.id}:uf_arquivo`, op: 'em', valores: st.recorte.ufs});
  const limpo = (f) => ({var: f.var, op: f.op, valores: f.valores});
  return {fato: FATO.id, linhas: st.linhas, colunas: st.colunas, valores: st.valores.length ? st.valores : valoresPadrao(),
          recorte, filtros: {op: st.filtros.op, itens: st.filtros.itens.filter(f => !f._novo).map(limpo)}, ordem: st.ordem,
          ...(st.limite ? {limite: st.limite} : {}),
          _estado: JSON.parse(snapshot())};
}

let timer = null, seqConsulta = 0, executando = false;
function agendar() {
  if (!FATO) return;
  clearTimeout(timer);
  if (!$('#auto').checked) { statusTexto('Alterações pendentes: clique em Executar.'); return; }
  timer = setTimeout(() => consultar(false), 350);
}

function statusTexto(...conteudo) { const s = $('#status'); s.innerHTML = ''; s.append(...conteudo); }

async function consultar(forcar) {
  const s = ++seqConsulta;
  executando = true; $('#bt-cancelar').hidden = false; $('#bt-executar').disabled = true;
  const inicio = Date.now();
  statusTexto(E('span', {class: 'giro'}), forcar ? 'Executando…' : 'Consultando…');
  const relogio = setInterval(() => { if (s === seqConsulta && executando) statusTexto(E('span', {class: 'giro'}), `Executando… ${Math.round((Date.now() - inicio) / 1000)} s`); }, 1000);
  try {
    const r = await api('/api/consulta', {method: 'POST', body: {spec: especificacao(), executar: forcar, vaga: VAGA}});
    if (s !== seqConsulta) return;
    if (r.pendente) { ultimo = null; mostrarPendente(r.estimativa); return; }
    ultimo = r; pagina = 0; renderResultado();
  } catch (e) {
    if (s !== seqConsulta) return;
    if (e.status === 409) { statusTexto(e.message); return; }
    ultimo = null;
    $('#area').innerHTML = '';
    if (e.status === 503) {
      atualizarStatus();
      $('#area').append(E('div', {class: 'vazio'}, E('h3', {}, 'Dados indisponíveis'),
        e.message || 'O armazém de dados (arquivos Parquet) não foi encontrado. Verifique com “tabsus status --destino parquet”.'));
    } else $('#area').append(E('div', {class: 'vazio'}, E('h3', {}, 'Não foi possível consultar'), e.message));
    $('#paginacao').innerHTML = ''; statusTexto('');
  } finally {
    clearInterval(relogio);
    if (s === seqConsulta) { executando = false; $('#bt-cancelar').hidden = true; $('#bt-executar').disabled = false; }
  }
}

// "14,6 milhões de linhas" / "870 linhas"
const quantas = (n, nome) => `${linhasLidas(n)}${n >= 1e6 ? ' de' : ''} ${nome}`;
function linhasLidas(n) { return n >= 1e9 ? `${NF1.format(n / 1e9)} bilhões` : n >= 1e6 ? `${NF1.format(n / 1e6)} milhões` : NF0.format(n); }

function mostrarPendente(est) {
  $('#area').innerHTML = ''; $('#paginacao').innerHTML = ''; $('#avisos').innerHTML = '';
  const seg = est.segundos;
  $('#area').append(E('div', {class: 'pendente'},
    E('h3', {}, 'Consulta grande'),
    E('p', {}, `Vai ler cerca de ${quantas(est.linhas_lidas, 'linhas')} (≈ ${seg < 90 ? Math.round(seg) + ' s' : Math.round(seg / 60) + ' min'}). Reduza o recorte (anos/UFs) para resultados instantâneos ou execute assim mesmo.`),
    E('button', {class: 'primario', onclick: () => consultar(true)}, 'Executar agora')));
  statusTexto(`Estimativa: ${quantas(est.linhas_lidas, 'linhas')}, ≈ ${Math.round(seg)} s`);
}

// ------------------------------------------------------------------ renderização do resultado
function dimsAtuais() { return [...st.linhas, ...st.colunas]; }

// código no formato oficial: CID-10 com ponto (C50.1), SIGTAP com 10 dígitos, CNES com 7...
function fmtCod(v, cod) {
  const s = String(cod), f = v?.formato_codigo;
  if (f === 'cid') return s.length === 4 && /^[A-Z]\d/.test(s) ? `${s.slice(0, 3)}.${s.slice(3)}` : s;
  if (f && f.startsWith('zeros')) return s.padStart(Number(f.slice(5)), '0');
  if (f === 'romano') return s.replace(/\d+$/, (n) => romano(Number(n)));   // 5 → V; "CID-10 05" → "CID-10 V"
  return s;
}
function romano(n) {
  let out = '';
  for (const [v, r] of [[10, 'X'], [9, 'IX'], [5, 'V'], [4, 'IV'], [1, 'I']]) while (n >= v) { out += r; n -= v; }
  return out || '0';
}
const comCodigo = (v, cod, rot) => (v?.mostrar_codigo ? `${fmtCod(v, cod)} - ${rot}` : rot);

function textoDim(i, cod, rot, d) {
  const v = VARS.get(d.var);
  if (v?.grao_fixo && !d.grao) d = {...d, grao: v.grao_fixo};
  if (cod === null || cod === undefined) return rot ?? 'Ignorado / vazio';
  if (v?.tipo === 'boolean') return cod === true ? 'Sim' : 'Não';
  if (d.grao) {
    const s = String(cod);
    if (d.grao === 'mes') return `${MESES[Number(s.slice(5, 7)) - 1]}/${s.slice(0, 4)}`;
    if (d.grao === 'trimestre') return `${Math.floor((Number(s.slice(5, 7)) - 1) / 3) + 1}º tri/${s.slice(0, 4)}`;
    if (d.grao === 'mes_do_ano') return MESES[cod - 1];
    if (d.grao === 'dia_semana') return DIAS[cod];
    if (d.grao === 'dia') return fmtData(s);
    if (d.grao === 'inteiro') return NF0.format(cod);
    if (d.grao === 'exato') return NF4.format(cod);
    return s;
  }
  if (v?.tipo === 'date') return fmtData(String(cod));
  if (v?.tem_rotulo) {
    if (rot === null || rot === undefined) return `${cod} (sem descrição)`;
    return comCodigo(v, cod, rot);
  }
  if (v?.escala) return NF2.format(cod);
  if (typeof cod === 'number' && !Number.isInteger(cod)) return NF4.format(cod);   // nunca arredondar: valores distintos não podem parecer iguais
  return typeof cod === 'number' && !/^(ano|mes)/.test(v?.origem.split('.').pop() || '') && v?.classe !== 'identificador' ? NF0.format(cod) : String(cod);
}

// ------------------------------------------------------------------ modelo do resultado
// Um único modelo alimenta tabela, tabela dinâmica, gráficos, mapa e exportações.
function modeloResultado(r) {
  const idx = Object.fromEntries(r.colunas.map((c, i) => [c, i]));
  const dims = dimsAtuais();
  const nL = r.dims_linhas, nC = r.dims_colunas;
  const mets = r.saidas.filter(s => s.tipo === 'valor');
  const valoresSpec = st.valores.length ? st.valores : valoresPadrao();
  const porTipo = {d: [], tl: [], tc: [], tg: []};
  for (const ln of r.linhas) porTipo[ln[idx.tipo]].push(ln);
  const chave = (ln, de, ate) => { const k = []; for (let i = de; i < ate; i++) k.push(JSON.stringify(ln[idx[`d${i}c`]])); return k.join('|'); };
  const cod = (ln, i) => ln[idx[`d${i}c`]];
  const txt = (ln, i) => textoDim(i, cod(ln, i), idx[`d${i}r`] !== undefined ? ln[idx[`d${i}r`]] : null, dims[i]);
  const tg = porTipo.tg[0];
  const colOrdem = [], colMapa = new Map();
  for (const ln of (porTipo.tc.length ? porTipo.tc : porTipo.d)) { const k = chave(ln, nL, nL + nC); if (!colMapa.has(k)) { colMapa.set(k, ln); colOrdem.push(k); } }
  const linOrdem = [], linMapa = new Map(), cel = new Map();
  for (const ln of porTipo.d) {
    const kr = chave(ln, 0, nL), kc = chave(ln, nL, nL + nC);
    if (!linMapa.has(kr)) { linMapa.set(kr, ln); linOrdem.push(kr); }
    cel.set(kr + '#' + kc, ln);
  }
  const totLin = new Map(porTipo.tl.map(ln => [chave(ln, 0, nL), ln]));
  const totCol = new Map(porTipo.tc.map(ln => [chave(ln, nL, nL + nC), ln]));
  const bruto = (j, ln) => (ln ? ln[idx[`m${j}`]] : null);
  // valor exibido conforme "mostrar como"; ctx = {rt: total da linha, ct: total da coluna, ant: célula anterior}
  const valor = (j, ln, ctx = {}) => {
    const v = bruto(j, ln), modo = valoresSpec[j]?.mostrar || 'valor';
    if (modo === 'valor' || v === null || v === undefined) return [v ?? null, ehTaxa(mets[j]) ? 'taxa' : mets[j].formato];
    if (modo === 'var_ant' || modo === 'dif_ant') {
      const a = bruto(j, ctx.ant);
      if (a === null || a === undefined) return [null, 'pct'];
      return modo === 'dif_ant' ? [v - a, mets[j].formato === 'inteiro' ? 'inteiro' : 'decimal'] : [a ? 100 * (v - a) / Math.abs(a) : null, 'pct'];
    }
    const base = modo === 'pct_total' ? bruto(j, tg) : modo === 'pct_linha' ? bruto(j, ctx.rt) : bruto(j, ctx.ct);
    return [base ? 100 * v / base : null, 'pct'];
  };
  return {r, idx, dims, nL, nC, mets, valoresSpec, porTipo, chave, cod, txt, tg, colOrdem, colMapa, linOrdem, linMapa, cel, totLin, totCol, valor, bruto};
}

// atributo de domínio leva o nome de onde vem (ex.: "Região de saúde · Município de residência")
const rotuloVar = (v) => (v ? v.rotulo + (v.pai && VARS.get(v.pai) && !v.faixa ? ` · ${VARS.get(v.pai).rotulo}` : '') : '');
const rotuloDim = (d) => (rotuloVar(VARS.get(d.var)) || d.var) + (d.grao ? ` (${GRAOS[d.grao].toLowerCase()})` : '');
const rotuloMet = (M, j) => M.mets[j].rotulo + (M.valoresSpec[j]?.mostrar && M.valoresSpec[j].mostrar !== 'valor' ? ` (${MOSTRAR[M.valoresSpec[j].mostrar]})` : '');
const dicaMet = (M, j) => (M.valoresSpec[j] ? descricaoValor(M.valoresSpec[j]) : '');

// Matriz: cabeçalhos (com colspan), corpo e rodapé; células de dimensão levam a referência para detalhar,
// células de valor levam a coordenada para ver os registros.
function matriz(M, MAXC = 300) {
  const {nL, nC, mets, tg} = M;
  const cab = [], corpo = [], rodape = [];
  const dimCel = (ln, i) => ({t: M.txt(ln, i), dim: {i, ln}});
  const valCel = (j, ln, ctx, celRef, total = false) => {
    const [v, f] = M.valor(j, ln, ctx);
    return {v, f, num: true, total, alvo: ln ? celRef : null};
  };
  if (!nC) {
    cab.push([...M.dims.slice(0, nL).map(d => ({t: rotuloDim(d), dica: VARS.get(d.var)?.descricao})),
              ...mets.map((_m, j) => ({t: rotuloMet(M, j), num: true, ord: j, dica: dicaMet(M, j)}))]);
    let ant = null;
    for (const ln of M.porTipo.d) {
      corpo.push([...Array.from({length: nL}, (_x, i) => dimCel(ln, i)), ...mets.map((_m, j) => valCel(j, ln, {rt: ln, ct: tg, ant}, {linha: ln}))]);
      ant = ln;
    }
    if (tg) rodape.push([{t: 'Total', span: nL}, ...mets.map((_m, j) => valCel(j, tg, {rt: tg, ct: tg}, {}, true))]);
    return {cab, corpo, rodape, fixas: nL, colunasTruncadas: 0};
  }
  const cols = M.colOrdem.slice(0, MAXC), nm = mets.length;
  for (let c = 0; c < nC; c++) {
    const linha = [{t: c === nC - 1 ? M.dims.slice(0, nL).map(rotuloDim).join(' / ') : '', span: nL}];
    let k = 0;
    while (k < cols.length) {
      const prefixo = (kk) => { const l = M.colMapa.get(cols[kk]); const p = []; for (let q = 0; q <= c; q++) p.push(M.txt(l, nL + q)); return p.join('\u0001'); };
      let n = 1;
      while (k + n < cols.length && prefixo(k + n) === prefixo(k)) n++;
      const ref = M.colMapa.get(cols[k]);
      linha.push({t: M.txt(ref, nL + c), span: n * nm, num: true, dim: {i: nL + c, ln: ref}});
      k += n;
    }
    linha.push({t: c === 0 ? 'Total' : '', span: nm, num: true, total: true});
    cab.push(linha);
  }
  if (nm > 1) {
    const linha = [{t: '', span: nL}];
    for (let k = 0; k <= cols.length; k++) mets.forEach((_m, j) => linha.push({t: rotuloMet(M, j), num: true, total: k === cols.length}));
    cab.push(linha);
  }
  for (const kr of M.linOrdem) {
    const ref = M.linMapa.get(kr), rt = M.totLin.get(kr);
    const linha = Array.from({length: nL}, (_x, i) => dimCel(ref, i));
    let antCol = null;
    for (const kc of cols) {
      const ln = M.cel.get(kr + '#' + kc), ct = M.totCol.get(kc);
      mets.forEach((_m, j) => linha.push(valCel(j, ln, {rt, ct, ant: antCol}, {linha: ref, coluna: M.colMapa.get(kc)})));
      antCol = ln;
    }
    mets.forEach((_m, j) => linha.push(valCel(j, rt, {rt, ct: tg}, {linha: ref}, true)));
    corpo.push(linha);
  }
  const tot = [{t: 'Total', span: nL}];
  let antCol = null;
  for (const kc of cols) { const ct = M.totCol.get(kc); mets.forEach((_m, j) => tot.push(valCel(j, ct, {rt: tg, ct, ant: antCol}, {coluna: M.colMapa.get(kc)}, true))); antCol = ct; }
  mets.forEach((_m, j) => tot.push(valCel(j, tg, {rt: tg, ct: tg}, {}, true)));
  rodape.push(tot);
  return {cab, corpo, rodape, fixas: nL, colunasTruncadas: Math.max(0, M.colOrdem.length - MAXC)};
}

// ------------------------------------------------------------------ renderização
const VISUAIS = {tabela: 'Tabela', barras: 'Barras', empilhadas: 'Barras empilhadas', linhas: 'Linhas', areas: 'Áreas',
                 pizza: 'Pizza', piramide: 'Pirâmide etária', dispersao: 'Dispersão', mapa: 'Mapa', fluxos: 'Fluxos', cartoes: 'Indicadores'};
let grafico = null;

function renderResultado() {
  const r = ultimo, area = $('#area');
  if (grafico) { grafico.dispose(); grafico = null; }
  area.innerHTML = ''; $('#avisos').innerHTML = ''; $('#paginacao').innerHTML = '';
  if (!r) return;
  const M = modeloResultado(r);
  const avisos = [];
  if (st.limite && r.truncado?.d) avisos.push(`Mostrando os ${NF0.format(st.limite)} maiores de ${NF0.format(r.truncado.d)} grupos (pedido ao assistente).`);
  else for (const [t, n] of Object.entries(r.truncado || {})) avisos.push(`Resultado truncado: ${NF0.format(n)} grupos ${t === 'd' ? '' : '(totais) '}— mostrando os primeiros ${NF0.format(Math.min(n, M.porTipo[t].length))}. A exportação em CSV ou Excel leva todas as linhas.`);
  $('#avisos').textContent = avisos.join(' ');
  if (st.limite) $('#avisos').append(' ', E('button', {type: 'button', onclick: () => { st.limite = null; confirmar(); }}, 'Mostrar todos'));
  const ms = r.ms, est = r.estimativa;
  const nLin = M.porTipo.d.length || (M.tg ? 1 : 0);
  statusTexto(E('span', {title: `${r.cache ? 'Resultado do cache' : 'Calculado em ' + (ms < 1000 ? ms + ' ms' : NF1.format(ms / 1000) + ' s')}; partições lidas com ${quantas(est.linhas_lidas, 'linhas')}`},
    `${NF0.format(nLin)} ${nLin === 1 ? 'linha' : 'linhas'} no resultado`, E('span', {class: 'tempo'}, ` · ${r.cache ? 'instantâneo' : (ms < 1000 ? 'menos de 1 s' : NF1.format(ms / 1000) + ' s')}`)));
  renderSeletorVisual(M);
  const visual = !M.dims.length ? 'cartoes' : (st.visual || 'tabela');
  if (visual === 'cartoes') return renderCartoes(M, area);
  if (visual === 'tabela') return renderTabela(M, area);
  if (visual === 'fluxos') return renderFluxos(M, area);
  if (visual === 'piramide') return renderPiramide(M, area);
  renderGrafico(M, area, visual);
}

function renderSeletorVisual(M) {
  // seletor compacto: a tabela é o padrão; gráficos, mapas e fluxos ficam um clique adiante
  const el = $('#sel-visual'); el.innerHTML = '';
  const atual = !M.dims.length ? 'cartoes' : (st.visual || 'tabela');
  for (const [k, n] of Object.entries(VISUAIS)) {
    el.append(E('option', {value: k, selected: k === atual, disabled: !M.dims.length && k !== 'cartoes'}, n));
  }
  el.onchange = () => {
    const k = el.value;
    st.visual = k;
    // nos fluxos, se o resultado for truncado, devem sobrar os maiores pares origem → destino
    if (k === 'fluxos' && M.dims.length >= 2 && !(st.ordem?.por === 'valor' && st.ordem.dir === 'desc')) {
      st.ordem = {por: 'valor', indice: Math.min(st.grafico_metrica || 0, M.mets.length - 1), dir: 'desc'}; confirmar(); return;
    }
    confirmar(true, false); renderResultado();
  };
  const sel = $('#sel-metrica-grafico'); sel.innerHTML = '';
  if (M.mets.length > 1 && !['tabela', 'cartoes', 'dispersao'].includes(atual)) {
    sel.hidden = false;
    M.mets.forEach((m, j) => sel.append(E('option', {value: j, selected: (st.grafico_metrica || 0) === j}, m.rotulo)));
  } else sel.hidden = true;
}

function renderCartoes(M, area) {
  const c = E('div', {class: 'cards'});
  M.mets.forEach((m, j) => {
    const [v, f] = M.tg ? M.valor(j, M.tg, {rt: M.tg, ct: M.tg}) : [null, null];
    c.append(E('div', {class: 'card', title: dicaMet(M, j)}, E('div', {class: 'r'}, rotuloMet(M, j).replace(/\s*\(%\)\s*$/, '')),
      E('div', {class: 'v'}, v === null ? '—' : fmtNumero(v, f) + (f === 'taxa' ? '%' : ''))));
  });
  if (M.dims.length) c.append(E('div', {class: 'card'}, E('div', {class: 'r'}, 'Grupos'), E('div', {class: 'v'}, NF0.format(M.porTipo.d.length))));
  area.append(c);
}

function renderTabela(M, area) {
  const mat = matriz(M);
  if (mat.colunasTruncadas) $('#avisos').textContent += ` Mostrando 300 de ${NF0.format(M.colOrdem.length)} colunas.`;
  const tab = E('table', {class: 'res'});
  const thead = E('thead'), tbody = E('tbody'), tfoot = E('tfoot');
  const seta = (j) => st.ordem && st.ordem.por === 'valor' && st.ordem.indice === j ? (st.ordem.dir === 'desc' ? ' ▾' : ' ▴') : '';
  for (const linha of mat.cab) {
    const tr = E('tr');
    for (const c of linha) {
      const th = E('th', {colspan: c.span > 1 ? c.span : null, class: [c.num ? 'num' : '', c.total ? 'total' : '', c.ord !== undefined ? 'ord' : '', c.dim ? 'clicavel' : ''].join(' ').trim() || null,
                          title: [c.dica, c.ord !== undefined ? '(clique para ordenar por este valor)' : (c.dim ? '(clique para detalhar ou filtrar)' : null)].filter(Boolean).join('\n') || null}, c.t + (c.ord !== undefined ? seta(c.ord) : ''));
      if (c.ord !== undefined) th.addEventListener('click', () => ordenarPorValor(c.ord));
      if (c.dim) th.addEventListener('click', (e) => menuDim(M, c.dim.i, c.dim.ln, e.currentTarget));
      tr.append(th);
    }
    thead.append(tr);
  }
  const celTd = (c) => {
    if (c.dim) { const td = E('td', {class: 'dim clicavel', title: c.t}, c.t); td.addEventListener('click', (e) => menuDim(M, c.dim.i, c.dim.ln, e.currentTarget)); return td; }
    if (c.num) {
      const td = E('td', {class: 'num' + (c.total ? ' total' : '') + (c.alvo ? ' clicavel' : '')}, fmtNumero(c.v, c.f));
      if (c.alvo) td.addEventListener('click', (e) => menuValor(M, c.alvo, e.currentTarget));
      return td;
    }
    return E('td', {colspan: c.span > 1 ? c.span : null}, c.t);
  };
  const ini = pagina * POR_PAGINA, fim = imprimindo ? mat.corpo.length : Math.min(mat.corpo.length, ini + POR_PAGINA);
  for (let k = imprimindo ? 0 : ini; k < fim; k++) tbody.append(E('tr', {}, mat.corpo[k].map(celTd)));
  for (const linha of mat.rodape) tfoot.append(E('tr', {}, linha.map(celTd)));
  tab.append(thead, tbody, tfoot); area.append(tab);
  if (!imprimindo) paginacao(mat.corpo.length);
}

function ordenarPorValor(j) {
  const a = st.ordem;
  st.ordem = !a || a.por !== 'valor' || a.indice !== j ? {por: 'valor', indice: j, dir: 'desc'} : (a.dir === 'desc' ? {por: 'valor', indice: j, dir: 'asc'} : null);
  confirmar();
}

// ------------------------------------------------------------------ gráficos (ECharts)
const cssVar = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const paleta = () => Array.from({length: 8}, (_x, i) => cssVar(`--serie-${i + 1}`));
const ADITIVAS = new Set(['registros', 'soma', 'contagem']);
function aditiva(M, j) {
  const s = M.valoresSpec[j] || {};
  if ((s.mostrar || 'valor') !== 'valor') return false;
  if (s.tipo === 'metrica') return ADITIVAS.has(FATO.metricas.find(m => m.id === s.id)?.tipo);
  return ADITIVAS.has(s.tipo);
}

let echartsPromessa = null;
function carregarECharts() {
  if (window.echarts) return Promise.resolve(window.echarts);
  if (!echartsPromessa) echartsPromessa = new Promise((ok, erro) => {
    const s = document.createElement('script'); s.src = '/static/vendor/echarts.min.js';
    s.onload = () => ok(window.echarts); s.onerror = () => erro(new Error('não foi possível carregar a biblioteca de gráficos'));
    document.head.append(s);
  });
  return echartsPromessa;
}

function seriesDoModelo(M, visual) {
  // categorias = combinações das linhas; séries = combinações das colunas (ou várias métricas de mesmo formato)
  const j0 = Math.min(st.grafico_metrica || 0, M.mets.length - 1);
  const cats = M.linOrdem.map(kr => { const ln = M.linMapa.get(kr); return Array.from({length: M.nL}, (_x, i) => M.txt(ln, i)).join(' · '); });
  const refs = M.linOrdem.map(kr => M.linMapa.get(kr));
  const series = [];
  const aviso = [];
  if (M.nC) {
    let cols = M.colOrdem;
    const nomes = cols.map(kc => { const ln = M.colMapa.get(kc); return Array.from({length: M.nC}, (_x, c) => M.txt(ln, M.nL + c)).join(' · '); });
    const dados = cols.map(kc => M.linOrdem.map(kr => M.valor(j0, M.cel.get(kr + '#' + kc), {rt: M.totLin.get(kr), ct: M.totCol.get(kc)})[0]));
    if (cols.length > 8) {
      if (aditiva(M, j0)) {
        const outros = M.linOrdem.map((_k, i) => dados.slice(7).reduce((s, d) => s + (d[i] || 0), 0));
        dados.splice(7, dados.length, outros); nomes.splice(7, nomes.length, `Outros (${cols.length - 7})`);
      } else { dados.splice(8); nomes.splice(8); aviso.push(`Mostrando 8 de ${cols.length} séries (a métrica não pode ser somada em “Outros”).`); }
    }
    nomes.forEach((n, s) => series.push({nome: n, dados: dados[s]}));
    return {cats, refs, series, formato: M.valoresSpec[j0]?.mostrar && M.valoresSpec[j0].mostrar !== 'valor' ? 'pct' : M.mets[j0].formato, metrica: j0, aviso};
  }
  const mesmas = M.mets.length > 1 && M.mets.every(m => m.formato === M.mets[0].formato) && !['pizza', 'dispersao', 'mapa'].includes(visual);
  const js = mesmas ? M.mets.map((_m, j) => j).slice(0, 8) : [j0];
  for (const j of js) series.push({nome: rotuloMet(M, j), dados: refs.map(ln => M.valor(j, ln, {rt: ln, ct: M.tg})[0])});
  return {cats, refs, series, formato: M.valoresSpec[js[0]]?.mostrar && M.valoresSpec[js[0]].mostrar !== 'valor' ? 'pct' : M.mets[js[0]].formato, metrica: js[0], aviso};
}

async function renderGrafico(M, area, visual) {
  const caixa = E('div', {class: 'grafico'});
  area.append(caixa);
  let ec;
  try { ec = await carregarECharts(); } catch (e) { caixa.textContent = e.message; return; }
  if (ultimo !== M.r) return;   // outra consulta chegou enquanto carregava
  const S = seriesDoModelo(M, visual);
  if (S.aviso.length) $('#avisos').textContent += ' ' + S.aviso.join(' ');
  const cores = paleta();
  const texto = cssVar('--texto'), suave = cssVar('--suave'), borda = cssVar('--borda'), sup = cssVar('--superficie');
  const fmt = (v) => fmtNumero(v, S.formato);
  const base = {
    color: cores, backgroundColor: 'transparent', animationDuration: 300,
    textStyle: {fontFamily: cssVar('--font') || 'system-ui, sans-serif', color: texto},
    tooltip: {backgroundColor: sup, borderColor: borda, textStyle: {color: texto}, valueFormatter: fmt, confine: true},
    legend: S.series.length > 1 ? {type: 'scroll', top: 0, textStyle: {color: texto}, icon: 'roundRect', itemWidth: 12, itemHeight: 12} : undefined,
    grid: {left: 12, right: 24, top: S.series.length > 1 ? 40 : 16, bottom: 12, containLabel: true},
  };
  const eixoValor = {type: 'value', axisLabel: {color: suave, formatter: (v) => fmtNumero(v, S.formato === 'pct' ? 'pct' : (S.formato === 'data' ? 'inteiro' : 'compacto'))},
                     splitLine: {lineStyle: {color: borda, width: 1}}, axisLine: {show: false}};
  const eixoCat = {type: 'category', data: S.cats, axisLabel: {color: suave, hideOverlap: true}, axisLine: {lineStyle: {color: borda}}, axisTick: {show: false}};
  let opcao;
  const temporal = M.dims[0] && (VARS.get(M.dims[0].var)?.tipo === 'date' || VARS.get(M.dims[0].var)?.classe === 'temporal');

  if (visual === 'barras' || visual === 'empilhadas') {
    const horizontal = !temporal && S.cats.length > 12;
    const pilha = visual === 'empilhadas';
    if (pilha && !aditiva(M, S.metrica) && S.series.length > 1) $('#avisos').textContent += ' Atenção: empilhar só faz sentido para contagens e somas.';
    const raio = horizontal ? [0, 4, 4, 0] : [4, 4, 0, 0];
    opcao = {...base,
      tooltip: {...base.tooltip, trigger: 'axis', axisPointer: {type: 'shadow'}},
      xAxis: horizontal ? eixoValor : eixoCat, yAxis: horizontal ? {...eixoCat, inverse: true} : eixoValor,
      series: S.series.map((s, i) => ({name: s.nome, type: 'bar', data: s.dados, stack: pilha ? 'total' : undefined, barMaxWidth: 28,
        itemStyle: {borderRadius: pilha ? 0 : raio, borderColor: sup, borderWidth: pilha ? 1 : 0},
        label: !pilha && S.series.length === 1 && S.cats.length <= 15 ? {show: true, position: horizontal ? 'right' : 'top', color: suave, formatter: (p) => fmt(p.value)} : undefined,
        emphasis: {focus: 'series'}})),
      dataZoom: S.cats.length > 40 ? [{type: 'slider', [horizontal ? 'yAxisIndex' : 'xAxisIndex']: 0, end: Math.min(100, 4000 / S.cats.length), height: horizontal ? undefined : 18, width: horizontal ? 18 : undefined, right: horizontal ? 4 : undefined}] : undefined};
    if (horizontal) caixa.style.height = Math.max(420, Math.min(S.cats.length, 40) * 26 + 80) + 'px';
  } else if (visual === 'linhas' || visual === 'areas') {
    const pilha = visual === 'areas' && aditiva(M, S.metrica) && S.series.length > 1;
    opcao = {...base, tooltip: {...base.tooltip, trigger: 'axis', axisPointer: {type: 'line', lineStyle: {color: suave}}},
      xAxis: {...eixoCat, boundaryGap: false}, yAxis: eixoValor,
      series: S.series.map(s => ({name: s.nome, type: 'line', data: s.dados, lineStyle: {width: 2}, symbolSize: 8, showSymbol: S.cats.length <= 30,
        stack: pilha ? 'total' : undefined, areaStyle: visual === 'areas' ? {opacity: pilha ? 0.85 : 0.18} : undefined,
        endLabel: S.series.length > 1 && S.series.length <= 4 && !pilha ? {show: true, color: suave, formatter: (p) => p.seriesName, distance: 6} : undefined,
        emphasis: {focus: 'series'}})),
      dataZoom: S.cats.length > 60 ? [{type: 'slider', xAxisIndex: 0, height: 18}] : undefined};
    if (S.series.length > 1 && S.series.length <= 4 && !pilha) opcao.grid.right = 110;
  } else if (visual === 'pizza') {
    if (!aditiva(M, S.metrica)) { caixa.append(E('div', {class: 'vazio'}, 'A pizza mostra partes de um todo: use uma contagem ou soma (sem percentual).')); return; }
    // com dimensão em Colunas, cada fatia é o total da linha (não a primeira coluna)
    const valorFatia = (i) => (M.nC ? M.bruto(S.metrica, M.totLin.get(M.linOrdem[i])) : S.series[0].dados[i]) || 0;
    const pares = S.cats.map((c, i) => ({name: c, value: valorFatia(i), ref: S.refs[i]})).sort((a, b) => b.value - a.value);
    const fatias = pares.slice(0, 6);
    if (pares.length > 6) fatias.push({name: `Outros (${pares.length - 6})`, value: pares.slice(6).reduce((s, p) => s + p.value, 0)});
    const total = fatias.reduce((s, p) => s + p.value, 0);
    opcao = {...base, color: [...cores.slice(0, 6), cssVar('--outros')], legend: {type: 'scroll', orient: 'vertical', right: 0, top: 'middle', textStyle: {color: texto}},
      tooltip: {...base.tooltip, trigger: 'item', formatter: (p) => `${p.name}<br><b>${fmt(p.value)}</b> (${NF1.format(100 * p.value / total)}%)`},
      series: [{type: 'pie', radius: ['0%', '70%'], center: ['40%', '52%'], data: fatias, itemStyle: {borderColor: sup, borderWidth: 2},
                label: {color: texto, formatter: (p) => `${NF1.format(p.percent)}%`}}]};
    $('#avisos').textContent += pares.length > 6 ? ' A pizza mostra as 6 maiores partes e agrupa o resto em “Outros”; para comparar muitas partes, use Barras.' : '';
  } else if (visual === 'dispersao') {
    if (M.mets.length < 2) { caixa.append(E('div', {class: 'vazio'}, 'A dispersão precisa de duas métricas em Valores (eixo X = primeira, eixo Y = segunda).')); return; }
    const fx = M.mets[0].formato, fy = M.mets[1].formato;
    const pts = S.refs.map((ln, i) => ({value: [M.valor(0, ln, {rt: ln, ct: M.tg})[0], M.valor(1, ln, {rt: ln, ct: M.tg})[0]], name: S.cats[i], ref: ln}));
    opcao = {...base, legend: undefined,
      tooltip: {...base.tooltip, trigger: 'item', formatter: (p) => `${p.name}<br>${rotuloMet(M, 0)}: <b>${fmtNumero(p.value[0], fx)}</b><br>${rotuloMet(M, 1)}: <b>${fmtNumero(p.value[1], fy)}</b>`},
      xAxis: {...eixoValor, name: rotuloMet(M, 0), nameLocation: 'middle', nameGap: 28, nameTextStyle: {color: suave}, axisLabel: {color: suave, formatter: (v) => fmtNumero(v, 'compacto')}},
      yAxis: {...eixoValor, name: rotuloMet(M, 1), nameTextStyle: {color: suave}, axisLabel: {color: suave, formatter: (v) => fmtNumero(v, 'compacto')}},
      series: [{type: 'scatter', data: pts, symbolSize: 10, itemStyle: {color: cores[0], borderColor: sup, borderWidth: 2, opacity: 0.85}}]};
    opcao.grid.bottom = 36;
  } else if (visual === 'mapa') {
    const v0 = VARS.get(M.dims[0].var);
    if (!v0?.geo) { caixa.append(E('div', {class: 'vazio'}, 'O mapa precisa de um município (residência ou estabelecimento) ou de uma UF como primeira dimensão em Linhas.')); return; }
    const nivel = ['municipio', 'grupo_municipio'].includes(v0.geo) ? 'municipio' : 'UF';
    caixa.append(E('div', {class: 'vazio'}, E('span', {class: 'giro'}), ' carregando malha do IBGE…'));
    let malha;
    try { malha = await malhaGeo(ec, nivel); } catch (e) { caixa.innerHTML = ''; caixa.append(E('div', {class: 'vazio'}, e.message)); return; }
    if (ultimo !== M.r) return;
    caixa.innerHTML = '';
    if (M.nL > 1) $('#avisos').textContent += ' O mapa usa só a primeira dimensão das linhas (as demais são somadas apenas se a métrica for aditiva).';
    const ufIbge = Object.fromEntries((FATO.recorte?.uf?.valores || []).map(u => [u.c, String(u.ibge)]));
    const porArea = new Map();
    let gruposSomados = [];
    if (v0.geo === 'grupo_municipio') {
      // região de saúde, macrorregião etc.: cada município recebe a cor do seu grupo
      try { await centroides(ec, v0); } catch (e) { caixa.innerHTML = ''; caixa.append(E('div', {class: 'vazio'}, e.message)); return; }
      const G = gruposCache[v0.id], porGrupo = new Map();
      S.refs.forEach((ln, i) => {   // várias linhas por grupo (outras dimensões): soma
        const k = String(M.cod(ln, 0)), v = S.series[0].dados[i], ant = porGrupo.get(k);
        porGrupo.set(k, {value: ant && v !== null ? (ant.value || 0) + v : (ant ? ant.value : v), rotulo: M.txt(ln, 0), ref: ln});
      });
      gruposSomados = [...porGrupo.values()].map(d => d.value);
      for (const [mun, g] of G.membros) {
        const d = porGrupo.get(String(g)), area_ = malha.porSeis.get(mun.padStart(6, '0'));
        if (d && area_) porArea.set(area_, {name: area_, ...d});
      }
    }
    if (v0.geo !== 'grupo_municipio') S.refs.forEach((ln, i) => {
      const c = M.cod(ln, 0); if (c === null || c === undefined) return;
      const area_ = nivel === 'municipio' ? malha.porSeis.get(String(c).padStart(6, '0').slice(0, 6)) : (v0.geo === 'uf_sigla' ? ufIbge[c] : String(c));
      if (!area_) return;
      const v = S.series[0].dados[i];
      const ant = porArea.get(area_);
      porArea.set(area_, {name: area_, value: ant && v !== null ? (ant.value || 0) + v : v, rotulo: M.txt(ln, 0), ref: ln});
    });
    const valores = v0.geo === 'grupo_municipio' ? gruposSomados.filter(v => v !== null && v !== undefined)
                                                 : [...porArea.values()].map(d => d.value).filter(v => v !== null && v !== undefined);
    const seq = Array.from({length: 7}, (_x, i) => cssVar(`--seq-${i + 1}`));
    // classes por quantis (cada cor com ~o mesmo número de áreas): com contagens muito assimétricas
    // (capitais × pequenos municípios) uma escala linear pinta quase tudo da mesma cor
    const ord = [...valores].sort((a, b) => a - b);
    const cortes = [...new Set(Array.from({length: 6}, (_x, i) => ord[Math.floor((i + 1) * ord.length / 7)]).filter(x => x !== undefined))];
    const fmtL = (v) => fmtNumero(v, S.formato === 'pct' ? 'pct' : (S.formato === 'inteiro' ? 'inteiro' : 'compacto'));
    const limites = [ord[0], ...cortes, ord[ord.length - 1]];
    const pecas = [];
    for (let k = 0; k < limites.length - 1; k++) {
      const lo = limites[k], hi = limites[k + 1];
      if (k > 0 && lo === hi) continue;
      pecas.push({min: lo, max: hi, label: `${fmtL(lo)} – ${fmtL(hi)}`, color: seq[Math.round(k * 6 / Math.max(1, limites.length - 2))]});
    }
    opcao = {...base, legend: undefined,
      tooltip: {...base.tooltip, trigger: 'item', formatter: (p) => p.data ? `${p.data.rotulo}<br><b>${fmt(p.data.value)}</b>` : `${malha.nomes.get(p.name) || p.name}<br>sem registros`},
      visualMap: valores.length > 1 ? {type: 'piecewise', pieces: pecas, left: 8, bottom: 8, textStyle: {color: suave}, itemWidth: 14, itemHeight: 10}
                                    : {type: 'continuous', min: 0, max: Math.max(1, ...valores), inRange: {color: seq}, show: false},
      series: [{type: 'map', map: `br_${nivel}`, roam: true, nameProperty: 'codarea', data: [...porArea.values()],
                itemStyle: {areaColor: cssVar('--sem-dado'), borderColor: sup, borderWidth: nivel === 'municipio' ? 0.2 : 0.8},
                emphasis: {label: {show: false}, itemStyle: {areaColor: cssVar('--serie-2')}}, select: {disabled: true}}]};
    caixa.style.height = '560px';
  }
  grafico = ec.init(caixa, null, {renderer: 'svg'});
  grafico.setOption(opcao);
  grafico.on('click', (p) => {
    const ref = p.data?.ref || (p.componentType === 'series' && p.dataIndex !== undefined && visual !== 'pizza' && visual !== 'mapa' ? S.refs[p.dataIndex] : null);
    if (!ref) return;
    const ancora = E('span', {style: `position:fixed; left:${p.event.event.clientX}px; top:${p.event.event.clientY}px; width:1px; height:1px`});
    document.body.append(ancora);
    menuDim(M, 0, ref, ancora);
    setTimeout(() => ancora.remove(), 0);
  });
}

const malhas = {};
async function malhaGeo(ec, nivel) {
  if (!malhas[nivel]) {
    const r = await fetch(`/api/geo/${nivel}`);
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).erro || 'malha indisponível');
    const gj = await r.json();
    ec.registerMap(`br_${nivel}`, gj);
    const porSeis = new Map(), nomes = new Map(), centro = new Map();
    for (const f of gj.features) { const c = f.properties.codarea; porSeis.set(c.slice(0, 6), c); centro.set(c, centroideGeom(f.geometry)); }
    for (const u of FATO.recorte?.uf?.valores || []) nomes.set(String(u.ibge), u.r);
    malhas[nivel] = {porSeis, nomes, centro};
  }
  return malhas[nivel];
}
window.addEventListener('resize', () => grafico?.resize());

// ------------------------------------------------------------------ pirâmide etária
// Sexo × idade: barras horizontais, masculino à esquerda e feminino à direita, idades de baixo para cima.
const ehSexo = (id) => /:(pa_)?sexo$/.test(id || '');
const ehIdade = (v) => v && !v.id.includes('/') && (/^faixa et[áa]ria/i.test(v.rotulo) || /:idade_anos$/.test(v.id));
function varsPiramide() {
  const vs = FATO.vars.filter(v => !v.oculta);
  const sexo = vs.find(v => ehSexo(v.id));
  const idade = vs.find(v => ehIdade(v) && /^faixa et[áa]ria/i.test(v.rotulo)) || vs.find(ehIdade);
  return sexo && idade ? {sexo: sexo.id, idade: idade.id} : null;
}
function montarPiramide() {
  const p = varsPiramide();
  if (!p) { toast('Esta tabela não tem sexo e idade'); return; }
  st.linhas = [{var: p.idade}]; st.colunas = [{var: p.sexo}];
  if (!st.valores.length) st.valores = valoresPadrao();
  st.ordem = null;
  st.visual = 'piramide';
  confirmar();
}
function ladoSexo(cod, rot) {
  const c = String(cod ?? '').toUpperCase(), r = String(rot ?? '');
  if (c === 'M' || c === '1' || /^masc/i.test(r)) return 'M';
  if (c === 'F' || c === '3' || /^fem/i.test(r)) return 'F';
  return null;
}

async function renderPiramide(M, area) {
  const iS = M.dims.findIndex(d => ehSexo(d.var));
  if (M.dims.length !== 2 || iS < 0) {
    const pode = varsPiramide();
    area.append(E('div', {class: 'vazio'}, E('h3', {}, 'Pirâmide etária'),
      'Use exatamente duas dimensões: sexo e idade ou faixa etária (por exemplo, faixa etária em Linhas e sexo em Colunas). Para recortar por outra variável, use Filtros.',
      pode ? E('div', {style: 'margin-top:12px'}, E('button', {class: 'primario', onclick: montarPiramide}, 'Montar pirâmide por faixa etária e sexo')) : null));
    return;
  }
  const iA = 1 - iS;
  const j = Math.min(st.grafico_metrica || 0, M.mets.length - 1);
  if (!aditiva(M, j)) $('#avisos').textContent += ' A pirâmide faz sentido com contagens ou somas.';
  const faixas = new Map();   // código da idade → {rot, M, F}
  let fora = 0, ignorada = 0;
  const codSexo = {};
  for (const ln of M.porTipo.d) {
    const lado = ladoSexo(M.cod(ln, iS), M.txt(ln, iS)), v = M.bruto(j, ln) || 0;
    if (!lado) { fora += v; continue; }
    codSexo[lado] = M.cod(ln, iS);
    const k = M.cod(ln, iA);
    if (k === null || k === undefined || /ignorad|sem informa/i.test(M.txt(ln, iA))) { ignorada += v; continue; }
    const f = faixas.get(k) || {cod: k, rot: M.txt(ln, iA), M: 0, F: 0};
    f[lado] += v; faixas.set(k, f);
  }
  const num = (x) => (x === null || x === undefined || x === '' ? Infinity : (isNaN(Number(x)) ? x : Number(x)));
  const lista = [...faixas.values()].sort((a, b) => { const x = num(a.cod), y = num(b.cod); return x < y ? -1 : x > y ? 1 : 0; });
  const total = lista.reduce((s, f) => s + f.M + f.F, 0);
  if (fora) $('#avisos').textContent += ` Fora da pirâmide (sexo ignorado ou sem informação): ${fmtNumero(fora, M.mets[j].formato)}.`;
  if (ignorada) $('#avisos').textContent += ` Fora da pirâmide (idade ignorada): ${fmtNumero(ignorada, M.mets[j].formato)}.`;
  $('#avisos').textContent += ' Percentuais sobre o total da pirâmide.';
  if (!lista.length) { area.append(E('div', {class: 'vazio'}, 'Sem valores de sexo masculino ou feminino.')); return; }
  const caixa = E('div', {class: 'grafico'});
  caixa.style.height = Math.max(420, lista.length * (lista.length > 30 ? 12 : 30) + 90) + 'px';
  area.append(caixa);
  let ec;
  try { ec = await carregarECharts(); } catch (e) { caixa.textContent = e.message; return; }
  if (ultimo !== M.r) return;
  const cores = paleta(), texto = cssVar('--texto'), suave = cssVar('--suave'), borda = cssVar('--borda'), sup = cssVar('--superficie');
  const fmt = (v) => fmtNumero(Math.abs(v), M.mets[j].formato);
  const pct = (v) => (total ? NF1.format(100 * Math.abs(v) / total) + '%' : '—');
  const maior = Math.max(...lista.map(f => Math.max(f.M, f.F))) || 1;
  const rotulos = lista.length <= 25;
  const serie = (nome, lado, sinal, cor) => ({name: nome, type: 'bar', stack: 'p', barCategoryGap: '12%', data: lista.map(f => ({value: sinal * f[lado], ref: f})),
    itemStyle: {color: cor, borderRadius: sinal < 0 ? [4, 0, 0, 4] : [0, 4, 4, 0]},
    label: rotulos ? {show: true, position: sinal < 0 ? 'left' : 'right', color: suave, formatter: (p) => pct(p.value)} : undefined,
    emphasis: {focus: 'series'}});
  const opcao = {
    color: [cores[0], cores[1]], backgroundColor: 'transparent', animationDuration: 300,
    textStyle: {fontFamily: cssVar('--font') || 'system-ui, sans-serif', color: texto},
    legend: {top: 0, textStyle: {color: texto}, icon: 'roundRect', itemWidth: 12, itemHeight: 12, formatter: (n) => `${n} (% do total)`},
    tooltip: {trigger: 'axis', axisPointer: {type: 'shadow'}, backgroundColor: sup, borderColor: borda, textStyle: {color: texto}, confine: true,
      formatter: (ps) => `${ps[0].name}<br>` + ps.map(p => `${p.marker}${p.seriesName}: <b>${fmt(p.value)}</b> (${pct(p.value)} do total)`).join('<br>')},
    grid: {left: 12, right: 24, top: 36, bottom: 12, containLabel: true},
    xAxis: {type: 'value', min: -maior * 1.12, max: maior * 1.12, axisLabel: {color: suave, formatter: (v) => fmtNumero(Math.abs(v), 'compacto')},
            splitLine: {lineStyle: {color: borda, width: 1}}},
    yAxis: {type: 'category', data: lista.map(f => f.rot), axisTick: {show: false}, axisLine: {lineStyle: {color: borda}},
            axisLabel: {color: suave, hideOverlap: true}},
    series: [serie('Masculino', 'M', -1, cores[0]), serie('Feminino', 'F', 1, cores[1])]};
  grafico = ec.init(caixa, null, {renderer: 'svg'});
  grafico.setOption(opcao);
  grafico.on('click', (p) => {
    const f = p.data?.ref; if (!f) return;
    const sexoCod = codSexo[p.seriesName === 'Masculino' ? 'M' : 'F'];
    verRegistros([{var: M.dims[iA].var, valor: f.cod}, {var: M.dims[iS].var, valor: sexoCod}], `${f.rot} · ${p.seriesName}`);
  });
}

// ------------------------------------------------------------------ fluxos (origem → destino)
// Duas primeiras dimensões = origem (ex.: município de residência) e destino (ex.: município do
// estabelecimento). Responde: quanto cada lugar resolve sozinho, para onde vão e quem atrai.
const NIVEIS_FLUXO = [['', 'Município'], ['/regiao_saude_codigo', 'Região de saúde'],
                      ['/macrorregiao_saude_codigo', 'Macrorregião de saúde'], ['/uf_sigla', 'UF']];
const prefixoRd = () => (VARS.has(`${FATO.id}:munic_res`) ? '' : VARS.has(`${FATO.id}:@rd/munic_res`) ? '@rd/' : null);
function idsFluxo(suf) {
  const p = prefixoRd(); if (p === null) return null;
  const o = `${FATO.id}:${p}munic_res${suf}`, d = `${FATO.id}:${p}munic_mov${suf}`;
  return VARS.has(o) && VARS.has(d) ? [o, d] : null;
}
function montarFluxo(suf = '') {
  const ids = idsFluxo(suf);
  if (!ids) { toast('Esta tabela não tem município de residência e do estabelecimento'); return; }
  st.linhas = [{var: ids[0]}, {var: ids[1]}]; st.colunas = [];
  if (!st.valores.length) st.valores = valoresPadrao();
  st.ordem = {por: 'valor', indice: 0, dir: 'desc'};   // se truncar, ficam os maiores fluxos
  st.visual = 'fluxos';
  confirmar();
}
const nivelAtualFluxo = (M) => {
  for (const [suf] of NIVEIS_FLUXO) { const ids = idsFluxo(suf); if (ids && M.dims[0]?.var === ids[0] && M.dims[1]?.var === ids[1]) return suf; }
  return null;
};
// origem e destino são "o mesmo lugar" quando são o mesmo tipo de código (residência × estabelecimento do mesmo nível)
const comparaveis = (a, b) => a.replace(/munic_res/, '#') === b.replace(/munic_mov/, '#') || a.replace(/munic_mov/, '#') === b.replace(/munic_res/, '#');

function dadosFluxo(M) {
  const j = Math.min(st.grafico_metrica || 0, M.mets.length - 1);
  const mesmoNivel = comparaveis(M.dims[0].var, M.dims[1].var);
  const pares = new Map();
  for (const ln of M.porTipo.d) {
    const o = M.cod(ln, 0), d = M.cod(ln, 1), v = M.bruto(j, ln) || 0;
    const k = JSON.stringify([o, d]);
    const p = pares.get(k);
    if (p) p.v += v; else pares.set(k, {o, d, ro: M.txt(ln, 0), rd: M.txt(ln, 1), v, ref: ln});
  }
  const lista = [...pares.values()];
  const proprio = (p) => mesmoNivel && p.o !== null && String(p.o) === String(p.d);
  const somaPor = (campo, filtro) => { const m = new Map(); for (const p of lista) if (filtro(p)) { const x = m.get(p[campo]) || {cod: p[campo], rot: campo === 'o' ? p.ro : p.rd, v: 0}; x.v += p.v; m.set(p[campo], x); } return m; };
  const totOrigem = somaPor('o', () => true), totDestino = somaPor('d', () => true);
  const saidas = somaPor('o', p => !proprio(p)), entradas = somaPor('d', p => !proprio(p));
  const total = M.tg ? (M.bruto(j, M.tg) || 0) : lista.reduce((s, p) => s + p.v, 0);
  const local = lista.filter(proprio).reduce((s, p) => s + p.v, 0);
  return {j, lista, proprio, mesmoNivel, totOrigem, totDestino, saidas, entradas, total, local,
          externos: lista.filter(p => !proprio(p)).sort((a, b) => b.v - a.v)};
}

async function renderFluxos(M, area) {
  if (M.dims.length < 2) {
    area.append(E('div', {class: 'vazio'}, E('h3', {}, 'Fluxos de atendimento'),
      'Coloque a origem e o destino como as duas primeiras dimensões (ex.: Município de residência e Município do estabelecimento).',
      prefixoRd() !== null ? E('div', {style: 'margin-top:12px'}, E('button', {class: 'primario', onclick: () => montarFluxo('')}, 'Montar fluxo residência → atendimento')) : null));
    return;
  }
  if (!aditiva(M, Math.min(st.grafico_metrica || 0, M.mets.length - 1))) $('#avisos').textContent += ' Fluxos fazem sentido com contagens ou somas.';
  if (M.dims.length > 2) $('#avisos').textContent += ' As dimensões além das duas primeiras são somadas.';
  const F = dadosFluxo(M);
  const fmt = (v) => fmtNumero(v, M.mets[F.j].formato);
  const pct = (a, b) => (b ? NF1.format(100 * a / b) + '%' : '—');

  // barra própria: nível, vista e quantidade
  const nivel = nivelAtualFluxo(M);
  const barra = E('div', {class: 'barra-fluxo'});
  if (nivel !== null) {
    barra.append(E('span', {class: 'rotulo-mini'}, 'Nível'), E('div', {class: 'visual'}, NIVEIS_FLUXO.filter(([s]) => idsFluxo(s)).map(([s, n]) =>
      E('button', {type: 'button', class: s === nivel ? 'ativo' : '', onclick: () => montarFluxo(s)}, n))));
  }
  const vista = st.fluxo_vista || 'mapa';
  barra.append(E('span', {class: 'rotulo-mini'}, 'Vista'), E('div', {class: 'visual'}, [['mapa', 'Mapa de fluxos'], ['sankey', 'Diagrama']].map(([k, n]) =>
    E('button', {type: 'button', class: k === vista ? 'ativo' : '', onclick: () => { st.fluxo_vista = k; confirmar(true, false); renderResultado(); }}, n))));
  const nMax = st.fluxo_n || 300;
  barra.append(E('span', {class: 'rotulo-mini'}, 'Fluxos no mapa'), E('select', {onchange: (e) => { st.fluxo_n = Number(e.target.value); confirmar(true, false); renderResultado(); }},
    [50, 100, 300, 1000, 3000].map(n => E('option', {value: n, selected: n === nMax}, `${n} maiores`))));
  area.append(barra);

  // indicadores
  const cards = E('div', {class: 'cards'});
  const card = (r, v, nota) => E('div', {class: 'card'}, E('div', {class: 'r'}, r), E('div', {class: 'v'}, v), nota ? E('div', {class: 'nota'}, nota) : null);
  cards.append(card(M.mets[F.j].rotulo, fmt(F.total)));
  if (F.mesmoNivel) {
    cards.append(card('Atendidos no próprio local de residência', pct(F.local, F.total), fmt(F.local)),
                 card('Atendidos fora', pct(F.total - F.local, F.total), fmt(F.total - F.local)));
  }
  cards.append(card('Pares origem → destino com fluxo', NF0.format(F.externos.length), F.mesmoNivel ? 'sem contar o próprio local' : ''));
  area.append(cards);

  const grade = E('div', {class: 'grade-fluxo'});
  const caixa = E('div', {class: 'grafico'});
  const lado = E('div', {class: 'rankings'});
  grade.append(E('div', {}, caixa, E('p', {class: 'nota', id: 'legenda-fluxo'})), lado);
  area.append(grade);

  // rankings (clique = ver registros do par / do lugar)
  const ranking = (titulo, linhas, colunas) => E('div', {class: 'ranking'}, E('h4', {}, titulo),
    E('table', {class: 'res'}, E('thead', {}, E('tr', {}, colunas.map((c, i) => E('th', {class: i ? 'num' : ''}, c)))),
      E('tbody', {}, linhas.map(l => { const tr = E('tr', {class: l.acao ? 'clicavel' : '', title: l.acao ? 'Ver registros' : ''}, l.cel.map((c, i) => E('td', {class: i ? 'num' : 'dim'}, c))); if (l.acao) tr.addEventListener('click', l.acao); return tr; }))));
  const verPar = (p) => () => verRegistros([{var: M.dims[0].var, valor: p.o}, {var: M.dims[1].var, valor: p.d}], `${p.ro} → ${p.rd}`);
  const polos = [...F.entradas.values()].sort((a, b) => b.v - a.v).slice(0, 10);
  lado.append(ranking('Polos de atração (recebem de fora)', polos.map(x => ({cel: [x.rot, fmt(x.v), pct(x.v, F.totDestino.get(x.cod)?.v)]})), [rotuloDim(M.dims[1]), 'De fora', '% do atendido']));
  const minimo = Math.max(10, F.total / 5000);
  const evasoes = [...F.saidas.values()].filter(x => (F.totOrigem.get(x.cod)?.v || 0) >= minimo).sort((a, b) => b.v - a.v).slice(0, 10);
  lado.append(ranking('Maior evasão (atendidos fora)', evasoes.map(x => ({cel: [x.rot, fmt(x.v), pct(x.v, F.totOrigem.get(x.cod)?.v)]})), [rotuloDim(M.dims[0]), 'Fora', '% dos residentes']));
  lado.append(ranking('Maiores fluxos', F.externos.slice(0, 10).map(p => ({cel: [`${p.ro} → ${p.rd}`, fmt(p.v), pct(p.v, F.totOrigem.get(p.o)?.v)], acao: verPar(p)})), ['Origem → destino', 'Valor', '% da origem']));

  let ec;
  try { ec = await carregarECharts(); } catch (e) { caixa.textContent = e.message; return; }
  if (ultimo !== M.r) return;
  const sup = cssVar('--superficie'), texto = cssVar('--texto'), suave = cssVar('--suave'), borda = cssVar('--borda');
  const c1 = cssVar('--serie-1'), c2 = cssVar('--serie-2');
  const tooltip = {backgroundColor: sup, borderColor: borda, textStyle: {color: texto}, confine: true};
  let opcao;
  const v0 = VARS.get(M.dims[0].var), v1 = VARS.get(M.dims[1].var);
  const geos = new Set(['municipio', 'uf_ibge', 'uf_sigla', 'grupo_municipio']);
  if (vista === 'mapa' && !(geos.has(v0?.geo) && geos.has(v1?.geo))) {
    caixa.append(E('div', {class: 'vazio'}, 'O mapa de fluxos precisa de lugares (município, região de saúde, macrorregião ou UF) na origem e no destino. Use o Diagrama.'));
    return;
  }
  if (vista === 'mapa') {
    caixa.append(E('div', {class: 'vazio'}, E('span', {class: 'giro'}), ' preparando o mapa…'));
    let centro0, centro1, base;
    try {
      const precisaMun = [v0.geo, v1.geo].some(g => g === 'municipio' || g === 'grupo_municipio');
      base = precisaMun ? 'municipio' : 'UF';
      await malhaGeo(ec, base);
      if ([v0.geo, v1.geo].some(g => g === 'uf_ibge' || g === 'uf_sigla')) await malhaGeo(ec, 'UF');
      centro0 = await centroides(ec, v0); centro1 = await centroides(ec, v1);
    } catch (e) { caixa.innerHTML = ''; caixa.append(E('div', {class: 'vazio'}, e.message)); return; }
    if (ultimo !== M.r) return;
    caixa.innerHTML = '';
    const linhas = [];
    for (const p of F.externos) {
      if (linhas.length >= nMax) break;
      const a = centro0(p.o), b = centro1(p.d);
      if (a && b && (a[0] !== b[0] || a[1] !== b[1])) linhas.push({p, coords: [a, b]});
    }
    const vmax = Math.max(1, ...linhas.map(l => l.p.v));
    const polosMapa = [...F.entradas.values()].map(x => ({x, c: centro1(x.cod)})).filter(z => z.c).sort((a, b) => b.x.v - a.x.v).slice(0, 60);
    const pmax = Math.max(1, ...polosMapa.map(z => z.x.v));
    // enquadra a área dos fluxos (bbox dos pontos) com folga
    // enquadra pelos fluxos que somam 85% do volume desenhado (os pequenos e distantes não afastam a vista)
    const volume = linhas.reduce((s, l) => s + l.p.v, 0);
    let acum = 0;
    const principais = linhas.filter(l => { const dentro = acum < 0.85 * volume; acum += l.p.v; return dentro; });
    const pts = [...principais.flatMap(l => l.coords), ...polosMapa.slice(0, 15).map(z => z.c)];
    let geo = {map: `br_${base}`, roam: true, itemStyle: {areaColor: cssVar('--sem-dado'), borderColor: sup, borderWidth: base === 'municipio' ? 0.2 : 0.8},
               emphasis: {disabled: true}, select: {disabled: true}, silent: true};
    if (pts.length) {
      // percentis 3–97%: poucos residentes de outros estados não devem afastar o enquadramento
      const q = (arr, f) => { const s = [...arr].sort((a, b) => a - b); return s[Math.min(s.length - 1, Math.max(0, Math.round(f * (s.length - 1))))]; };
      const xs = pts.map(p => p[0]), ys = pts.map(p => p[1]);
      const x0 = q(xs, 0.03), x1 = q(xs, 0.97), y0 = q(ys, 0.03), y1 = q(ys, 0.97);
      const dx = Math.max(0.6, x1 - x0), dy = Math.max(0.6, y1 - y0);
      geo = {...geo, center: [(x0 + x1) / 2, (y0 + y1) / 2], zoom: Math.max(1, Math.min(40, Math.min(45.2 / (dx * 1.8), 39.1 / (dy * 1.8))))};
    }
    opcao = {backgroundColor: 'transparent', tooltip: {...tooltip, trigger: 'item'}, geo,
      series: [
        {type: 'lines', coordinateSystem: 'geo', zlevel: 1, symbol: ['none', 'arrow'], symbolSize: 6,
         data: linhas.map(l => ({coords: l.coords, value: l.p.v, nome: `${l.p.ro} → ${l.p.rd}`, ref: l.p,
                                 lineStyle: {width: 0.6 + 7 * Math.sqrt(l.p.v / vmax), opacity: 0.25 + 0.5 * Math.sqrt(l.p.v / vmax)}})),
         lineStyle: {color: c1, curveness: 0.22},
         emphasis: {lineStyle: {opacity: 1, color: c1}},
         tooltip: {formatter: (q) => `${q.data.nome}<br><b>${fmt(q.data.value)}</b> (${pct(q.data.value, F.totOrigem.get(q.data.ref.o)?.v)} dos residentes da origem)`}},
        {type: 'scatter', coordinateSystem: 'geo', zlevel: 2,
         data: polosMapa.map(z => ({value: [...z.c, z.x.v], nome: z.x.rot, ref: z.x})),
         symbolSize: (v) => 5 + 26 * Math.sqrt(v[2] / pmax),
         itemStyle: {color: c2, opacity: 0.85, borderColor: sup, borderWidth: 1.5},
         tooltip: {formatter: (q) => `${q.data.nome}<br>recebe <b>${fmt(q.data.value[2])}</b> de fora (${pct(q.data.value[2], F.totDestino.get(q.data.ref.cod)?.v)} do que atende)`}},
      ]};
    caixa.style.height = '620px';
    $('#legenda-fluxo').textContent = `Linhas azuis: residência → local de atendimento, espessura proporcional ao volume (${NF0.format(linhas.length)} maiores fluxos de ${NF0.format(F.externos.length)}). `
      + 'Círculos laranja: polos, do tamanho dos pacientes recebidos de outros lugares. Roda do mouse = zoom; arraste para mover.';
  } else {
    // Sankey: maiores fluxos entre lugares diferentes; origem à esquerda, destino à direita
    const top = F.externos.slice(0, 30);
    const nos = new Map();
    for (const p of top) {
      nos.set('o' + p.o, {name: 'o' + p.o, rotulo: p.ro, itemStyle: {color: c1}});
      nos.set('d' + p.d, {name: 'd' + p.d, rotulo: p.rd, itemStyle: {color: c2}});
    }
    opcao = {backgroundColor: 'transparent', tooltip: {...tooltip, trigger: 'item',
        formatter: (q) => q.dataType === 'edge' ? `${q.data.ro} → ${q.data.rd}<br><b>${fmt(q.data.value)}</b>` : `${q.data.rotulo}<br><b>${fmt(q.value)}</b>`},
      series: [{type: 'sankey', left: 8, right: 160, top: 8, bottom: 8, nodeGap: 6, nodeWidth: 12, draggable: false, layoutIterations: 64,
        data: [...nos.values()], links: top.map(p => ({source: 'o' + p.o, target: 'd' + p.d, value: p.v, ro: p.ro, rd: p.rd, ref: p})),
        label: {color: texto, formatter: (q) => q.data.rotulo, fontSize: 11}, lineStyle: {color: 'source', opacity: 0.3, curveness: 0.5},
        emphasis: {focus: 'adjacency'}, itemStyle: {borderWidth: 0}}]};
    caixa.style.height = Math.max(460, nos.size * 16) + 'px';
    $('#legenda-fluxo').textContent = `Os ${top.length} maiores fluxos entre lugares diferentes: residência (azul, à esquerda) → local de atendimento (laranja, à direita).`
      + (F.mesmoNivel ? ' Quem é atendido no próprio local não aparece (veja os indicadores acima).' : '');
  }
  grafico = ec.init(caixa, null, {renderer: 'svg'});
  grafico.setOption(opcao);
  grafico.on('click', (q) => {
    const p = q.data?.ref;
    if (p && 'o' in p) verPar(p)();
  });
  void suave; void borda;
}

// centróide de cada código de lugar da variável (função código → [lon, lat])
const gruposCache = {};
async function centroides(ec, v) {
  const ufIbge = Object.fromEntries((FATO.recorte?.uf?.valores || []).map(u => [u.c, String(u.ibge)]));
  if (v.geo === 'municipio') { const m = malhas.municipio; return (c) => m.centro.get(m.porSeis.get(String(c).padStart(6, '0').slice(0, 6))); }
  if (v.geo === 'uf_ibge') { const m = malhas.UF; return (c) => m.centro.get(String(c)); }
  if (v.geo === 'uf_sigla') { const m = malhas.UF; return (c) => m.centro.get(ufIbge[c]); }
  if (v.geo === 'grupo_municipio') {
    if (!gruposCache[v.id]) {
      const r = await api(`/api/geo/grupos?var=${encodeURIComponent(v.id)}`);
      const m = malhas.municipio, soma = new Map();
      const membros = new Map();
      for (const [mun, g] of r.pares) {
        const c = m.centro.get(m.porSeis.get(String(mun).padStart(6, '0')));
        if (!c) continue;
        const s = soma.get(g) || [0, 0, 0]; s[0] += c[0]; s[1] += c[1]; s[2] += 1; soma.set(g, s);
        membros.set(String(mun), g);
      }
      gruposCache[v.id] = {centro: new Map([...soma].map(([g, s]) => [String(g), [s[0] / s[2], s[1] / s[2]]])), membros};
    }
    const G = gruposCache[v.id];
    return (c) => G.centro.get(String(c));
  }
  return () => null;
}

// centróide de polígono (maior anel externo, fórmula do polígono)
function centroideGeom(g) {
  const aneis = g.type === 'Polygon' ? [g.coordinates[0]] : g.type === 'MultiPolygon' ? g.coordinates.map(p => p[0]) : [];
  let melhor = null, maior = -1;
  for (const r of aneis) {
    let a = 0, cx = 0, cy = 0;
    for (let i = 0, n = r.length - 1; i < n; i++) {
      const [x0, y0] = r[i], [x1, y1] = r[i + 1], f = x0 * y1 - x1 * y0;
      a += f; cx += (x0 + x1) * f; cy += (y0 + y1) * f;
    }
    if (Math.abs(a) > maior && a !== 0) { maior = Math.abs(a); melhor = [cx / (3 * a), cy / (3 * a)]; }
  }
  return melhor;
}

// ------------------------------------------------------------------ detalhar, filtrar e ver registros
const GRAO_FILHO = {ano: 'mes', trimestre: 'mes', mes: 'dia'};

function filtroDoValor(M, i, ln, excluir = false) {
  const d = M.dims[i], v = VARS.get(d.var), c = M.cod(ln, i);
  if (c === null || c === undefined) return {var: d.var, op: excluir ? 'nao_nulo' : 'nulo', valores: [], rotulos: {}};
  const rot = M.txt(ln, i);
  if (d.grao && ['ano', 'mes', 'trimestre', 'dia'].includes(d.grao)) {
    if (excluir) return null;
    const s = String(c);
    let ini = s.slice(0, 10), fim;
    if (d.grao === 'ano') { ini = `${c}-01-01`; fim = `${c}-12-31`; }
    else if (d.grao === 'dia') fim = ini;
    else {
      const meses = d.grao === 'mes' ? 1 : 3;
      const dt = new Date(Date.UTC(Number(s.slice(0, 4)), Number(s.slice(5, 7)) - 1 + meses, 0));
      fim = dt.toISOString().slice(0, 10);
    }
    return {var: d.var, op: 'entre', valores: [ini, fim], rotulos: {[ini]: fmtData(ini), [fim]: fmtData(fim)}};
  }
  if (d.grao === 'inteiro') return excluir ? null : {var: d.var, op: 'entre', valores: [c, c + 0.999999], rotulos: {[String(c)]: String(c), [String(c + 0.999999)]: `${c},99`}};
  if (d.grao) return null;   // mês do ano / dia da semana: sem filtro direto
  return {var: d.var, op: excluir ? 'nao_em' : 'em', valores: [c], rotulos: {[String(c)]: rot}};
}

function menuDim(M, i, ln, ancora) {
  const d = M.dims[i], v = VARS.get(d.var), rot = M.txt(ln, i);
  const zona = i < M.nL ? 'linhas' : 'colunas', pos = i < M.nL ? i : i - M.nL;
  const proxVar = v?.proximo && VARS.get(v.proximo);
  const proxGrao = d.grao && GRAO_FILHO[d.grao];
  const opcoes = [];
  const filtrar = (f) => { if (f) { st.filtros.itens.push(f); } };
  if (proxVar || proxGrao) {
    opcoes.push(E('button', {onclick: () => {
      const f = filtroDoValor(M, i, ln);
      filtrar(f);
      st[zona][pos] = proxVar ? {var: proxVar.id, ...(proxVar.graos?.length ? {grao: proxVar.graos[0]} : {})} : {...d, grao: proxGrao};
      st.ordem = null; fecharPop(); confirmar();
    }}, `Detalhar “${rot}” por ${proxVar ? proxVar.rotulo : GRAOS[proxGrao].toLowerCase()}`));
  }
  const fSo = filtroDoValor(M, i, ln), fEx = filtroDoValor(M, i, ln, true);
  if (fSo) opcoes.push(E('button', {onclick: () => { filtrar(fSo); fecharPop(); confirmar(); }}, 'Mostrar só este valor'));
  if (fEx) opcoes.push(E('button', {onclick: () => { filtrar(fEx); fecharPop(); confirmar(); }}, 'Excluir este valor'));
  // linha: todas as dimensões da linha; cabeçalho de coluna: as dimensões de coluna até o nível clicado
  const ks = i < M.nL ? [...Array(M.nL).keys()] : Array.from({length: i - M.nL + 1}, (_x, k) => M.nL + k);
  const celula = ks.map(k => ({var: M.dims[k].var, grao: M.dims[k].grao, valor: M.cod(ln, k)}));
  opcoes.push(E('button', {onclick: () => { fecharPop(); verRegistros(celula, rot); }}, 'Ver registros'));
  abrirPop(ancora, E('div', {class: 'menu-pop'}, E('h4', {}, rot), E('p', {}, rotuloDim(d)), ...opcoes));
}

function menuValor(M, alvo, ancora) {
  const celula = [], partes = [];
  if (alvo.linha) for (let i = 0; i < M.nL; i++) { celula.push({var: M.dims[i].var, grao: M.dims[i].grao, valor: M.cod(alvo.linha, i)}); partes.push(M.txt(alvo.linha, i)); }
  if (alvo.coluna) for (let c = 0; c < M.nC; c++) { celula.push({var: M.dims[M.nL + c].var, grao: M.dims[M.nL + c].grao, valor: M.cod(alvo.coluna, M.nL + c)}); partes.push(M.txt(alvo.coluna, M.nL + c)); }
  const titulo = partes.join(' · ') || 'Total';
  abrirPop(ancora, E('div', {class: 'menu-pop'}, E('h4', {}, titulo),
    E('button', {onclick: () => { fecharPop(); verRegistros(celula, titulo); }}, 'Ver registros desta célula')));
}

async function verRegistros(celula, titulo) {
  const corpo = E('div', {}, E('div', {class: 'vazio'}, E('span', {class: 'giro'}), ' buscando registros…'));
  dialogo(`Registros: ${titulo}`, corpo, [['Fechar']], 'min(1200px, calc(100vw - 24px))');
  let r;
  try { r = await api('/api/registros', {method: 'POST', body: {spec: especificacao(), celula, limite: 500}}); }
  catch (e) { corpo.innerHTML = ''; corpo.append(E('div', {class: 'vazio'}, e.message)); return; }
  corpo.innerHTML = '';
  const fmtCel = (c, x) => x === null || x === undefined ? '' : c.tipo === 'date' ? fmtData(String(x)) : c.tipo === 'boolean' ? (x ? 'Sim' : 'Não')
                         : typeof x === 'number' && !/^(ano|mes|n_aih|cep|cnes)|_cmpt$/.test(c.origem.split('.').pop()) && !Number.isInteger(x) ? NF4.format(x) : String(x);
  const tab = E('table', {class: 'res'}, E('thead', {}, E('tr', {}, r.colunas.map(c => E('th', {title: c.origem}, c.rotulo)))),
    E('tbody', {}, r.linhas.map(ln => E('tr', {}, ln.map((x, k) => E('td', {class: typeof x === 'number' ? 'num' : ''}, fmtCel(r.colunas[k], x)))))));
  corpo.append(E('p', {class: 'nota'}, `${NF0.format(r.linhas.length)} registro(s)${r.linhas.length >= 500 ? ' (limite de 500; refine os filtros para ver os demais)' : ''} · ${r.ms} ms. ${FATO.fonte ? `Dados públicos agregados: ${FATO.fonte}.` : `Dados públicos e anonimizados do ${FATO.sistema}/SUS.`}`),
    E('button', {type: 'button', onclick: () => baixar(csvDe([r.colunas.map(c => c.rotulo), ...r.linhas.map(ln => ln.map((x, k) => fmtCel(r.colunas[k], x)))]), 'registros.csv', 'text/csv;charset=utf-8')}, 'Baixar CSV'),
    E('div', {class: 'area-tabela', style: 'max-height: 60vh; margin-top: 8px'}, tab));
}

function paginacao(n) {
  const p = $('#paginacao'); p.innerHTML = '';
  if (n <= POR_PAGINA) return;
  const paginas = Math.ceil(n / POR_PAGINA);
  p.append(`Linhas ${NF0.format(pagina * POR_PAGINA + 1)}–${NF0.format(Math.min(n, (pagina + 1) * POR_PAGINA))} de ${NF0.format(n)}`,
    E('button', {disabled: pagina === 0, onclick: () => { pagina--; renderResultado(); }}, '‹'),
    `${pagina + 1}/${paginas}`,
    E('button', {disabled: pagina >= paginas - 1, onclick: () => { pagina++; renderResultado(); }}, '›'));
}

// ------------------------------------------------------------------ exportação
function notasAnalise() {
  const n = [`Fonte: ${FATO.fonte || `DATASUS — ${FATO.sistema}/SUS`} (${FATO.rotulo}). ${textoAtualizacao() ? ` ${textoAtualizacao()}.` : ''} Gerado em ${new Date().toLocaleString('pt-BR')} pelo Tabulador SUS.`];
  const ufs = st.recorte.ufs.length ? st.recorte.ufs.join(', ') : 'Brasil (todas as UFs)';
  n.push(`Recorte: ${st.recorte.de === st.recorte.ate ? st.recorte.de : `${st.recorte.de} a ${st.recorte.ate}`} · UF do estabelecimento: ${ufs}`);
  const fs = st.filtros.itens.filter(f => !f._novo).map(f => resumoFiltro(f).join(': '));
  if (fs.length) n.push(`Filtros (${st.filtros.op === 'ou' ? 'OU' : 'E'}): ${fs.join(' | ')}`);
  return n;
}
const tituloAnalise = () => st.analise?.nome || `${FATO.registro}${dimsAtuais().length ? ' por ' + dimsAtuais().map(rotuloDim).join(' e ') : ''}`;

function csvDe(linhas) {
  const esc = (x) => { const s = x === null || x === undefined ? '' : String(x); return /[;"\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
  return '﻿' + linhas.map(l => l.map(esc).join(';')).join('\r\n');
}
function baixar(conteudo, nome, tipo) {
  const url = URL.createObjectURL(conteudo instanceof Blob ? conteudo : new Blob([conteudo], {type: tipo}));
  const a = E('a', {href: url, download: nome}); document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}
function linhasPlanas(mat) {
  // cabeçalhos com colspan viram células repetidas; números sem separador de milhar e com vírgula decimal (Excel pt-BR)
  const num = (c) => c.v === null || c.v === undefined ? '' : (c.f === 'data' ? fmtData(String(c.v)) : String(c.v).replace('.', ','));
  const plana = (l) => l.flatMap(c => c.num && 'v' in c ? [num(c)] : Array.from({length: c.span || 1}, (_x, k) => (k === 0 ? c.t : '')));
  return [...mat.cab.map(plana), ...mat.corpo.map(plana), ...mat.rodape.map(plana)];
}
const nomeArquivo = (ext) => (tituloAnalise().normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/[^\w]+/g, '_').slice(0, 60) || 'analise') + '.' + ext;

async function exportar(formato) {
  if (!ultimo) { toast('Execute uma consulta primeiro'); return; }
  const M = modeloResultado(ultimo);
  if (formato !== 'pdf' && !cabeNaTela(M)) return exportarCompleto(formato, M);
  let mat;
  if (M.dims.length) mat = matriz(M, 16000);
  else {
    const vals = M.mets.map((_m, j) => { const [v, f] = M.valor(j, M.tg, {rt: M.tg, ct: M.tg}); return {v, f, num: true}; });
    mat = {cab: [M.mets.map((_m, j) => ({t: rotuloMet(M, j), num: true}))], corpo: [vals], rodape: [], fixas: 0};
  }
  if (formato === 'csv') {
    baixar(csvDe([[tituloAnalise()], ...notasAnalise().map(n => [n]), [], ...linhasPlanas(mat)]), nomeArquivo('csv'), 'text/csv;charset=utf-8');
  } else if (formato === 'xlsx') {
    toast('Gerando planilha…');
    const limpa = (l) => l.map(c => ('v' in c && c.num) ? {v: c.v, f: c.f, total: !!c.total} : {t: c.t ?? '', span: c.span || 1, num: !!c.num, total: !!c.total});
    try {
      const r = await fetch('/api/exportar/xlsx', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({titulo: tituloAnalise(), notas: notasAnalise(), cabecalho: mat.cab.map(limpa), linhas: mat.corpo.map(limpa), rodape: mat.rodape.map(limpa), fixas: mat.fixas})});
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).erro || `erro ${r.status}`);
      baixar(await r.blob(), nomeArquivo('xlsx'));
    } catch (e) { toast(e.message); }
  } else if (formato === 'pdf') imprimir();
}

// o resultado veio inteiro do servidor (e as colunas cabem no Excel)? O limite pedido ao assistente ("os 10 maiores")
// vale também na exportação.
const EXCEL_LINHAS = 1048576;
const cabeNaTela = (M) => !!st.limite || (!Object.keys(M.r.truncado || {}).length
  && (!M.nC || M.nL + (M.colOrdem.length + 1) * M.mets.length <= 16000));

// Resultado cortado na tela: o servidor refaz a consulta sem limite e grava o arquivo com todas as linhas.
async function exportarCompleto(formato, M) {
  const aviso = (titulo, msg) => dialogo(titulo, E('p', {}, msg), [['Fechar', null, true]]);
  const n = M.r.truncado?.[M.nC ? 'tl' : 'd'] || 0;
  if (formato === 'xlsx' && n > EXCEL_LINHAS) {   // já se sabe que não cabe: nem refaz a consulta (o servidor confere de novo)
    aviso('Não cabe no Excel', `O resultado tem ${NF0.format(n)} linhas, e uma planilha do Excel aceita no máximo ${NF0.format(EXCEL_LINHAS)}. Exporte em CSV ou refine os filtros.`);
    return;
  }
  const vaga = `exp-${VAGA}`, inicio = Date.now();
  const tempo = E('span', {}, 'Gerando o arquivo com todas as linhas…');
  const cancelar = () => api('/api/cancelar', {method: 'POST', body: {vaga}}).catch(() => {});
  const dlg = dialogo(formato === 'csv' ? 'Exportar CSV' : 'Exportar Excel',
    E('p', {}, E('span', {class: 'giro'}), ' ', tempo), [['Cancelar', cancelar]]);
  dlg.addEventListener('cancel', cancelar, {once: true});   // tecla Esc
  const relogio = setInterval(() => { tempo.textContent = `Gerando o arquivo com todas as linhas… ${Math.round((Date.now() - inicio) / 1000)} s`; }, 1000);
  const terminar = () => { clearInterval(relogio); dlg.removeEventListener('cancel', cancelar); if (tempo.isConnected) dlg.close(); };
  try {
    const r = await api('/api/exportar/completo', {method: 'POST', body: {spec: especificacao(), formato, vaga,
      titulo: tituloAnalise(), notas: notasAnalise(), nome: nomeArquivo('').slice(0, -1),
      rotulos_dims: M.dims.map(rotuloDim), rotulos_valores: M.mets.map((_m, j) => rotuloMet(M, j))}});
    terminar();
    const a = E('a', {href: r.url, download: ''}); document.body.append(a); a.click(); a.remove();
    toast(`${NF0.format(r.linhas)} linhas exportadas`);
  } catch (e) {
    terminar();
    if (e.status === 409) toast('Exportação cancelada');
    else aviso(e.dados?.grande_demais ? 'Não cabe no Excel' : 'Não foi possível exportar', e.message);
  }
}

let imprimindo = false;
function imprimir() {
  $('#impressao').innerHTML = '';
  $('#impressao').append(E('h1', {}, tituloAnalise()), ...notasAnalise().map(n => E('p', {}, n)));
  imprimindo = true; renderResultado();
  setTimeout(() => { window.print(); }, grafico ? 400 : 50);
}
window.addEventListener('afterprint', () => { if (imprimindo) { imprimindo = false; renderResultado(); } });

// ------------------------------------------------------------------ salvar / abrir / SQL / sistema
async function salvar() {
  const lista = await api('/api/analises').catch(() => []);
  const pastas = [...new Set(lista.map(a => a.pasta).filter(Boolean))];
  const nome = E('input', {type: 'text', value: st.analise?.nome || '', placeholder: 'ex.: Internações por região de saúde'});
  const pastaI = E('input', {type: 'text', value: st.analise?.pasta || '', list: 'dl-pastas', placeholder: 'ex.: Mortalidade hospitalar'});
  dialogo('Salvar análise', E('div', {}, E('label', {}, 'Nome'), nome, E('label', {}, 'Pasta'), pastaI,
    E('datalist', {id: 'dl-pastas'}, pastas.map(p => E('option', {value: p})))), [
    ['Cancelar'],
    ['Salvar', async () => {
      try {
        const r = await api('/api/analises', {method: 'POST', body: {id: st.analise?.id, nome: nome.value, pasta: pastaI.value, spec: JSON.parse(snapshot())}});
        st.analise = {id: r.id, nome: nome.value.trim(), pasta: pastaI.value.trim()}; atualizarBotoes(); toast('Análise salva');
      } catch (e) { toast(e.message); return false; }
    }, true]]);
  setTimeout(() => nome.focus());
}

function carregarEstado(estado, analise = null) {
  if (!estado) return;
  if (estado.fato && estado.fato !== FATO.id) escolherFato(estado.fato, false);
  st = {...novoEstado(estado.fato), ...estado, analise};
  hist.pilha = [snapshot()]; hist.pos = 0;
  renderZonas(); renderRecorte(); atualizarBotoes(); agendar();
}

async function abrir() {
  const corpo = E('div');
  const abas = E('div', {class: 'abas'});
  const conteudo = E('div', {class: 'lista-abrir'});
  const mostrarSalvas = async () => {
    conteudo.innerHTML = '';
    const lista = await api('/api/analises');
    if (!lista.length) conteudo.append(E('div', {class: 'vazio'}, 'Nenhuma análise salva ainda.'));
    let pastaAtual = null;
    for (const a of lista) {
      if (a.pasta !== pastaAtual) { pastaAtual = a.pasta; conteudo.append(E('div', {class: 'pasta-nome'}, a.pasta || 'Sem pasta')); }
      conteudo.append(E('div', {class: 'linha', onclick: async () => { const x = await api(`/api/analises/${a.id}`); carregarEstado(x.spec, {id: x.id, nome: x.nome, pasta: x.pasta}); $('#dlg').close(); }},
        a.nome, E('span', {class: 'meta'}, (CAT.fatos.find(f => f.id === a.fato)?.registro || '') + ' · ' + a.alterada.slice(0, 16).replace('T', ' ')),
        E('button', {type: 'button', class: 'x', title: 'Excluir', onclick: (e) => {
          e.stopPropagation();
          const bt = e.currentTarget, linha = bt.closest('.linha');
          const confirma = E('span', {class: 'confirma', onclick: (ev) => ev.stopPropagation()}, `Excluir “${a.nome}”? `,
            E('button', {type: 'button', class: 'perigo', onclick: async () => { await api(`/api/analises/${a.id}`, {method: 'DELETE'}); if (st.analise?.id === a.id) { st.analise = null; atualizarBotoes(); } mostrarSalvas(); }}, 'Excluir'),
            E('button', {type: 'button', onclick: () => { confirma.remove(); bt.hidden = false; }}, 'Manter'));
          bt.hidden = true; linha.append(confirma);
        }}, '✕')));
    }
  };
  const mostrarHist = async () => {
    conteudo.innerHTML = '';
    const lista = await api('/api/historico?n=150');
    if (!lista.length) conteudo.append(E('div', {class: 'vazio'}, 'Nenhuma consulta executada ainda.'));
    for (const h of lista) conteudo.append(E('div', {class: 'linha', onclick: () => { carregarEstado(h.spec._estado); $('#dlg').close(); }},
      E('span', {}, h.resumo, h.erro ? E('small', {style: 'color: var(--perigo)'}, ' · erro') : ''),
      E('span', {class: 'meta'}, h.quando.slice(0, 16).replace('T', ' ') + (h.ms != null ? ` · ${h.cache ? 'cache' : NF1.format(h.ms / 1000) + ' s'}` : ''))));
  };
  const aba = (rot, fn) => E('button', {type: 'button', onclick: (e) => { $$('button', abas).forEach(b => b.classList.remove('ativo')); e.currentTarget.classList.add('ativo'); fn().catch(er => toast(er.message)); }}, rot);
  abas.append(aba('Análises salvas', mostrarSalvas), aba('Histórico', mostrarHist));
  corpo.append(abas, conteudo);
  dialogo('Abrir', corpo, [['Fechar']]);
  abas.firstChild.click();
}

function verSQL() {
  if (!ultimo) { toast('Execute uma consulta primeiro'); return; }
  const params = Object.entries(ultimo.params || {}).map(([k, v]) => `$${k} = ${JSON.stringify(v)}`).join('\n');
  dialogo('SQL gerado (somente leitura)', E('div', {}, E('pre', {class: 'sql'}, ultimo.sql), params ? E('label', {}, 'Parâmetros vinculados') : null, params ? E('pre', {class: 'sql'}, params) : null,
    E('p', {class: 'nota'}, `Estimativa antes de executar: ${quantas(ultimo.estimativa.linhas_lidas, 'linhas')}; executado em ${NF1.format(ultimo.ms / 1000)} s.`)), [['Fechar']], 'min(900px, calc(100vw - 24px))');
}

async function atualizarStatus() {
  try {
    const s = await api('/api/sistema');
    const b = $('#pg-status');
    b.textContent = s.dados ? 'Dados disponíveis' : 'Dados indisponíveis';
    b.className = 'pg ' + (s.dados ? 'ligado' : 'desligado');
    b.title = 'Atualização de cada tabela de dados';
    ATUALIZACOES = s.atualizacoes || {};
    SISTEMA = s;
    const v = s.versao, m = s.maquina;
    if (v) {
      $('#versao').textContent = `Versão ${v.numero} · ${v.codigo}${v.data ? ` · ${fmtData(v.data)} ${v.data.slice(11, 16)}` : ''}\nMáquina ${m?.nome || ''}`;
      $('#versao').classList.toggle('pendente', !!v.reiniciar);
      if (v.reiniciar) $('#versao').textContent += '\nCódigo novo no disco: reinicie o painel';
    }
    renderAtualizacao();
    return s;
  } catch { return null; }
}

function mostrarAtualizacoes() {
  const linhas = (CAT?.fatos || []).map(f => {
    const a = ATUALIZACOES[f.id] || {};
    return E('tr', {}, E('td', {}, f.rotulo_curto || f.rotulo), E('td', {}, a.em ? new Date(a.em).toLocaleDateString('pt-BR') : '—'),
             E('td', {}, a.ate ? `${a.ate.slice(5, 7)}/${a.ate.slice(0, 4)}` : '—'));
  });
  abrirPop($('#pg-status'), E('div', {class: 'pop-atualizacoes'}, E('h4', {}, 'Dados disponíveis'),
    E('table', {class: 'diag'}, E('tr', {}, E('th', {}, 'Tabela'), E('th', {}, 'Atualizada em'), E('th', {}, 'Dados até')), linhas),
    E('p', {class: 'nota'}, 'A carga automática roda todo dia; a Atenção Primária é buscada aos poucos na API do Ministério da Saúde.'),
    E('button', {type: 'button', onclick: () => { fecharPop(); gerenciarDados(); }}, 'Gerenciar dados…'),
    E('p', {class: 'nota versao-nota'}, $('#versao').textContent)));
}

function diagnostico(diag, extra) {
  const tab = E('table', {class: 'diag'}, diag.map(d => E('tr', {}, E('td', {class: /validad/.test(d.tipo) ? 'ok' : 'ruim'}, d.tipo), E('td', {}, d.objeto), E('td', {}, d.detalhe))));
  dialogo('Diagnóstico do banco', E('div', {}, extra ? E('p', {}, extra) : null, tab), [['Fechar']], 'min(980px, calc(100vw - 24px))');
}

const lidoTema = () => { try { return localStorage.getItem('tabsus.tema') || 'sistema'; } catch { return 'sistema'; } };
function aplicarTema(t) {
  if (t === 'sistema') delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = t === 'claro' ? 'light' : 'dark';
  for (const b of $$('#menu [data-tema]')) b.setAttribute('aria-checked', String(b.dataset.tema === t));
  try { localStorage.setItem('tabsus.tema', t); } catch { /* */ }
  if (ultimo && grafico) renderResultado();   // gráficos leem as cores do tema
}
async function notasTecnicas() {
  // ficha técnica montada no servidor (catálogo + dicionário das auxiliares + texto curado); HTML já escapado lá
  let r;
  try { r = await api(`/api/ficha/${encodeURIComponent(FATO.id)}`); } catch (e) { toast(e.message, 6000); return; }
  const corpo = E('div', {class: 'notas-tecnicas'});
  corpo.innerHTML = r.html;
  if (textoAtualizacao()) corpo.prepend(E('p', {}, textoAtualizacao() + '.'));
  const baixar = () => {
    const a = E('a', {href: URL.createObjectURL(new Blob([r.markdown], {type: 'text/markdown'})),
                      download: `ficha-tecnica-${FATO.id.replace(/[^a-z0-9]+/gi, '_')}.md`});
    a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    return false;
  };
  dialogo(r.titulo, corpo, [['Baixar (Markdown)', baixar], ['Fechar']], 'min(1100px, calc(100vw - 24px))');
}
// avisos de atualização (Tabela SUS, tabelas auxiliares, referências oficiais): número no botão ⋯
async function carregarAvisos() {
  let r; try { r = await api('/api/avisos'); } catch { return; }
  const n = r.nao_lidos || 0;
  for (const el of [$('#bt-menu'), $('#menu [data-acao=avisos]')]) {
    el.querySelector('.selo')?.remove();
    if (n) el.append(E('span', {class: 'selo', title: `${n} aviso(s) não lido(s)`}, String(n)));
  }
  return r;
}
async function mostrarAvisos() {
  const r = await carregarAvisos(); if (!r) return;
  const lista = r.avisos.length ? E('ul', {class: 'lista-avisos'}, r.avisos.map(a => E('li', {class: a.lido ? '' : 'novo'},
      E('div', {}, E('b', {}, a.titulo), ' ', E('span', {class: 'nota'}, new Date(a.em).toLocaleString('pt-BR', {dateStyle: 'short', timeStyle: 'short'}))),
      a.detalhe ? E('div', {class: 'nota'}, a.detalhe) : null)))
    : E('p', {}, 'Nenhum aviso. Aqui aparecem as atualizações da Tabela SUS, das tabelas auxiliares do DATASUS, da base do CNES e das referências oficiais.');
  dialogo('Avisos de atualização', lista, [['Fechar']], 'min(760px, calc(100vw - 24px))');
  if (r.nao_lidos) { try { await api('/api/avisos/lidos', {method: 'POST'}); } catch { /* */ } carregarAvisos(); }
}
function atalhos() {
  const a = [['Ctrl+Z / Ctrl+Y', 'Desfazer / refazer'], ['Ctrl+S', 'Salvar a análise'], ['Tab', 'Percorrer variáveis e botões'],
             ['Enter ou espaço (numa variável)', 'Adicionar às linhas (métrica: aos valores)'], ['Shift+F10 (numa variável)', 'Opções: escolher Colunas, Filtros ou Valores'],
             ['Duplo clique', 'Adicionar às linhas (métrica: aos valores)'], ['Esc', 'Fechar menus e janelas']];
  dialogo('Atalhos de teclado', E('table', {class: 'diag'}, a.map(([k, d]) => E('tr', {}, E('td', {}, E('kbd', {}, k)), E('td', {}, d)))), [['Fechar']]);
}

// ------------------------------------------------------------------ gerenciar dados (conjuntos, períodos, UFs)
const GB = (b) => b >= 1e9 ? `${NF1.format(b / 1e9)} GB` : `${NF0.format(Math.max(0, b) / 1e6)} MB`;
let acompanharTarefa = null;

async function gerenciarDados() {
  let d;
  try { d = await api('/api/dados'); } catch (e) { toast(e.message, 6000); return; }
  const sel = structuredClone(d.selecao);
  const anos = []; for (let a = d.ano_atual; a >= 2008; a--) anos.push(a);
  const estimativas = new Map();
  const corpo = E('div', {class: 'dlg-dados'});
  const resumo = E('div', {class: 'dados-resumo'});
  const andamento = E('div', {class: 'dados-tarefa'});
  let tEstimar = null;

  const textoSituacao = (s) => {
    if (!s.bytes) return 'Nada baixado.';
    const periodo = s.de ? (s.de === s.ate ? s.de : `${s.de} a ${s.ate}`).replace(/(\d{4})-(\d{2})/g, '$2/$1') : '';
    return [periodo, s.ufs ? `${s.ufs} UFs` : '', s.linhas ? quantas(s.linhas, 'registros') : '', GB(s.bytes)].filter(Boolean).join(' · ');
  };

  const linha = (c) => {
    const s = sel[c.id], sit = d.situacao[c.id] || {};
    const segue = c.acompanha ? d.conjuntos.find(x => x.id === c.acompanha) : null;
    const indisponivel = c.disponivel === false;
    const marca = E('input', {type: 'checkbox', checked: s.ativo, disabled: indisponivel,
                              onchange: (e) => { s.ativo = e.target.checked; ajustar(); }});
    const selAno = (k, comAtual) => E('select', {disabled: !!segue || indisponivel, 'aria-label': k === 'ano_inicial' ? 'Ano inicial' : 'Ano final',
      onchange: (e) => { s[k] = e.target.value === '' ? null : Number(e.target.value); ajustar(); }},
      comAtual ? E('option', {value: '', selected: !s[k]}, `até o mais recente`) : null,
      anos.filter(a => a >= c.inicio).map(a => E('option', {value: a, selected: s[k] === a}, a)));
    const ufs = E('details', {class: 'dados-ufs'}, E('summary', {}, ''),
      E('div', {}, REGIOES.map(([nome, siglas]) => E('div', {class: 'dados-regiao'}, E('b', {}, nome),
        siglas.split(' ').map(u => E('label', {}, E('input', {type: 'checkbox', value: u, checked: s.ufs.includes(u),
          onchange: (e) => { s.ufs = e.target.checked ? [...s.ufs, u].sort() : s.ufs.filter(x => x !== u); ajustar(); }}), u))))),
      E('p', {class: 'nota'}, 'Nenhuma marcada = todas as UFs.'));
    const est = E('div', {class: 'dados-estimativa nota'});
    estimativas.set(c.id, est);
    const el = E('div', {class: 'dados-conjunto' + (indisponivel ? ' indisponivel' : ''), dataset: {id: c.id}},
      E('label', {class: 'dados-nome'}, marca, E('b', {}, c.rotulo), E('span', {class: 'nota'}, ` ${c.sistema}`)),
      E('p', {class: 'nota'}, c.descricao),
      segue ? E('p', {class: 'nota'}, `Período e UFs: os mesmos de “${segue.rotulo}”.`)
            : (indisponivel ? null : E('div', {class: 'dados-periodo'}, 'De', selAno('ano_inicial'), 'a', selAno('ano_final', true), c.sem_ufs ? E('span', {class: 'nota'}, 'Todo o Brasil.') : ufs)),
      E('p', {class: 'nota'}, E('b', {}, 'No computador: '), textoSituacao(sit)),
      E('p', {class: 'nota'}, E('b', {}, 'Fonte: '), c.fonte), est);
    el._ufs = c.sem_ufs ? null : ufs;
    return el;
  };

  const ajustar = () => {
    // dependências e conjuntos que seguem o RD (o servidor valida de novo ao gravar)
    for (const c of d.conjuntos) {
      const s = sel[c.id];
      if (c.acompanha && s.ativo) { const m = sel[c.acompanha]; Object.assign(s, {ano_inicial: m.ano_inicial, ano_final: m.ano_final, ufs: [...m.ufs]}); }
      for (const dep of c.depende || []) if (s.ativo && !sel[dep].ativo) { sel[dep].ativo = true; const cx = corpo.querySelector(`[data-id="${dep}"] input[type=checkbox]`); if (cx) cx.checked = true; }
    }
    for (const el of corpo.querySelectorAll('.dados-conjunto')) {
      const s = sel[el.dataset.id];
      if (el._ufs) el._ufs.querySelector('summary').textContent = s.ufs.length ? `UFs: ${s.ufs.length > 8 ? s.ufs.length + ' escolhidas' : s.ufs.join(', ')}` : 'UFs: todas';
      el.classList.toggle('inativo', !s.ativo);
    }
    clearTimeout(tEstimar); tEstimar = setTimeout(estimar, 500);
  };

  const estimar = async () => {
    resumo.textContent = 'Calculando o que falta baixar (listagem do FTP do DATASUS e índice do repositório de dados)…';
    try {
      const r = await api('/api/dados/estimar', {method: 'POST', body: {selecao: sel}});
      for (const [id, e] of Object.entries(r.conjuntos)) {
        const el = estimativas.get(id); if (!el) continue;
        const partes = [];
        if (e.erro) partes.push(e.erro);
        if (e.arquivos_novos) partes.push(id === 'aps' ? `a baixar: ${quantas(e.arquivos_novos, 'arquivos')} (${GB(e.baixar_bytes)}, prontos para uso)`
                                                     : `a baixar: ${quantas(e.arquivos_novos, 'arquivos')} (${GB(e.baixar_bytes)} no FTP, cerca de ${GB(e.novo_bytes)} depois de convertidos)`);
        if (e.remover_arquivos) partes.push(`a remover: ${quantas(e.remover_arquivos, 'arquivos')} (cerca de ${GB(e.remover_bytes)})`);
        el.textContent = partes.length ? partes.join('; ') + '.' : (sel[id].ativo ? 'Em dia com a escolha.' : '');
        el.classList.toggle('remover', !!e.remover_arquivos);
      }
      resumo.innerHTML = '';
      const mov = [r.novo_bytes ? `cerca de ${GB(r.novo_bytes)} a mais` : '', r.remover_bytes ? `cerca de ${GB(r.remover_bytes)} liberados` : ''].filter(Boolean);
      resumo.append(`${mov.length ? 'Espaço em disco: ' + mov.join(', ') : 'Nada a baixar nem a remover'}; ${GB(r.livre_bytes)} livres no disco.`,
        r.cabe ? '' : E('b', {class: 'ruim'}, ' Não cabe no disco: reduza o período ou as UFs.'));
    } catch (e) { resumo.textContent = `Estimativa indisponível: ${e.message}`; }
  };

  corpo.append(
    E('p', {class: 'nota'}, 'Escolha o que manter neste computador. A carga baixa o que falta (do FTP do DATASUS; a Atenção Primária, do repositório de dados do Tabulador SUS no GitHub) e remove o que ficar fora do período ou das UFs; depois, a atualização diária segue esta escolha. Dados disponíveis a partir de 2008 (Atenção Primária, a partir de abril de 2013).'),
    E('div', {}, d.conjuntos.map(linha)), resumo, andamento);
  ajustar();
  if (d.tarefa?.inicio) mostrarTarefa(andamento, d.tarefa);

  const aplicar = async (executar) => {
    const remove = corpo.querySelectorAll('.dados-estimativa.remover').length;
    if (executar && remove && !confirm('Alguns dados já baixados ficaram fora da escolha e serão apagados deste computador. Continuar?')) return false;
    try {
      const r = await api('/api/dados/aplicar', {method: 'POST', body: {selecao: sel, executar}});
      if (executar) { mostrarTarefa(andamento, r.tarefa); toast('Carga iniciada. Pode fechar esta janela: ela continua em segundo plano.', 6000); return false; }
      toast('Escolha gravada; a atualização diária vai segui-la.');
    } catch (e) { toast(e.message, 6000); return false; }
  };
  const botoes = [['Fechar'], ['Só gravar a escolha', () => aplicar(false)], ['Gravar e baixar agora', () => aplicar(true), true]];
  const dlg = dialogo('Gerenciar dados', corpo, botoes, 'min(860px, calc(100vw - 24px))');
  dlg.addEventListener('close', () => { clearInterval(acompanharTarefa); acompanharTarefa = null; }, {once: true});
}

function mostrarTarefa(el, t) {
  const desenhar = (t) => {
    el.innerHTML = '';
    if (!t?.inicio) return;
    const estado = t.rodando ? 'Carga em andamento' : t.cancelada ? 'Carga cancelada' : t.outra_execucao ? 'Outra carga já estava em andamento (a atualização diária, por exemplo); tente mais tarde'
                 : t.codigo === 0 ? 'Carga concluída' : `Carga terminou com erro (código ${t.codigo})`;
    el.append(E('div', {}, E('h4', {}, `${estado} (início ${new Date(t.inicio).toLocaleString('pt-BR')})`),
      Object.entries(t.etapas || {}).map(([tab, e]) => E('div', {class: 'dados-etapa'}, E('span', {}, tab.toUpperCase()),
        E('progress', {max: e.total || 1, value: e.total ? e.feitos : 0}),
        E('span', {class: 'nota'}, e.total ? `${NF0.format(e.feitos)} de ${NF0.format(e.total)} arquivos` : (e.total === 0 ? 'nada novo' : 'listando…')))),
      t.catalogo && t.rodando ? E('p', {class: 'nota'}, 'Atualizando o catálogo do painel…') : null,
      E('details', {}, E('summary', {}, 'Registro'), E('pre', {class: 'dados-log'}, (t.ultimas || []).join('\n'))),
      t.rodando ? E('button', {type: 'button', class: 'perigo', onclick: async () => { desenhar(await api('/api/dados/cancelar', {method: 'POST'})); }}, 'Cancelar carga') : null));
    if (!t.rodando) { clearInterval(acompanharTarefa); acompanharTarefa = null; if (t.codigo === 0) carregarCatalogo().catch(() => {}); }
  };
  desenhar(t);
  clearInterval(acompanharTarefa);
  if (t?.rodando) acompanharTarefa = setInterval(async () => { try { desenhar(await api('/api/dados/tarefa')); } catch { /* servidor reiniciando */ } }, 2000);
}

// ------------------------------------------------------------------ uso da máquina (perfis)
async function usoMaquina() {
  let d;
  try { d = await api('/api/recursos'); } catch (e) { toast(e.message, 6000); return; }
  let escolha = d.escolha.perfil || 'economico';
  const pers = {threads: d.escolha.threads || d.efetivo.threads, memoria_gb: d.escolha.memoria_gb || d.efetivo.memoria_gb, workers: d.escolha.workers || d.efetivo.workers};
  const num = (k, rot, max) => E('label', {}, rot, E('input', {type: 'number', min: 1, max, value: pers[k], oninput: (e) => { pers[k] = Number(e.target.value); }}));
  const personal = E('div', {class: 'perfil-personalizado', hidden: escolha !== 'personalizado'},
    num('threads', 'Núcleos do processador', d.maquina.nucleos), num('memoria_gb', 'Memória para consultas (GB)', Math.max(1, Math.floor(d.maquina.ram_gb))),
    num('workers', 'Arquivos convertidos ao mesmo tempo na carga', 32));
  const opcao = (id, rotulo, desc) => E('label', {class: 'perfil'}, E('input', {type: 'radio', name: 'perfil', value: id, checked: escolha === id,
      onchange: () => { escolha = id; personal.hidden = id !== 'personalizado'; }}), E('b', {}, rotulo, id === d.sugerido ? ' (sugerido para este computador)' : ''), E('span', {class: 'nota'}, desc));
  const corpo = E('div', {class: 'dlg-perfis'},
    E('p', {}, `Este computador: ${NF1.format(d.maquina.ram_gb)} GB de memória, ${d.maquina.nucleos} núcleos de processador.`),
    E('p', {class: 'nota'}, 'Quanto do computador o Tabulador SUS pode usar nas consultas e nas cargas. As cargas rodam sempre com prioridade baixa, para não atrapalhar o uso do computador.'),
    d.perfis.map(p => opcao(p.id, p.rotulo, `Para ${p.para}: ${p.threads} ${p.threads === 1 ? 'núcleo' : 'núcleos'}, ${p.memoria_gb} GB para consultas, ${p.workers} ${p.workers === 1 ? 'arquivo' : 'arquivos'} por vez na carga.`)),
    opcao('personalizado', 'Personalizado', 'Defina os limites à mão.'), personal);
  dialogo('Uso da máquina', corpo, [['Cancelar'], ['Gravar', async () => {
    try {
      await api('/api/recursos', {method: 'POST', body: {perfil: escolha, ...(escolha === 'personalizado' ? pers : {})}});
      toast('Perfil gravado. Vale para as próximas cargas; nas consultas, depois de reiniciar o Tabulador SUS.', 7000);
    } catch (e) { toast(e.message, 6000); return false; }
  }, true]], 'min(640px, calc(100vw - 24px))');
}

async function acaoMenu(acao) {
  $('#menu').hidden = true;
  if (acao.startsWith('tema-')) { aplicarTema(acao.slice(5)); return; }
  if (acao === 'notas') { notasTecnicas(); return; }
  if (acao === 'avisos') { mostrarAvisos(); return; }
  if (acao === 'atalhos') { atalhos(); return; }
  if (acao === 'dados') { gerenciarDados(); return; }
  if (acao === 'maquina') { usoMaquina(); return; }
  if (acao === 'ia') { configurarIA(); return; }
  if (acao === 'metadados') {
    toast('Atualizando metadados (introspecção e validação das ligações)…', 8000);
    try {
      const r = await api('/api/metadados/atualizar', {method: 'POST'});
      await carregarCatalogo();
      diagnostico(r.diagnostico, `${r.variaveis} variáveis em ${r.duracao_s} s (${r.gerado_em.slice(0, 16).replace('T', ' ')}).`);
    } catch (e) { toast(e.message, 6000); }
  } else if (acao === 'diagnostico') diagnostico(CAT.diagnostico, `Catálogo gerado em ${CAT.gerado_em.slice(0, 16).replace('T', ' ')}.`);
}

// ------------------------------------------------------------------ assistente (qualquer modelo de linguagem)
// Direto (fila de modelos configurada no servidor) ou manual (copiar o pedido para qualquer chat de IA e colar a resposta).
let ASSISTENTE = {configurado: false};
let ultimaPergunta = '';

async function copiar(texto) {
  try { await navigator.clipboard.writeText(texto); return true; }
  catch {   // http na rede local não é "contexto seguro": usa o método antigo
    const t = E('textarea', {style: 'position:fixed; left:-9999px'}); t.value = texto; document.body.append(t); t.select();
    const ok = document.execCommand('copy'); t.remove(); return ok;
  }
}

function textoResposta(s) {
  // texto do modelo → HTML seguro: escapa tudo e só reconhece **negrito**
  const esc = s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  return esc.replace(/\*\*(.+?)\*\*/g, '<b>$1</b>').replace(/^#+\s*/gm, '');
}

function mostrarResposta({texto, explicacao, carregando, erro, uso, estado, pergunta, pendente}) {
  const el = $('#resposta-ia'); el.hidden = false; el.innerHTML = '';
  if (carregando) { el.append(E('div', {class: 'status'}, E('span', {class: 'giro'}), carregando)); return; }
  if (explicacao) el.append(E('div', {class: 'interpretacao'}, 'Interpretação: ' + explicacao));
  if (uso?.reaproveitada) el.append(E('div', {class: 'nota'}, 'Pergunta já feita antes: análise reaproveitada, sem consultar a IA. ',
    E('button', {type: 'button', class: 'link', onclick: () => perguntar(null, true)}, 'Montar de novo com a IA')));
  if (erro) el.append(E('div', {class: 'texto', style: 'color: var(--perigo)'}, erro));
  const caixa = E('div', {class: 'texto', html: texto ? textoResposta(texto) : ''});
  if (texto) el.append(caixa);
  const comentar = (estado && !pendente && ASSISTENTE.configurado) ? E('button', {type: 'button',
    title: 'Pede à IA um comentário sobre o resultado (envia só as primeiras linhas e os totais)', onclick: async (ev) => {
      ev.target.disabled = true; ev.target.textContent = 'Comentando…';
      try {
        const r = await api('/api/assistente/comentar', {method: 'POST', body: {pergunta, estado, vaga: VAGA + '-ia'}});
        texto = r.resposta; caixa.innerHTML = textoResposta(texto); ev.target.remove();
      } catch (e) { toast(e.message, 6000); ev.target.disabled = false; ev.target.textContent = 'Comentário da IA'; }
    }}, 'Comentário da IA') : null;
  el.append(E('div', {class: 'acoes'}, comentar,
    texto ? E('button', {type: 'button', onclick: async () => toast((await copiar(texto)) ? 'Resposta copiada' : 'Não foi possível copiar')}, 'Copiar resposta') : null,
    E('button', {type: 'button', onclick: () => { el.hidden = true; }}, 'Fechar')));
}

function aplicarEstadoAssistente(estado) {
  const {explicacao, ...resto} = estado;
  st.analise = null;
  carregarEstado(resto, null);
  lembrar();
  return explicacao;
}

async function perguntar(ev, semReaproveitar = false) {
  ev?.preventDefault();
  const pergunta = $('#pergunta').value.trim();
  if (!pergunta) { $('#pergunta').focus(); return; }
  ultimaPergunta = pergunta;
  if (!ASSISTENTE.configurado) { modoManual(pergunta); return; }
  $('#bt-perguntar').disabled = true;
  mostrarResposta({carregando: ' Interpretando a pergunta e montando a análise…'});
  try {
    const r = await api('/api/assistente/perguntar', {method: 'POST',
      body: {pergunta, vaga: VAGA + '-ia', fato: st.fato || FATO?.id, sem_reaproveitar: semReaproveitar}});
    const explicacao = aplicarEstadoAssistente(r.estado);
    mostrarResposta({texto: r.resposta, explicacao, uso: r.uso, estado: r.estado, pergunta, pendente: r.pendente});
  } catch (e) {
    mostrarResposta({erro: e.message});
  } finally { $('#bt-perguntar').disabled = false; }
}

async function modoManual(pergunta = $('#pergunta').value.trim()) {
  if (!pergunta) { toast('Escreva a pergunta na barra e clique em Modo manual'); $('#pergunta').focus(); return; }
  ultimaPergunta = pergunta;
  let prompt;
  try { prompt = (await api('/api/assistente/prompt', {method: 'POST', body: {pergunta, fato: st.fato || FATO?.id}})).prompt; }
  catch (e) { toast(e.message); return; }
  const colado = E('textarea', {placeholder: 'Cole aqui a resposta da IA (o JSON)…'});
  const aviso = E('p', {class: 'nota'});
  const passo3 = E('div', {class: 'passo', hidden: true});
  const corpo = E('div', {},
    ASSISTENTE.configurado ? null : E('p', {class: 'nota'}, 'Nenhum modelo de IA configurado (⋯ → Assistente de IA). Use qualquer chat de IA em três passos: o texto copiado já inclui o catálogo de variáveis, e a IA não acessa os dados.'),
    E('div', {class: 'passo'}, E('h5', {}, '1. Copie o pedido e cole num chat de IA (Claude, ChatGPT, Gemini e outros)'),
      E('div', {class: 'linha', style: 'display:flex; gap:6px; flex-wrap:wrap'},
        E('button', {type: 'button', class: 'primario', onclick: async () => toast((await copiar(prompt)) ? 'Pedido copiado: cole no chat de IA' : 'Não foi possível copiar')}, `Copiar pedido (${NF0.format(prompt.length)} caracteres)`),
        )),
    E('div', {class: 'passo'}, E('h5', {}, '2. Cole a resposta da IA e aplique'), colado, aviso,
      E('button', {type: 'button', class: 'primario', onclick: async () => {
        try {
          const r = await api('/api/assistente/aplicar', {method: 'POST', body: {texto: colado.value, pergunta: ultimaPergunta}});
          const explicacao = aplicarEstadoAssistente(r.estado);
          aviso.textContent = `Análise aplicada${explicacao ? ': ' + explicacao : ''}.`;
          passo3.hidden = false;
          mostrarResposta({explicacao, texto: 'Análise montada. Para uma resposta em linguagem humana, use o passo 3.'});
        } catch (e) { aviso.textContent = e.message; }
      }}, 'Aplicar análise')),
    passo3);
  passo3.append(E('h5', {}, '3. (Opcional) Resposta em linguagem humana'),
    E('p', {class: 'nota'}, 'Copia o resultado já agregado com instruções de redação; cole no chat de IA, na mesma conversa ou numa nova.'),
    E('button', {type: 'button', onclick: async () => {
      try {
        const r = await api('/api/assistente/prompt_resposta', {method: 'POST', body: {pergunta: ultimaPergunta, estado: JSON.parse(snapshot()), vaga: VAGA + '-ia'}});
        toast((await copiar(r.prompt)) ? 'Resultado copiado: cole no chat de IA' : 'Não foi possível copiar');
      } catch (e) { toast(e.message); }
    }}, 'Copiar resultado para o chat de IA'));
  dialogo('Assistente: modo manual (qualquer chat de IA)', corpo, [['Fechar']], 'min(760px, calc(100vw - 24px))');
}

// ------------------------------------------------------------------ configuração dos modelos de IA (fila com prioridade)
async function configurarIA() {
  let d;
  try { d = await api('/api/assistente/fila'); } catch (e) { toast(e.message, 6000); return; }
  let fila = d.fila.map(i => ({...i}));
  const P = d.provedores;
  const lista = E('div', {class: 'ia-fila'});
  const locais = E('div', {class: 'ia-locais'});
  const ordemProv = Object.keys(P);
  const ro = !d.pode_editar;

  const campo = (rot, el) => E('label', {class: 'ia-campo'}, E('span', {}, rot), el);
  const desenhar = () => {
    lista.innerHTML = '';
    if (!fila.length) lista.append(E('p', {class: 'nota'}, d.configuracao_antiga
      ? 'A fila ainda não foi criada aqui. Importe a configuração antiga para editá-la, ou adicione modelos: ao gravar, a fila nova substitui a antiga.'
      : 'Nenhum modelo na fila. Sem modelos, o botão Perguntar abre o modo manual (copiar e colar em qualquer chat de IA).'));
    fila.forEach((it, n) => {
      const p = P[it.provedor] || {campos: []};
      const res = E('span', {class: 'nota ia-resultado'});
      const sugestoes = E('datalist', {id: `ia-modelos-${n}`});
      const inpModelo = E('input', {type: 'text', value: it.modelo || '', list: `ia-modelos-${n}`, disabled: ro,
        placeholder: p.exemplo ? `por exemplo, ${p.exemplo}` : 'nome do modelo no provedor', oninput: (e) => { it.modelo = e.target.value.trim(); }});
      const extra = [];
      if (p.campos.includes('chave')) extra.push(campo('Chave de API', E('input', {type: 'password', autocomplete: 'off', disabled: ro,
        placeholder: it.tem_chave ? 'chave gravada (deixe em branco para manter)' : 'cole a chave', oninput: (e) => { it.chave = e.target.value.trim(); }})));
      if (p.campos.includes('projeto')) extra.push(campo('Projeto do Google Cloud', E('input', {type: 'text', value: it.projeto || '', disabled: ro, oninput: (e) => { it.projeto = e.target.value.trim(); }})));
      if (p.campos.includes('regiao')) extra.push(campo('Região', E('input', {type: 'text', value: it.regiao || '', disabled: ro,
        placeholder: it.provedor === 'bedrock' ? 'us-east-1' : 'global', oninput: (e) => { it.regiao = e.target.value.trim(); }})));
      if (p.campos.includes('endereco')) extra.push(campo('Endereço do serviço', E('input', {type: 'url', value: it.endereco || '', disabled: ro,
        placeholder: 'http://localhost:8000/v1', oninput: (e) => { it.endereco = e.target.value.trim(); }})));
      const mover = (k) => { const m = n + k; if (m < 0 || m >= fila.length) return; [fila[n], fila[m]] = [fila[m], fila[n]]; desenhar(); };
      lista.append(E('div', {class: 'ia-item' + (it.ativo === false ? ' inativo' : '')},
        E('div', {class: 'ia-topo'},
          E('b', {class: 'ia-ordem', title: 'Ordem de tentativa'}, `${n + 1}º`),
          E('input', {type: 'checkbox', checked: it.ativo !== false, disabled: ro, title: 'Usar este modelo', 'aria-label': 'Usar este modelo',
            onchange: (e) => { it.ativo = e.target.checked; desenhar(); }}),
          E('select', {disabled: ro, 'aria-label': 'Provedor', onchange: (e) => { it.provedor = e.target.value; it.chave = ''; desenhar(); }},
            ordemProv.map(k => E('option', {value: k, selected: k === it.provedor}, P[k].rotulo))),
          ro ? null : E('span', {class: 'ia-botoes'},
            E('button', {type: 'button', class: 'icone', title: 'Subir na ordem', 'aria-label': 'Subir na ordem', disabled: n === 0, onclick: () => mover(-1)}, '↑'),
            E('button', {type: 'button', class: 'icone', title: 'Descer na ordem', 'aria-label': 'Descer na ordem', disabled: n === fila.length - 1, onclick: () => mover(1)}, '↓'),
            E('button', {type: 'button', title: 'Remover da fila', onclick: () => { fila.splice(n, 1); desenhar(); }}, 'Remover'))),
        E('label', {class: 'nota', title: 'Modelos rápidos (pequenos ou baratos) montam a análise primeiro; os demais só entram se a resposta deles não passar na validação.'},
          E('input', {type: 'checkbox', checked: !!it.rapido, disabled: ro, onchange: (e) => { it.rapido = e.target.checked; }}),
          ' Modelo rápido: tenta primeiro; os demais só se ele errar'),
        E('div', {class: 'ia-campos'}, campo('Modelo', E('span', {class: 'ia-modelo'}, inpModelo, sugestoes,
          ro ? null : E('button', {type: 'button', title: 'Buscar os modelos disponíveis no provedor', onclick: async () => {
            res.textContent = 'Buscando modelos…';
            try {
              const r = await api('/api/assistente/modelos', {method: 'POST', body: {item: it}});
              sugestoes.innerHTML = ''; sugestoes.append(...r.modelos.map(m => E('option', {value: m})));
              res.textContent = r.modelos.length ? `${quantas(r.modelos.length, 'modelos')} disponíveis: clique no campo Modelo para escolher.` : 'O provedor não informou modelos.';
            } catch (e) { res.textContent = e.message; }
          }}, 'Listar'))), extra),
        ro ? null : E('div', {class: 'ia-teste'}, E('button', {type: 'button', onclick: async () => {
          res.textContent = 'Testando…';
          try {
            const r = await api('/api/assistente/testar', {method: 'POST', body: {item: it}});
            res.textContent = r.ok ? `Funcionando (respondeu em ${NF1.format(r.segundos)} s).` : r.erro;
            res.classList.toggle('ruim', !r.ok);
          } catch (e) { res.textContent = e.message; }
        }}, 'Testar'), res)));
    });
  };

  const procurarLocais = async () => {
    locais.textContent = 'Procurando Ollama e LM Studio neste computador…';
    try {
      const r = await api('/api/assistente/locais');
      locais.innerHTML = '';
      if (!r.locais.length) {
        locais.append(E('p', {class: 'nota'}, 'Nenhum modelo local encontrado. Para usar um modelo no próprio computador, sem enviar nada para a internet, instale o ',
          E('a', {href: 'https://ollama.com', target: '_blank', rel: 'noopener noreferrer'}, 'Ollama'), ' ou o ',
          E('a', {href: 'https://lmstudio.ai', target: '_blank', rel: 'noopener noreferrer'}, 'LM Studio'),
          ', baixe um modelo por ele e clique de novo em "Procurar modelos locais". Modelos pequenos podem errar mais na montagem das análises.'));
        return;
      }
      for (const l of r.locais) locais.append(E('div', {class: 'ia-local'}, E('b', {}, l.rotulo), ': ',
        l.modelos.length ? l.modelos.map(m => E('button', {type: 'button', title: 'Adicionar à fila', onclick: () => { fila.push({provedor: l.provedor, modelo: m, ativo: true}); desenhar(); }}, `+ ${m}`))
                         : E('span', {class: 'nota'}, 'rodando, mas sem modelos baixados.')));
    } catch (e) { locais.textContent = e.message; }
  };

  const corpo = E('div', {class: 'dlg-ia'},
    E('p', {class: 'nota'}, 'O assistente tenta os modelos na ordem da fila: se um estiver no limite de uso, sobrecarregado ou sem resposta, passa ao seguinte. Vale qualquer provedor: Claude, Gemini, ChatGPT, Mistral, Grok, DeepSeek, Amazon Nova, e modelos abertos (Llama, Qwen, Gemma, Granite, Kimi, MiniMax e outros) pelos serviços compatíveis ou num modelo local.'),
    E('p', {class: 'nota'}, 'O que vai para o modelo: a pergunta, a lista de variáveis do catálogo e as tabelas já agregadas do resultado. Registros individuais nunca são enviados. Com um modelo local, nada sai do computador.'),
    ro ? E('p', {class: 'aviso'}, 'Por segurança, a fila só pode ser alterada no próprio computador onde o Tabulador SUS está instalado.') : null,
    d.configuracao_antiga ? E('p', {class: 'aviso'}, 'Em uso: a configuração antiga do Gemini (bi.toml). ',
      ro ? null : E('button', {type: 'button', onclick: async () => { try { fila = (await api('/api/assistente/fila', {method: 'POST', body: {importar_antiga: true}})).fila; d.configuracao_antiga = false; desenhar(); toast('Configuração antiga importada para a fila.'); } catch (e) { toast(e.message); } }}, 'Importar para editar')) : null,
    lista,
    ro ? null : E('div', {class: 'ia-acoes'},
      E('button', {type: 'button', onclick: () => { fila.push({provedor: 'anthropic', modelo: '', ativo: true}); desenhar(); }}, 'Adicionar modelo'),
      E('button', {type: 'button', onclick: procurarLocais}, 'Procurar modelos locais')),
    locais);
  desenhar();
  const gravar = async () => {
    try {
      const r = await api('/api/assistente/fila', {method: 'POST', body: {fila}});
      ASSISTENTE = await api('/api/assistente'); atualizarBotaoPerguntar();
      toast(r.fila.length ? `Fila gravada: ${quantas(r.fila.length, 'modelos')}.` : 'Fila vazia: o assistente usará o modo manual.');
    } catch (e) { toast(e.message, 6000); return false; }
  };
  dialogo('Assistente de IA', corpo, ro ? [['Fechar']] : [['Cancelar'], ['Gravar', gravar, true]], 'min(860px, calc(100vw - 24px))');
}

function atualizarBotaoPerguntar() {
  $('#bt-perguntar').title = ASSISTENTE.configurado
    ? `${ASSISTENTE.modelo}${ASSISTENTE.quantos > 1 ? ` (e mais ${ASSISTENTE.quantos - 1} na fila)` : ''}`
    : 'Sem modelos configurados: abre o modo manual';
}

async function iniciarAssistente() {
  try { ASSISTENTE = await api('/api/assistente'); } catch { ASSISTENTE = {configurado: false}; }
  atualizarBotaoPerguntar();
  $('#form-pergunta').addEventListener('submit', perguntar);
  $('#bt-manual').addEventListener('click', () => modoManual());
}

// largura do painel de variáveis: arrastar a borda direita (lembrada neste navegador)
function iniciarLarguraPainel() {
  const raiz = document.documentElement;
  const aplicar = (w) => raiz.style.setProperty('--largura-painel', Math.max(200, Math.min(560, w)) + 'px');
  try { const w = Number(localStorage.getItem('tabsus.largura_painel')); if (w) aplicar(w); } catch { /* */ }
  const alca = E('div', {class: 'alca-painel', title: 'Arraste para alargar o painel (duplo clique volta ao padrão)', role: 'separator', 'aria-orientation': 'vertical'});
  $('#painel').append(alca);
  alca.addEventListener('pointerdown', (e) => {
    e.preventDefault(); alca.setPointerCapture(e.pointerId); document.body.classList.add('redimensionando');
    const mover = (ev) => aplicar(ev.clientX);
    const soltar = () => { alca.removeEventListener('pointermove', mover); document.body.classList.remove('redimensionando');
      try { localStorage.setItem('tabsus.largura_painel', parseInt(getComputedStyle(raiz).getPropertyValue('--largura-painel'))); } catch { /* */ }
      grafico?.resize(); };
    alca.addEventListener('pointermove', mover); alca.addEventListener('pointerup', soltar, {once: true});
  });
  alca.addEventListener('dblclick', () => { raiz.style.removeProperty('--largura-painel'); try { localStorage.removeItem('tabsus.largura_painel'); } catch { /* */ } grafico?.resize(); });
}

// ------------------------------------------------------------------ início
async function iniciar() {
  iniciarZonas();
  $('#sel-fato').addEventListener('change', (e) => {
    const tinha = st.linhas.length || st.colunas.length || st.filtros.itens.length;
    escolherFato(e.target.value);
    if (tinha) toast('A análise da tabela anterior ficou guardada: volte a ela pelo seletor ou desfaça (Ctrl+Z).', 4500);
  });
  let tb; $('#busca').addEventListener('input', () => { clearTimeout(tb); tb = setTimeout(renderPainel, 150); });
  $('#bt-nova').addEventListener('click', () => { const r = st.recorte; st = {...novoEstado(FATO.id), recorte: r}; st.valores = valoresPadrao(); confirmar(); });
  $('#bt-abrir').addEventListener('click', abrir);
  $('#bt-salvar').addEventListener('click', salvar);
  $('#bt-desfazer').addEventListener('click', desfazer);
  $('#bt-refazer').addEventListener('click', refazer);
  $('#bt-executar').addEventListener('click', () => consultar(true));
  $('#bt-cancelar').addEventListener('click', async () => { seqConsulta++; executando = false; $('#bt-cancelar').hidden = true; $('#bt-executar').disabled = false; statusTexto('Cancelada.');
                                                            await api('/api/cancelar', {method: 'POST', body: {vaga: VAGA}}).catch(() => {}); });
  $('#bt-sql').addEventListener('click', verSQL);
  $('#bt-exportar').addEventListener('click', (e) => { e.stopPropagation(); $('#menu-exportar').hidden = !$('#menu-exportar').hidden; });
  for (const b of $$('#menu-exportar button')) b.addEventListener('click', () => { $('#menu-exportar').hidden = true; exportar(b.dataset.formato); });
  document.addEventListener('click', (e) => { if (!e.target.closest('#bt-exportar')) $('#menu-exportar').hidden = true; });
  $('#sel-metrica-grafico').addEventListener('change', (e) => { st.grafico_metrica = Number(e.target.value); confirmar(true, false); renderResultado(); });
  $('#auto').addEventListener('change', () => { try { localStorage.setItem('tabsus.auto', $('#auto').checked ? '1' : '0'); } catch { /* */ } if ($('#auto').checked) agendar(); });
  try { if (localStorage.getItem('tabsus.auto') === '0') $('#auto').checked = false; } catch { /* */ }
  $('#bt-menu').addEventListener('click', (e) => { e.stopPropagation(); $('#menu').hidden = !$('#menu').hidden; });
  document.addEventListener('click', (e) => { if (!e.target.closest('.menu-wrap')) $('#menu').hidden = true; });
  for (const b of $$('#menu button')) b.addEventListener('click', () => acaoMenu(b.dataset.acao));
  $('#pg-status').addEventListener('click', (e) => { e.stopPropagation(); mostrarAtualizacoes(); });
  aplicarTema(lidoTema());
  // endereço com #dados ou #maquina abre direto o diálogo (primeira execução do aplicativo, atalhos)
  if (location.hash === '#dados') gerenciarDados(); else if (location.hash === '#maquina') usoMaquina(); else if (location.hash === '#ia') configurarIA();
  for (const b of $$('#combinar button')) b.addEventListener('click', () => { st.filtros.op = b.dataset.op; confirmar(); });
  // painel de variáveis e assistente: ocultáveis, com a escolha lembrada
  const lembrarUi = (k, v) => { try { localStorage.setItem(k, v ? '1' : '0'); } catch { /* sem armazenamento */ } };
  const lidoUi = (k, padrao) => { try { const v = localStorage.getItem(k); return v === null ? padrao : v === '1'; } catch { return padrao; } };
  const celular = () => window.matchMedia('(max-width: 860px)').matches;
  iniciarLarguraPainel();
  const mostrarPainel = (on) => { $('.corpo').classList.toggle('sem-painel', !on); $('#bt-painel').setAttribute('aria-pressed', String(on)); };
  mostrarPainel(lidoUi('tabsus.painel', true));
  $('#bt-painel').addEventListener('click', () => {
    if (celular()) { $('#painel').classList.toggle('aberto'); return; }
    const on = $('.corpo').classList.contains('sem-painel');
    mostrarPainel(on); lembrarUi('tabsus.painel', on); grafico?.resize();
  });
  const mostrarAssistente = (on, foco) => {
    $('#assistente').hidden = !on; $('#bt-assistente').setAttribute('aria-pressed', String(on));
    if (on && foco) $('#pergunta').focus();
  };
  mostrarAssistente(lidoUi('tabsus.assistente', false));
  $('#bt-assistente').addEventListener('click', () => {
    const on = $('#assistente').hidden; mostrarAssistente(on, true); lembrarUi('tabsus.assistente', on);
  });
  document.addEventListener('keydown', (e) => {
    if ($('#dlg').open) return;
    const mod = e.ctrlKey || e.metaKey;
    if (mod && e.key.toLowerCase() === 'z' && !e.shiftKey) { e.preventDefault(); desfazer(); }
    else if (mod && (e.key.toLowerCase() === 'y' || (e.key.toLowerCase() === 'z' && e.shiftKey))) { e.preventDefault(); refazer(); }
    else if (mod && e.key.toLowerCase() === 's') { e.preventDefault(); salvar(); }
    else if (e.key === 'Escape') fecharPop();
  });

  await atualizarStatus();
  setInterval(atualizarStatus, 30000);
  carregarAvisos(); setInterval(carregarAvisos, 600000);
  iniciarAssistente();
  try { await carregarCatalogo(); }
  catch (e) {
    $('#area').append(E('div', {class: 'vazio'}, E('h3', {}, 'Catálogo indisponível'), e.message));
    return;
  }
  const anterior = lembrado();
  if (anterior?.fato && CAT.fatos.some(f => f.id === anterior.fato)) {
    const vars = new Map(CAT.fatos.find(f => f.id === anterior.fato).vars.map(v => [v.id, v]));
    const ok = [...anterior.linhas, ...anterior.colunas, ...anterior.filtros.itens].every(d => vars.has(d.var));
    if (ok) { carregarEstado(anterior, anterior.analise || null); return; }   // variável sumiu do catálogo: começa do zero
  }
  hist.pilha = [snapshot()]; hist.pos = 0; atualizarBotoes();
  agendar();
}

iniciar();
