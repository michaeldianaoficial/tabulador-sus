# SPDX-License-Identifier: AGPL-3.0-or-later
"""Contexto do assistente: o que a pergunta precisa, no formato mais curto possível.

1. Conjunto: escolhido pela pergunta (palavras-chave e vocabulário de cada conjunto), sem chamar o modelo; na
   dúvida, os dois mais prováveis. O conjunto aberto na interface desempata.
2. Variáveis: todas as do conjunto, com os códigos e nomes das categorias pequenas (até 50 códigos). Uma lista
   parcial, escolhida por palavras, deixava de fora o que a pergunta pedia com outras palavras.
3. UFs e anos citados na pergunta: reconhecidos aqui e enviados ao modelo; o recorte é completado se ele esquecer.
4. Formato: apelidos curtos (v12) no lugar dos ids, convertidos de volta no servidor; uma letra para o tipo.

Tudo em Python, sem modelo de linguagem: funciona com qualquer provedor, ou sem nenhum (modo manual).
"""
from __future__ import annotations

import logging
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field

from .metadados import Catalogo, Var, agregacoes, graos

log = logging.getLogger("tabsus.bi")

# ------------------------------------------------------------------ texto

STOP = set("""a o e é de da do das dos em no na nos nas um uma uns umas por para pra com sem que qual quais quanto
quantos quantas quanta como onde quando entre sobre ao aos à às se seu sua seus suas mais menos ou cada pelo pela pelos
pelas foi foram ser ter tem há houve meu minha nosso nossa isso este esta esse essa ano anos mês meses total número
numero quantidade dados mostre mostrar liste listar qual quais me dê dar ver veja""".split())


def dobrar(t: str) -> str:
    """Minúsculas sem acento."""
    return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")


def radicais(t: str) -> list[str]:
    """Palavras sem acento e sem as vazias, cortadas em 6 letras (singular e plural, masculino e feminino juntos)."""
    out = []
    for p in re.findall(r"[a-z0-9]+", dobrar(t)):
        if p in STOP or (len(p) < 2 and not p.isdigit()):
            continue
        out.append(p[:6] if not p.isdigit() else p)
    return out


# sinônimos: palavra da pergunta (radical) → palavras do catálogo que ela também deve achar
_SIN = {
    "mulher": "sexo feminino", "homem": "sexo masculino", "homens": "sexo masculino",
    "mascul": "sexo", "femini": "sexo", "genero": "sexo",
    "idoso": "idade faixa etaria", "idosos": "idade faixa etaria", "crianc": "idade faixa etaria",
    "jovens": "idade faixa etaria", "adoles": "idade faixa etaria", "bebes": "idade faixa etaria",
    "etaria": "idade faixa", "anos": "idade",
    "cidade": "municipio", "cidades": "municipio", "local": "municipio", "regiao": "regiao saude",
    "macror": "macrorregiao", "estado": "uf", "estados": "uf",
    "hospit": "estabelecimento", "unidad": "estabelecimento", "clinic": "estabelecimento", "cnes": "estabelecimento",
    "mortes": "obito", "morte": "obito", "morrer": "obito", "faleci": "obito", "mortal": "obito",
    "custo": "valor", "custos": "valor", "gasto": "valor", "gastos": "valor", "pago": "valor", "dinhei": "valor",
    "reais": "valor", "financ": "financiamento",
    "doenca": "diagnostico cid", "causa": "diagnostico cid", "causas": "diagnostico cid",
    "agravo": "diagnostico cid", "cancer": "diagnostico cid neoplasia", "tumor": "diagnostico neoplasia",
    "infart": "diagnostico cid", "avc": "diagnostico cid", "diabet": "diagnostico cid", "hipert": "diagnostico cid",
    "covid": "diagnostico cid", "pneumo": "diagnostico cid", "cid": "diagnostico", "ciap": "diagnostico",
    "cirurg": "procedimento", "operac": "procedimento", "exame": "procedimento", "exames": "procedimento",
    "sigtap": "procedimento", "consul": "procedimento", "quimio": "procedimento forma", "radiot": "procedimento forma",
    "hemodi": "procedimento forma", "dialis": "procedimento forma", "parto": "procedimento", "partos": "procedimento",
    "cesare": "procedimento", "transp": "procedimento",
    "uti": "uti", "intens": "uti", "perman": "permanencia", "dias": "permanencia diarias", "diaria": "diarias",
    "fluxo": "municipio residencia estabelecimento", "fluxos": "municipio residencia estabelecimento",
    "desloc": "municipio residencia estabelecimento", "evasao": "municipio residencia estabelecimento",
    "reside": "residencia municipio", "morado": "residencia municipio", "pacien": "paciente",
    "raca": "raca cor", "negro": "raca cor", "negros": "raca cor", "pardos": "raca cor", "indige": "raca etnia",
    "profis": "profissional ocupacao cbo categoria", "medico": "ocupacao cbo profissional categoria",
    "enferm": "ocupacao cbo profissional categoria", "equipe": "equipe tipo", "esf": "equipe",
    "carate": "carater atendimento", "urgenc": "carater atendimento", "eletiv": "carater atendimento",
    "mensal": "mes", "mes": "mes", "evoluc": "ano mes", "tenden": "ano mes", "serie": "ano mes",
    "trimes": "trimestre", "gestao": "gestao", "natura": "natureza juridica", "privad": "natureza juridica esfera",
    "public": "natureza juridica esfera", "filant": "natureza juridica",
    "motivo": "motivo", "desfec": "desfecho", "leito": "leito modalidade", "leitos": "leito modalidade",
    "ocupac": "ocupacao leito",
}
SINONIMOS = {k: radicais(v) for k, v in _SIN.items()}

# palavras que apontam para um conjunto (radicais); "aps" vale para todas as tabelas da Atenção Primária
CONJUNTOS = {
    "sih.rd": "internacao internacoes internado internados aih aihs hospitalar hospitalares hospitalizacao obito obitos "
              "mortalidade permanencia uti diarias alta saida item itens ato atos sp parto partos cesarea cesareas "
              "cirurgia cirurgias fluxo fluxos residencia evasao",
    "sia.pa": "ambulatorial ambulatoriais ambulatorio sia bpa apac raas consulta consultas exame exames quimioterapia "
              "radioterapia hemodialise dialise producao aprovada apresentada fisioterapia",
    "sih.ocupacao": "ocupacao leito leitos pacientes-dia taxa de ocupacao lotacao",
    "aps": "atencao primaria aps basica ubs esf e-sus siaps ciap ciap2 equipe familia visita visitas domiciliar "
           "domiciliares agente comunitario acs odontologico odontologicos dentista coletiva coletivas",
}
_PRATICA = {"ai": "atendimento atendimentos individual individuais consulta consultas",
            "od": "odontologico odontologicos dentista bucal", "pr": "procedimento procedimentos",
            "vd": "visita visitas domiciliar domiciliares agente acs", "ac": "coletiva coletivas atividade grupo grupos"}


# ------------------------------------------------------------------ tipos curtos

def tipo_curto(v: Var) -> str:
    """'' categoria comum (só contagem distinta); F só filtro; G geográfica (mapa); T data (grao: mes, ano...);
    O código ordenável (mínimo/máximo); N número somável (soma, média, mediana); I identificador; X derivada."""
    if v.somente_filtro:
        return "F"
    ag, gr = agregacoes(v), graos(v)
    if not ag:
        return "X"
    if "soma" in ag:
        return "N"
    if gr and gr[0] == "mes":
        return "T"
    if v.classe == "identificador":
        return "I"
    if v.geo:
        return "G"
    if "minimo" in ag:
        return "O"
    return ""


LEGENDA = ("Variáveis: apelido|rótulo (variável superior)|tipo. Tipos: vazio = categoria (conta-se com contagem_distinta); "
           "G = geográfica (pode ir para o mapa); T = data (grao: mes, ano, trimestre, mes_do_ano, dia, dia_semana); "
           "O = código ordenável (contagem_distinta, minimo, maximo); N = número (soma, media, mediana, minimo, maximo; "
           "grao: inteiro, exato); I = identificador; F = SÓ FILTRO (nunca em linhas, colunas ou valores); "
           "X = derivada (só linhas, colunas e filtros).")


# ------------------------------------------------------------------ índice do catálogo

@dataclass
class Indice:
    gerado_em: str
    apelido: dict[str, str] = field(default_factory=dict)      # id → v12
    var_de: dict[str, str] = field(default_factory=dict)       # v12 → id
    vocab_fato: dict[str, Counter] = field(default_factory=dict)


_indice: Indice | None = None


def _visiveis(cat: Catalogo, fato: str) -> list[Var]:
    return sorted((v for v in cat.vars.values() if v.fato == fato and not v.oculta), key=lambda v: v.ordem)


def indice(cat: Catalogo) -> Indice:
    global _indice
    if _indice is not None and _indice.gerado_em == cat.gerado_em:
        return _indice
    ix = Indice(cat.gerado_em)
    n = 0
    for f in cat.fatos.values():
        voc = Counter(radicais(f"{f.rotulo} {f.registro} {' '.join(f.pastas)}"))
        for m in f.metricas:
            voc.update(radicais(m["rotulo"]))
        for v in _visiveis(cat, f.id):
            n += 1
            ix.apelido[v.id], ix.var_de[f"v{n}"] = f"v{n}", v.id
            voc.update(radicais(v.rotulo))
        ix.vocab_fato[f.id] = voc
    _indice = ix
    return ix


def _termos(pergunta: str) -> list[str]:
    ts = radicais(pergunta)
    extra = [s for t in ts for s in SINONIMOS.get(t, [])]
    return ts + extra


# ------------------------------------------------------------------ 1. conjunto

def escolher_fatos(cat: Catalogo, pergunta: str, fato_atual: str | None = None) -> list[str]:
    """Os conjuntos mais prováveis (1 ou 2), sem chamar modelo."""
    ix = indice(cat)
    q = dobrar(pergunta)
    ts = set(_termos(pergunta))
    candidatos = [f for f in cat.fatos.values() if f.no_seletor]
    pont: dict[str, float] = {}
    familia = {k: set(radicais(v)) for k, v in CONJUNTOS.items()}
    for f in candidatos:
        fam = "aps" if f.id.startswith("aps.") else f.id
        s = 4.0 * len(ts & familia.get(fam, set()))
        s += 1.0 * sum(1 for t in ts if t in ix.vocab_fato[f.id]) / 3
        if fam == "aps" and s >= 4:   # só com algo que aponte para a Atenção Primária: escolhe a tabela
            pr = f.id.split(".")[1].split("_")[0]
            s += 3.0 * len(ts & set(radicais(_PRATICA.get(pr, ""))))
            if "diagnostico" in f.id and (ts & set(radicais("diagnostico cid ciap ciap2 doenca problema hipertensao diabetes"))):
                s += 3
            if "profissional" in f.id and (ts & set(radicais("profissional categoria equipe medico enfermeiro agente"))):
                s += 3
            if f.id == "aps.pr_sigtap" and "sigtap" in q:
                s += 3
            if f.id == "aps.vd_motivo" and (ts & set(radicais("motivo desfecho"))):
                s += 3
        # "internações em leitos de psiquiatria" é pergunta de internações (especialidade do leito), não de ocupação:
        # a ocupação só vale com palavra própria dela (ocupação, lotação, pacientes-dia)
        if f.id == "sih.ocupacao" and ts & familia["sih.rd"] and not ts & set(radicais("ocupacao lotacao pacientes-dia")):
            s -= 4
        if f.id == fato_atual:
            s += 1.5
        pont[f.id] = s
    ordem = sorted(pont, key=lambda k: -pont[k])
    if not ordem:
        return [fato_atual] if fato_atual in cat.fatos else list(cat.fatos)[:1]
    if pont[ordem[0]] <= 1.5:   # nada na pergunta aponta para um conjunto: o aberto na interface, senão internações
        base = fato_atual if fato_atual in pont else ("sih.rd" if "sih.rd" in pont else ordem[0])
        return [base]
    if len(ordem) > 1 and pont[ordem[1]] >= 0.75 * pont[ordem[0]]:
        return ordem[:2]
    return ordem[:1]


# ------------------------------------------------------------------ UFs e anos citados

UF_NOMES = {
    "AC": "acre", "AL": "alagoas", "AM": "amazonas", "AP": "amapa", "BA": "bahia", "CE": "ceara",
    "DF": "distrito federal", "ES": "espirito santo", "GO": "goias", "MA": "maranhao", "MG": "minas gerais",
    "MS": "mato grosso do sul", "MT": "mato grosso", "PA": "para", "PB": "paraiba", "PE": "pernambuco", "PI": "piaui",
    "PR": "parana", "RJ": "rio de janeiro", "RN": "rio grande do norte", "RO": "rondonia", "RR": "roraima",
    "RS": "rio grande do sul", "SC": "santa catarina", "SE": "sergipe", "SP": "sao paulo", "TO": "tocantins"}
UF_IBGE = {"RO": 11, "AC": 12, "AM": 13, "RR": 14, "PA": 15, "AP": 16, "TO": 17, "MA": 21, "PI": 22, "CE": 23,
           "RN": 24, "PB": 25, "PE": 26, "AL": 27, "SE": 28, "BA": 29, "MG": 31, "ES": 32, "RJ": 33, "SP": 35,
           "PR": 41, "SC": 42, "RS": 43, "MS": 50, "MT": 51, "GO": 52, "DF": 53}


def ufs_citadas(pergunta: str) -> list[str]:
    """Siglas das UFs citadas pelo nome ("Minas Gerais", "no Pará") ou pela sigla em maiúsculas ("MG").
    O nome da capital igual ao da UF (São Paulo, Rio de Janeiro) conta como a UF; "município de São Paulo"
    também, e o modelo decide."""
    q = " " + re.sub(r"[^a-z ]+", " ", dobrar(pergunta)) + " "
    achadas = []
    # nomes mais longos primeiro: "mato grosso do sul" antes de "mato grosso", "rio grande do norte" antes de "rio"
    for uf, nome in sorted(UF_NOMES.items(), key=lambda x: -len(x[1])):
        padrao = f" (?:no |na |em |do |da |de |o |a )?{nome} " if uf != "PA" else r" (?:no |do |o |estado do )para "
        if re.search(padrao, q):
            achadas.append(uf)
            q = re.sub(f" {nome} ", " ", q)
    for sig in re.findall(r"\b([A-Z]{2})\b", pergunta):
        if sig in UF_NOMES and sig not in achadas:
            achadas.append(sig)
    return achadas


def anos_citados(pergunta: str) -> tuple[int, int] | None:
    """(de, até) quando a pergunta cita anos: "em 2025", "de 2020 a 2024", "entre 2019 e 2023"."""
    anos = [int(a) for a in re.findall(r"\b(20[0-3][0-9])\b", pergunta)]
    if not anos:
        return None
    return min(anos), max(anos)


def recorte_citado(e: dict, pergunta: str, cat: Catalogo) -> dict:
    """Completa o recorte com as UFs e os anos citados na pergunta quando o modelo os deixou de fora, e troca o
    filtro de município pelo código da UF ("começa com 31", "em [31]") pelo recorte da UF."""
    rec = e.get("recorte") if isinstance(e.get("recorte"), dict) else {}
    e["recorte"] = rec
    ufs = ufs_citadas(pergunta)
    filtros = e.get("filtros") if isinstance(e.get("filtros"), dict) else {}
    itens = filtros.get("itens") or []
    codigos_uf = {str(c): uf for uf, c in UF_IBGE.items()}
    resid = False
    novos = []
    for it in itens:
        v = cat.vars.get(it.get("var") or "") if isinstance(it, dict) else None
        vals = [str(x) for x in it.get("valores") or []] if v else []
        if v is not None and "resid" in dobrar(v.rotulo + " " + (cat.vars[v.pai].rotulo if v.pai in cat.vars else "")):
            resid = True
            novos.append(it)
            continue
        # filtro pela UF do estabelecimento escrito como prefixo do código do município: vai para o recorte
        if (v is not None and v.geo and vals and all(x in codigos_uf for x in vals)
                and it.get("op") in ("comeca", "em", "igual")):
            rec["ufs"] = sorted(set(rec.get("ufs") or []) | {codigos_uf[x] for x in vals})
            continue
        novos.append(it)
    if itens:
        filtros["itens"] = novos
    if ufs and not rec.get("ufs") and not resid:
        rec["ufs"] = ufs
    anos = anos_citados(pergunta)
    if anos and not rec.get("de"):
        rec["de"], rec["ate"] = anos
    return sem_dimensoes_fixas(e, pergunta, cat)


def sem_dimensoes_fixas(e: dict, pergunta: str, cat: Catalogo) -> dict:
    """Tira das linhas e colunas o que o filtro ou o recorte já fixa e a pergunta não pede para abrir: a própria
    variável filtrada com um só valor e uma variável da mesma família (capítulo filtrado, diagnóstico na linha),
    quando o nome delas não aparece na pergunta, e a UF quando a pergunta cita uma só UF e não pede "por UF"."""
    q = dobrar(pergunta)
    filtrados: dict[str, int] = {}
    for it in (e.get("filtros") or {}).get("itens") or []:
        if isinstance(it, dict) and it.get("var") in cat.vars and it.get("op") in ("em", "igual", "comeca"):
            filtrados[it["var"]] = len(it.get("valores") or [])
    familia = {(cat.vars[i].pai or i) for i in filtrados}
    ufs = (e.get("recorte") or {}).get("ufs") or []
    por_uf = re.search(r"\b(por|entre|cada) (uf|ufs|estados?|unidades? da federacao)\b|\bresid", q)

    def citado(v: Var) -> bool:
        rot = re.sub(r"\(.*?\)", " ", dobrar(v.rotulo))
        return any(len(p) >= 5 and p in q for p in re.findall(r"[a-z]+", rot))

    def fica(d) -> bool:
        v = cat.vars.get(d.get("var") or "") if isinstance(d, dict) else None
        if v is None:
            return True
        if v.geo in ("uf_sigla", "uf_ibge") and len(ufs) == 1 and not por_uf:
            return False
        if citado(v):
            return True
        if filtrados.get(v.id) == 1 or (v.id not in filtrados and (v.pai or v.id) in familia):
            return False
        return True

    for chave in ("linhas", "colunas"):
        if isinstance(e.get(chave), list):
            e[chave] = [d for d in e[chave] if fica(d)]
    return e


# ------------------------------------------------------------------ 2. variáveis

# ------------------------------------------------------------------ 3. texto do contexto

MAX_CODIGOS = 1300   # caracteres da lista de códigos de uma variável


def bloco_fato(cat: Catalogo, fato: str, ids: list[str] | None, codigos: dict | None = None) -> str:
    """Um conjunto: cabeçalho, métricas prontas e variáveis (todas, ou só as escolhidas). `codigos`: {id: [(código,
    nome)]} das categorias pequenas, escritos na linha da variável (uma lista repetida vira "códigos como vN")."""
    ix = indice(cat)
    f = cat.fatos[fato]
    out = [f"## CONJUNTO {f.id} — {f.rotulo} (cada registro = {f.registro})"]
    rec = f.recorte or {}
    if rec.get("ano"):
        out.append(f"Anos: {rec['ano']['valores'][0]}–{rec['ano']['valores'][-1]}.")
    out.append("Métricas prontas: " + "; ".join(f"{m['id']}={m['rotulo']}" for m in f.metricas))
    vs = _visiveis(cat, fato) if ids is None else [cat.vars[i] for i in ids]
    vistos: dict[tuple, str] = {}
    for v in vs:
        pai = cat.vars.get(v.pai) if v.pai else None
        rot = f"{v.rotulo} ({pai.rotulo})" if pai and pai.fato == fato else v.rotulo
        tp = tipo_curto(v)
        linha = f"{ix.apelido[v.id]}|{rot}" + (f"|{tp}" if tp else "")
        lista = (codigos or {}).get(v.id)
        if lista:
            chave = tuple(lista)
            if chave in vistos:
                linha += f" — códigos como {vistos[chave]}"
            else:
                vistos[chave] = ix.apelido[v.id]
                por_nome: dict[str, list] = {}   # códigos com o mesmo nome juntos ("0,5,7=Em branco")
                for c, r in lista:
                    por_nome.setdefault(r, []).append(str(c))
                texto = "; ".join(f"{','.join(cs)}={r}" for r, cs in por_nome.items())
                if len(texto) <= MAX_CODIGOS:   # listas longas demais (subgrupos da CBO) ficam de fora
                    linha += " — códigos: " + texto
        out.append(linha)
    if ids is not None:
        out.append("(Lista parcial: as variáveis mais ligadas à pergunta. Se faltar alguma, responda {\"erro\": "
                   "\"falta: <o que falta>\"}.)")
    return "\n".join(out)


def expandir(e: dict, cat: Catalogo) -> dict:
    """Troca os apelidos (v12) pelos ids no JSON devolvido pelo modelo (aceita também ids completos)."""
    ix = indice(cat)

    def vid(x):
        return ix.var_de.get(x, x) if isinstance(x, str) else x

    for chave in ("linhas", "colunas"):
        for d in e.get(chave) or []:
            if isinstance(d, dict) and "var" in d:
                d["var"] = vid(d["var"])
    for d in e.get("valores") or []:
        if isinstance(d, dict) and "var" in d:
            d["var"] = vid(d["var"])
    for d in (e.get("filtros") or {}).get("itens") or []:
        if isinstance(d, dict) and "var" in d:
            d["var"] = vid(d["var"])
    return e


def apelidos(cat: Catalogo, ids: list[str]) -> list[str]:
    ix = indice(cat)
    return [ix.apelido[i] for i in ids if i in ix.apelido]


def esquema(cat: Catalogo, fatos: list[str], ids: list[str]) -> dict:
    """JSON Schema da resposta (saída forçada nos provedores que aceitam): só conjuntos e apelidos do contexto."""
    vars_ = apelidos(cat, ids)
    metr = sorted({m["id"] for f in fatos for m in cat.fatos[f].metricas})
    # esquema enxuto: enums grandes em anyOf deixam a gramática do Ollama lenta demais no processador
    # (os erros típicos de modelo pequeno são corrigidos depois, em reparar)
    tipos = {i: tipo_curto(cat.vars[i]) for i in ids}
    dims = apelidos(cat, [i for i, t in tipos.items() if t != "F"])
    dim = {"type": "object", "properties": {"var": {"type": "string", "enum": dims}, "grao": {"type": "string"}},
           "required": ["var"]}
    valor_filtro = {"anyOf": [{"type": "string"}, {"type": "number"}, {"type": "boolean"}]}
    return {
        "type": "object",
        "properties": {
            "explicacao": {"type": "string"},
            "fato": {"type": "string", "enum": fatos},
            "linhas": {"type": "array", "items": dim, "maxItems": 3},
            "colunas": {"type": "array", "items": dim, "maxItems": 2},
            "valores": {"type": "array", "minItems": 1, "items": {"type": "object", "properties": {
                "tipo": {"type": "string", "enum": ["registros", "metrica", "soma", "media", "mediana", "minimo",
                                                    "maximo", "contagem_distinta"]},
                "id": {"type": "string", "enum": metr}, "var": {"type": "string", "enum": vars_}},
                "required": ["tipo"]}},
            "filtros": {"type": "object", "properties": {
                "op": {"type": "string", "enum": ["e", "ou"]},
                "itens": {"type": "array", "items": {"type": "object", "properties": {
                    "var": {"type": "string", "enum": vars_},
                    "op": {"type": "string", "enum": ["em", "nao_em", "igual", "diferente", "maior", "maior_igual", "menor",
                                                      "menor_igual", "entre", "contem", "comeca", "termina", "texto_igual",
                                                      "nulo", "nao_nulo"]},
                    "valores": {"type": "array", "items": valor_filtro}}, "required": ["var", "op"]}}}},
            "recorte": {"type": "object", "properties": {"de": {"type": "integer"}, "ate": {"type": "integer"},
                                                         "ufs": {"type": "array", "items": {"type": "string"}}}},
            "ordem": {"anyOf": [{"type": "null"}, {"type": "object", "properties": {
                "por": {"type": "string"}, "indice": {"type": "integer"}, "dir": {"type": "string", "enum": ["asc", "desc"]}}}]},
            "limite": {"anyOf": [{"type": "null"}, {"type": "integer"}]},
            "visual": {"type": "string", "enum": ["tabela", "barras", "empilhadas", "linhas", "areas", "pizza", "piramide",
                                                  "dispersao", "mapa", "fluxos", "cartoes"]},
            "erro": {"type": "string"},
        },
        # Todos obrigatórios e nesta ordem: com saída forçada (Ollama), campo opcional costuma ser pulado e a análise
        # vira um total simples. A explicação vem primeiro: o modelo descreve a interpretação antes de montá-la.
        "required": ["explicacao", "fato", "linhas", "colunas", "valores", "filtros", "recorte", "ordem", "limite", "visual"],
    }


def contagem(cat: Catalogo, fato: str) -> dict:
    """Valor padrão de "quantos": a métrica de quantidade do conjunto (no PA e na APS cada linha já é um agregado)."""
    ids = [m["id"] for m in cat.fatos[fato].metricas]
    for m in ("quantidade_aprovada", "quantidade"):
        if m in ids:
            return {"tipo": "metrica", "id": m}
    return {"tipo": "registros"}


def reparar(e: dict, cat: Catalogo) -> dict:
    """Corrige, sem nova chamada ao modelo, os erros comuns de modelos pequenos: pôr uma categoria (sexo, raça/cor,
    faixa etária) em "valores" com soma ou média (a categoria vai para as linhas e o valor vira a contagem do conjunto)
    e pedir agrupamento de data (ano, mês) numa variável que não é data.
    Também troca "registros" pela métrica de quantidade onde cada linha é um agregado (PA, APS)."""
    fato = e.get("fato")
    if fato not in cat.fatos:
        return e
    padrao = contagem(cat, fato)
    for chave in ("linhas", "colunas"):   # agrupamento ("grao") que a variável não admite: descarta
        for d in e.get(chave) or []:
            if isinstance(d, dict) and d.get("grao") and d.get("var") in cat.vars and d["grao"] not in graos(cat.vars[d["var"]]):
                d.pop("grao")
    linhas = list(e.get("linhas") or [])
    usados = {d.get("var") for d in linhas + list(e.get("colunas") or []) if isinstance(d, dict)}
    valores = []
    for v in e.get("valores") or []:
        if not isinstance(v, dict):
            continue
        var = cat.vars.get(v.get("var") or "")
        if v.get("tipo") not in ("registros", "metrica") and var is not None and v.get("tipo") not in agregacoes(var):
            if var.id not in usados and not var.somente_filtro and len(usados) < 3:
                linhas.append({"var": var.id})
                usados.add(var.id)
            v = padrao
        elif v.get("tipo") == "registros":
            v = padrao
        if v not in valores:
            valores.append(v)
    e["linhas"], e["valores"] = linhas, valores or [padrao]
    return e
