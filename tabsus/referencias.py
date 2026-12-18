# SPDX-License-Identifier: AGPL-3.0-or-later
"""Referências oficiais usadas pelas tabelas auxiliares (pasta `referencias/`, versionada).

Duas camadas: a cópia que acompanha o programa (`referencias/` no código, versionada) e as atualizações
baixadas das fontes oficiais (`referencias/` na pasta de dados), que têm prioridade. `tabsus referencias
atualizar` baixa e grava CSVs pequenos e limpos (UTF-8, `;`) na pasta de dados (`--embutidas`: na cópia do
código, para uma nova versão do programa). A construção das auxiliares (dominios.py) só LÊ esses CSVs.

Fontes:
- CID-10: DATASUS, tabelas CSV da CID-10 (capítulos, grupos, categorias, subcategorias) — nomes completos.
- SIGTAP: Tabela Unificada do SUS (FTP DATASUS), todas as competências desde 2008-01, carregadas de forma
  incremental: um registro por procedimento (atributos da competência mais recente em que aparece) e a
  competência em que foi excluído; se voltar, a marcação sai. Grupos, subgrupos, formas, financiamentos
  e ocupações (CBO).
- IBGE, Censo 2022: população quilombola por município (SIDRA 9578) e número de favelas e
  comunidades urbanas por município (SIDRA 9883).
- IBGE: municípios da faixa de fronteira e cidades gêmeas (edição mais recente).
- Fundação Cultural Palmares: comunidades remanescentes de quilombos certificadas (planilha de dados abertos).
- IPEA: Índice de Vulnerabilidade Social (IVS) municipal — importado de arquivo baixado da plataforma
  ivs.ipea.gov.br (`tabsus referencias ivs ARQUIVO`), que não oferece download direto por URL.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import logging
import re
import unicodedata
import urllib.request
import zipfile
from pathlib import Path

from .config import DADOS, RAIZ

log = logging.getLogger("tabsus")
EMBUTIDAS = RAIZ / "referencias"        # cópia que acompanha o programa
ATUALIZADAS = DADOS / "referencias"     # baixadas depois da instalação (têm prioridade)
PASTA = ATUALIZADAS                      # onde as atualizações são gravadas (usar_embutidas() troca)


def usar_embutidas() -> None:
    """Grava as atualizações na cópia do código (para publicar uma nova versão do programa)."""
    global PASTA
    PASTA = EMBUTIDAS


def fontes() -> dict:
    """Origem de cada referência (fontes.json das duas camadas; a atualizada vence)."""
    out = {}
    for pasta in (EMBUTIDAS, ATUALIZADAS):
        p = pasta / "fontes.json"
        if p.exists():
            out.update(json.loads(p.read_text(encoding="utf-8")))
    return out
UA = {"User-Agent": "Mozilla/5.0 (tabsus)"}

URL_CID = "http://www2.datasus.gov.br/cid10/V2008/downloads/CID10CSV.zip"
FTP_SIGTAP = "ftp://ftp2.datasus.gov.br/public/sistemas/tup/downloads/"
API_IBGE = "https://servicodados.ibge.gov.br/api/v3/agregados"
FRONTEIRA = "https://geoftp.ibge.gov.br/organizacao_do_territorio/estrutura_territorial/municipios_da_faixa_de_fronteira/"
PALMARES = "https://www.gov.br/palmares/pt-br/acesso-a-informacao/dados-abertos"


# ------------------------------------------------------------------ leitura (usada pelos domínios)

def ler(nome: str) -> list[dict]:
    """Linhas de <nome>.csv (a atualizada, se houver; senão a embutida; vazio se não existe)."""
    p = next((q for q in (ATUALIZADAS / f"{nome}.csv", EMBUTIDAS / f"{nome}.csv") if q.exists()), None)
    if p is None:
        return []
    with p.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter=";"))


def _gravar(nome: str, campos: list[str], linhas: list, fonte: str) -> None:
    PASTA.mkdir(parents=True, exist_ok=True)
    p = PASTA / f"{nome}.csv"
    with p.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter=";", lineterminator="\n")
        w.writerow(campos)
        w.writerows(linhas)
    _registrar_fonte(nome, fonte, len(linhas))
    log.info("referências: %s (%d linhas)", p.name, len(linhas))


def _registrar_fonte(nome: str, fonte: str, n: int, **extra) -> None:
    p = PASTA / "fontes.json"
    d = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    d[nome] = {"fonte": fonte, "linhas": n, "obtido_em": dt.date.today().isoformat(), **extra}
    p.write_text(json.dumps(d, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def _baixar(url: str, timeout: int = 300) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


# ------------------------------------------------------------------ CID-10

def cid10() -> None:
    z = zipfile.ZipFile(io.BytesIO(_baixar(URL_CID)))

    def tabela(nome):
        txt = z.read(nome).decode("latin-1")
        return list(csv.DictReader(io.StringIO(txt), delimiter=";"))
    caps = []
    for r in tabela("CID-10-CAPITULOS.CSV"):
        nome = re.sub(r"^Cap[ií]tulo\s+[IVXL]+\s*-\s*", "", r["DESCRICAO"].strip())
        caps.append((int(r["NUMCAP"]), r["CATINIC"], r["CATFIM"], nome))
    _gravar("cid10_capitulos", ["numero", "inicio", "fim", "nome"], caps, URL_CID)
    grps = [(r["CATINIC"], r["CATFIM"], r["DESCRICAO"].strip()) for r in tabela("CID-10-GRUPOS.CSV")]
    _gravar("cid10_grupos", ["inicio", "fim", "nome"], grps, URL_CID)
    cods = []
    for nome, campo in (("CID-10-CATEGORIAS.CSV", "CAT"), ("CID-10-SUBCATEGORIAS.CSV", "SUBCAT")):
        for r in tabela(nome):
            abrev = re.sub(r"^[A-Z]\d\d(\.\d)?\s+", "", (r.get("DESCRABREV") or "").strip())
            cods.append((r[campo].strip(), r["DESCRICAO"].strip(), abrev))
    _gravar("cid10_codigos", ["codigo", "descricao", "descricao_abreviada"], cods, URL_CID)


# ------------------------------------------------------------------ SIGTAP

COMPLEXIDADES = {0: "Não se aplica", 1: "Atenção Básica", 2: "Média Complexidade", 3: "Alta Complexidade"}
CAMPOS_SIGTAP = ["codigo", "nome", "complexidade", "financiamento", "valor_sh", "valor_sa", "valor_sp",
                 "competencia_inicial", "competencia_final", "excluido_em"]


def _sigtap_versoes() -> dict[str, str]:
    """Competência (AAAAMM) → arquivo da versão mais recente publicada para ela."""
    nomes = re.findall(r"TabelaUnificada_\d{6}(?:_v\d+)?\.zip", _baixar(FTP_SIGTAP).decode("latin-1"))
    out: dict[str, str] = {}
    for n in sorted(set(nomes)):   # _vAAMMDDHHMM cresce com a publicação: a última vence
        out[n.split("_")[1][:6]] = n
    return dict(sorted(out.items()))


def _layout(z: zipfile.ZipFile, tabela: str) -> list[tuple[str, int, int]] | None:
    """Colunas (nome, início, fim) do arquivo de layout que acompanha cada tabela do pacote."""
    nome = next((n for n in z.namelist() if n.lower() == f"{tabela}_layout.txt"), None)
    if not nome:
        return None
    out = []
    for r in csv.DictReader(io.StringIO(z.read(nome).decode("latin-1"))):
        out.append((r["Coluna"].strip().upper(), int(r["Inicio"]), int(r["Fim"])))
    return out


def _tabela_sigtap(z: zipfile.ZipFile, tabela: str) -> list[dict]:
    nome = next((n for n in z.namelist() if n.lower() == f"{tabela}.txt"), None)
    lay = _layout(z, tabela)
    if not nome or not lay:
        return []
    out = []
    for ln in z.read(nome).decode("latin-1").splitlines():
        if ln.strip():
            out.append({c: ln[i - 1:f].strip() for c, i, f in lay})
    return out


def _valor(v: str) -> str:
    """Número com 2 casas decimais implícitas (layout: Número (8,2)) → texto com ponto decimal."""
    return f"{int(v) / 100:.2f}" if v.isdigit() else ""


def ultima_sigtap() -> str:
    """Competência mais recente do SIGTAP já lida (AAAAMM)."""
    return fontes().get("sigtap_procedimentos", {}).get("ultima_competencia", "")


def sigtap(forcar: bool = False) -> int:
    """Acrescenta as competências do SIGTAP ainda não lidas. Devolve quantas foram lidas.

    Um registro por procedimento, com os atributos da competência mais recente em que aparece.
    `excluido_em` = primeira competência em que deixou de aparecer; se voltar, a marcação sai."""
    ultima = "" if forcar else ultima_sigtap()
    procs = {int(r["codigo"]): r for r in ler("sigtap_procedimentos")} if ultima else {}

    def nomes(tabela, chave=int):
        return {chave(r["codigo"]): r["nome"] for r in ler(tabela)} if ultima else {}
    grupos, subs, formas = nomes("sigtap_grupos"), nomes("sigtap_subgrupos"), nomes("sigtap_formas")
    financ, ocup = nomes("sigtap_financiamentos"), nomes("sigtap_ocupacoes", str)
    versoes = {c: n for c, n in _sigtap_versoes().items() if c > ultima}
    lidas = 0
    for comp, arq in versoes.items():
        log.info("referências: SIGTAP %s (%s)", comp, arq)
        z = zipfile.ZipFile(io.BytesIO(_baixar(FTP_SIGTAP + arq)))
        tab = [r for r in _tabela_sigtap(z, "tb_procedimento") if r.get("CO_PROCEDIMENTO", "").isdigit()]
        ativos = sum(1 for r in procs.values() if not r["excluido_em"])
        if len(tab) < 0.5 * ativos:   # pacote incompleto: não marca exclusões em massa
            log.warning("referências: SIGTAP %s com só %d procedimentos (antes, %d ativos): competência ignorada",
                        comp, len(tab), ativos)
            continue
        presentes = set()
        for r in tab:
            k = int(r["CO_PROCEDIMENTO"])
            presentes.add(k)
            antigo = procs.get(k)
            procs[k] = {"codigo": k, "nome": r["NO_PROCEDIMENTO"], "complexidade": r.get("TP_COMPLEXIDADE", ""),
                        "financiamento": r.get("CO_FINANCIAMENTO", ""), "valor_sh": _valor(r.get("VL_SH", "")),
                        "valor_sa": _valor(r.get("VL_SA", "")), "valor_sp": _valor(r.get("VL_SP", "")),
                        "competencia_inicial": antigo["competencia_inicial"] if antigo else comp,
                        "competencia_final": comp, "excluido_em": ""}   # voltou: a marcação sai
        for k, r in procs.items():
            if k not in presentes and not r["excluido_em"]:
                r["excluido_em"] = comp
        for r in _tabela_sigtap(z, "tb_grupo"):
            grupos[int(r["CO_GRUPO"])] = r["NO_GRUPO"]
        for r in _tabela_sigtap(z, "tb_sub_grupo"):
            subs[int(r["CO_GRUPO"] + r["CO_SUB_GRUPO"])] = r["NO_SUB_GRUPO"]
        for r in _tabela_sigtap(z, "tb_forma_organizacao"):
            formas[int(r["CO_GRUPO"] + r["CO_SUB_GRUPO"] + r["CO_FORMA_ORGANIZACAO"])] = r["NO_FORMA_ORGANIZACAO"]
        for r in _tabela_sigtap(z, "tb_financiamento"):
            if r.get("CO_FINANCIAMENTO", "").isdigit():
                financ[int(r["CO_FINANCIAMENTO"])] = r["NO_FINANCIAMENTO"]
        for r in _tabela_sigtap(z, "tb_ocupacao"):
            if r.get("CO_OCUPACAO"):
                ocup[r["CO_OCUPACAO"].upper()] = r["NO_OCUPACAO"]
        ultima, lidas = comp, lidas + 1
    if not lidas:
        log.info("referências: SIGTAP sem competência nova (última: %s)", ultima or "nenhuma")
        return 0
    fonte = f"{FTP_SIGTAP} (TabelaUnificada_AAAAMM, todas as competências de 200801 a {ultima})"
    _gravar("sigtap_procedimentos", CAMPOS_SIGTAP, [[procs[k][c] for c in CAMPOS_SIGTAP] for k in sorted(procs)],
            fonte)
    _registrar_fonte("sigtap_procedimentos", fonte, len(procs), ultima_competencia=ultima)
    _gravar("sigtap_grupos", ["codigo", "nome"], sorted(grupos.items()), fonte)
    _gravar("sigtap_subgrupos", ["codigo", "nome"], sorted(subs.items()), fonte)
    _gravar("sigtap_formas", ["codigo", "nome"], sorted(formas.items()), fonte)
    _gravar("sigtap_financiamentos", ["codigo", "nome"], sorted(financ.items()), fonte)
    _gravar("sigtap_ocupacoes", ["codigo", "nome"], sorted(ocup.items()), fonte)
    return lidas


# ------------------------------------------------------------------ IBGE

def _sidra(tabela: int, variaveis: str, classificacao: str = "") -> list:
    url = f"{API_IBGE}/{tabela}/periodos/2022/variaveis/{variaveis}?localidades=N6[all]" + \
          (f"&classificacao={classificacao}" if classificacao else "")
    return json.loads(_baixar(url))


def _num(v: str) -> int:
    return int(v) if v and v.lstrip("-").isdigit() else 0


def quilombolas_ibge() -> None:
    dados = _sidra(9578, "4709", "2661[32776,60027]")   # pessoas quilombolas: total e em territórios
    por: dict[str, list[int]] = {}
    for var in dados:
        for res in var["resultados"]:
            cat = list(res["classificacoes"][0]["categoria"])[0]
            for s in res["series"]:
                x = por.setdefault(s["localidade"]["id"], [0, 0])
                x[0 if cat == "32776" else 1] = _num(s["serie"]["2022"])
    linhas = sorted((k, v[0], v[1]) for k, v in por.items() if v[0] or v[1])
    _gravar("ibge_quilombolas_2022", ["municipio", "populacao_quilombola", "populacao_quilombola_em_territorios"], linhas,
            "IBGE, Censo Demográfico 2022 — SIDRA 9578 (população quilombola por município)")


def favelas_ibge() -> None:
    dados = _sidra(9883, "9910")
    linhas = sorted((s["localidade"]["id"], _num(s["serie"]["2022"]))
                    for s in dados[0]["resultados"][0]["series"] if _num(s["serie"]["2022"]) > 0)
    _gravar("ibge_favelas_2022", ["municipio", "favelas"], linhas,
            "IBGE, Censo Demográfico 2022 — SIDRA 9883 (número de favelas e comunidades urbanas por município)")


def fronteira_ibge() -> None:
    import xlrd
    anos = sorted(set(re.findall(r'href="(20\d\d)/"', _baixar(FRONTEIRA).decode("latin-1"))), reverse=True)
    for ano in anos:
        nomes = re.findall(r'href="([^"]+\.xls)"', _baixar(f"{FRONTEIRA}{ano}/").decode("latin-1"))
        if nomes:
            url = f"{FRONTEIRA}{ano}/{nomes[0]}"
            break
    else:
        raise RuntimeError("planilha de faixa de fronteira não encontrada no IBGE")
    sh = xlrd.open_workbook(file_contents=_baixar(url)).sheet_by_index(0)
    cab = [str(c).strip().upper().replace(" ", "_") for c in sh.row_values(0)]
    ix = {c: i for i, c in enumerate(cab)}
    linhas = []
    for i in range(1, sh.nrows):
        r = sh.row_values(i)
        cod = str(r[ix["CD_MUN"]]).split(".")[0]
        if not cod.isdigit():
            continue
        sim = lambda c: str(r[ix[c]]).strip().lower().startswith("s") if c in ix else False  # noqa: E731
        gemea = bool(str(r[ix["CID_GEMEA"]]).strip()) if "CID_GEMEA" in ix else False
        linhas.append((cod, int(sim("TOCA_LIM")), int(sim("FAIXA_SEDE")), int(gemea),
                       r[ix["PORC_INT"]] if "PORC_INT" in ix else ""))
    _gravar("ibge_fronteira", ["municipio", "limite_internacional", "sede_na_faixa", "cidade_gemea", "percentual_area_na_faixa"],
            sorted(linhas), f"IBGE — Municípios da faixa de fronteira e cidades gêmeas ({url})")


# ------------------------------------------------------------------ Fundação Palmares

def quilombos_palmares() -> None:
    import openpyxl
    pagina = _baixar(PALMARES).decode("utf-8", "replace")
    links = re.findall(r'href="([^"]*Download_do_XLS_das_Comunidades_certificadas[^"]*\.xlsx)"', pagina)
    if not links:
        raise RuntimeError("planilha de comunidades certificadas não encontrada na página de dados abertos da Palmares")
    url = links[0]
    try:
        conteudo = _baixar(url + "/@@download/file")
    except Exception:  # noqa: BLE001
        conteudo = _baixar(url)
    ws = openpyxl.load_workbook(io.BytesIO(conteudo), read_only=True).worksheets[0]
    # lista oficial de municípios do IBGE: a planilha da Palmares tem alguns códigos inexistentes
    # (ex.: Caucaia/CE como 2003709); nesses casos, o município é localizado pelo nome e pela UF
    ibge = json.loads(_baixar("https://servicodados.ibge.gov.br/api/v1/localidades/municipios?view=nivelado"))
    validos = {str(m["municipio-id"]) for m in ibge}
    norm = lambda t: " ".join(unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().upper().split())  # noqa: E731
    por_nome = {(m["UF-sigla"], norm(m["municipio-nome"])): str(m["municipio-id"]) for m in ibge}
    corrigidos = []
    posicao, cab, por = None, None, {}
    for r in ws.iter_rows(values_only=True):
        txt = [str(x).strip() if x is not None else "" for x in r]
        if not cab:
            if txt and txt[0].lower().startswith("posição"):
                posicao = txt[0]
            if "UF" in txt and any("IBGE" in t.upper() for t in txt):
                cab = {t.upper(): i for i, t in enumerate(txt)}
            continue
        col = next((i for t, i in cab.items() if "IBGE" in t), None)
        etapa = next((i for t, i in cab.items() if "ETAPA" in t), None)
        if col is None or not txt[col]:
            continue
        if etapa is not None and txt[etapa] and "CERTIFICADA" not in txt[etapa].upper():
            continue
        uf = txt[cab["UF"]] if "UF" in cab else ""
        nomes = [n.strip() for n in txt[cab["MUNICÍPIO"]].split("|")] if "MUNICÍPIO" in cab else []
        codigos = re.findall(r"\d{7}", txt[col])   # comunidades em mais de um município: "4311775 | 4313508"
        for k, cod in enumerate(codigos):
            if cod not in validos and k < len(nomes) and (uf, norm(nomes[k])) in por_nome:
                corrigidos.append(f"{nomes[k]}/{uf}: {cod} → {por_nome[(uf, norm(nomes[k]))]}")
                cod = por_nome[(uf, norm(nomes[k]))]
            if cod in validos:
                por[cod] = por.get(cod, 0) + 1
    for c in sorted(set(corrigidos)):
        log.info("referências: Palmares, código corrigido pelo nome: %s", c)
    _gravar("palmares_quilombos", ["municipio", "comunidades_certificadas"], sorted(por.items()),
            f"Fundação Cultural Palmares — comunidades certificadas ({posicao or 'posição não informada'}; {url})")


# ------------------------------------------------------------------ IPEA (IVS)

def ivs(arquivo: str) -> int:
    """Importa a base municipal do IVS baixada da plataforma do IPEA (CSV ou XLSX)."""
    p = Path(arquivo)
    linhas: list[list[str]] = []
    if p.suffix.lower() in (".xlsx", ".xlsm"):
        import openpyxl
        ws = openpyxl.load_workbook(p, read_only=True, data_only=True).worksheets[0]
        linhas = [["" if x is None else str(x) for x in r] for r in ws.iter_rows(values_only=True)]
    else:
        bruto = p.read_bytes()
        txt = bruto.decode("utf-8-sig") if bruto[:3] == b"\xef\xbb\xbf" else bruto.decode("utf-8", "replace")
        dialeto = csv.Sniffer().sniff(txt[:5000], delimiters=";,\t")
        linhas = list(csv.reader(io.StringIO(txt), dialeto))
    # cabeçalho: a primeira linha que tenha uma coluna de código e uma de IVS
    for i, ln in enumerate(linhas[:30]):
        baixa = [c.strip().lower() for c in ln]
        c_cod = next((j for j, c in enumerate(baixa) if c in ("ibge", "cod_ibge", "codigo", "código", "cod_mun", "cd_mun", "id_municipio")
                      or "ibge" in c or c.startswith("cod")), None)
        c_ivs = next((j for j, c in enumerate(baixa) if c == "ivs" or c.startswith("ivs ") or c == "índice de vulnerabilidade social"), None)
        c_ano = next((j for j, c in enumerate(baixa) if c in ("ano", "período", "periodo")), None)
        if c_cod is not None and c_ivs is not None:
            break
    else:
        raise RuntimeError("não encontrei as colunas de código IBGE e IVS no arquivo")
    por: dict[str, tuple[str, float]] = {}
    for ln in linhas[i + 1:]:
        if len(ln) <= max(c_cod, c_ivs):
            continue
        cod = re.sub(r"\D", "", ln[c_cod])
        val = ln[c_ivs].strip().replace(",", ".")
        if len(cod) not in (6, 7) or not re.match(r"^\d*\.?\d+$", val):
            continue
        ano = ln[c_ano].strip() if c_ano is not None and len(ln) > c_ano else ""
        ant = por.get(cod[:6])
        if ant is None or ano > ant[0]:   # várias edições no arquivo: fica a mais recente
            por[cod[:6]] = (ano, float(val))
    if not por:
        raise RuntimeError("nenhum município com IVS encontrado no arquivo")
    _gravar("ipea_ivs", ["municipio6", "ivs", "edicao"], sorted((k, f"{v:.3f}", a) for k, (a, v) in por.items()),
            f"IPEA — Atlas da Vulnerabilidade Social, IVS municipal (arquivo importado: {p.name})")
    return len(por)


# ------------------------------------------------------------------ arquivos baixados à mão (sites com verificação humana)

def _tabela_arquivo(p: Path) -> list[list[str]]:
    """Linhas de um CSV (separador detectado; UTF-8 ou ISO-8859-1) ou da primeira planilha de um XLSX."""
    if p.suffix.lower() in (".xlsx", ".xlsm"):
        import openpyxl
        ws = openpyxl.load_workbook(p, read_only=True, data_only=True).worksheets[0]
        return [["" if x is None else str(x).strip() for x in r] for r in ws.iter_rows(values_only=True)]
    bruto = p.read_bytes()
    try:
        txt = bruto.decode("utf-8-sig")
    except UnicodeDecodeError:
        txt = bruto.decode("latin-1")
    dialeto = csv.Sniffer().sniff(txt[:5000], delimiters=";,\t")
    return [[c.strip() for c in ln] for ln in csv.reader(io.StringIO(txt), dialeto)]


NIVEIS_CBO = [("grande_grupo", ("grande",)), ("subgrupo_principal", ("principal",)), ("subgrupo", ("subgrupo",)),
              ("familia", ("familia", "família")), ("ocupacao", ("ocupacao", "ocupação"))]


SIGLAS_CBO = {"SUS", "TV", "CNC", "CAD", "CAM", "CLP", "PCP", "SAC", "VIP", "DJ", "EAD", "UTI", "SAMU", "ONG",
              "I", "II", "III", "IV", "V", "VI", "TI", "RH", "GPS", "LGBT"}


def _frase(t: str) -> str:
    """'TÉCNICO EM ENFERMAGEM DO SUS' → 'Técnico em enfermagem do SUS' (títulos da CBO vêm em maiúsculas)."""
    t = " ".join(t.split())
    if not t or t != t.upper():
        return t
    palavras = [w if w.strip("(),.;:-/") in SIGLAS_CBO else w.lower() for w in t.split(" ")]
    s = " ".join(palavras)
    return s[:1].upper() + s[1:]


def cbo(arquivo: str) -> dict[str, int]:
    """Importa a estrutura oficial da CBO 2002 ("Estrutura CBO (CSV)" de cbo.mte.gov.br, página Downloads: ZIP com
    um CSV por nível: grande grupo, subgrupo principal, subgrupo, família e ocupação; colunas CODIGO e TITULO)."""
    p = Path(arquivo)
    if p.is_dir():
        arqs = {f.name: f.read_bytes() for f in p.iterdir() if f.suffix.lower() == ".csv"}
    else:
        with zipfile.ZipFile(p) as z:
            arqs = {Path(n).name: z.read(n) for n in z.namelist() if n.lower().endswith(".csv")}
    linhas, n = [], {}
    for nivel, chaves in NIVEIS_CBO:
        nome = next((k for k in sorted(arqs) if any(c in k.lower() for c in chaves)
                     and not (nivel == "subgrupo" and "principal" in k.lower())
                     and not any(x in k.lower() for x in ("sinonimo", "sinônimo", "perfil"))), None)
        if nome is None:
            raise RuntimeError(f"arquivo do nível {nivel} não encontrado em {p.name}")
        bruto = arqs[nome]
        try:
            txt = bruto.decode("utf-8-sig")
        except UnicodeDecodeError:
            txt = bruto.decode("latin-1")
        tab = list(csv.reader(io.StringIO(txt), delimiter=";"))
        cab = [c.strip().upper() for c in tab[0]]
        ic, it = cab.index("CODIGO"), cab.index("TITULO")
        n[nivel] = 0
        for ln in tab[1:]:
            if len(ln) > max(ic, it) and ln[ic].strip():
                linhas.append((nivel, ln[ic].strip().upper(), _frase(ln[it])))
                n[nivel] += 1
    _gravar("mte_cbo", ["nivel", "codigo", "titulo"], linhas,
            f"Ministério do Trabalho e Emprego — Classificação Brasileira de Ocupações, estrutura (arquivo importado: {p.name})")
    return n


def natureza_juridica(arquivo: str) -> int:
    """Importa a Tabela de Natureza Jurídica da CONCLA: o PDF "Estrutura Detalhada" (concla.ibge.gov.br; lido com o
    pdftotext do poppler) ou um CSV/XLSX com o código (NNN-N) e a denominação. Guarda também os grupos (1º dígito)."""
    p = Path(arquivo)
    por: dict[int, str] = {}
    grupos: dict[int, str] = {}
    if p.suffix.lower() == ".pdf":
        import subprocess
        txt = subprocess.run(["pdftotext", "-layout", str(p), "-"], capture_output=True, text=True, check=True).stdout
        for ln in txt.splitlines():
            if m := re.match(r"^\s*(\d{3})-(\d)\s+-\s+(.+?)\s*$", ln):
                por[int(m.group(1) + m.group(2))] = " ".join(m.group(3).split())
            elif m := re.match(r"^\s*(\d)-\s+(\S.+?)\s*$", ln):
                grupos[int(m.group(1))] = " ".join(m.group(2).split())
    else:
        for ln in _tabela_arquivo(p):
            for i, c in enumerate(ln[:-1]):
                m = re.fullmatch(r"(\d{3})-?(\d)", c)
                if m and ln[i + 1]:
                    por[int(m.group(1) + m.group(2))] = " ".join(ln[i + 1].split())
                    break
    if not por:
        raise RuntimeError("nenhum código de natureza jurídica (NNN-N) encontrado no arquivo")
    linhas = [("grupo", k, v) for k, v in sorted(grupos.items())] + [("natureza", k, v) for k, v in sorted(por.items())]
    _gravar("concla_natureza_juridica", ["nivel", "codigo", "nome"], linhas,
            f"IBGE/CONCLA — Tabela de Natureza Jurídica, estrutura detalhada (arquivo importado: {p.name})")
    return len(por)


# ------------------------------------------------------------------ IBGE: listas territoriais oficiais

GEOFTP = "https://geoftp.ibge.gov.br/"


def _listar(url: str) -> list[str]:
    itens = re.findall(r'href="([^"?/][^"?]*)"', _baixar(url).decode("latin-1"))
    return [i for i in itens if ":" not in i]   # só arquivos e pastas relativos (sem links externos)


def _planilha(url: str) -> list[list[str]]:
    dados = _baixar(url)
    if url.endswith(".xls"):
        import xlrd
        sh = xlrd.open_workbook(file_contents=dados).sheet_by_index(0)
        return [[str(c).strip() for c in sh.row_values(i)] for i in range(sh.nrows)]
    import openpyxl
    ws = openpyxl.load_workbook(io.BytesIO(dados), read_only=True).worksheets[0]
    return [["" if c is None else str(c).strip() for c in r] for r in ws.iter_rows(values_only=True)]


def _cod7(v: str) -> str | None:
    v = v.split(".")[0]
    return v if v.isdigit() and len(v) == 7 else None


def _mais_recente(base: str, padrao: str) -> str:
    """Último arquivo (ordem alfabética das pastas/nomes) que casa com o padrão, em até 2 níveis."""
    achados = []
    for item in _listar(base):
        if item.endswith("/"):
            achados += [base + item + f for f in _listar(base + item) if re.search(padrao, f)]
        elif re.search(padrao, item):
            achados.append(base + item)
    if not achados:
        raise RuntimeError(f"nenhum arquivo {padrao} em {base}")
    return sorted(achados)[-1]


def amazonia_legal() -> None:
    url = _mais_recente(GEOFTP + "organizacao_do_territorio/estrutura_territorial/amazonia_legal/",
                        r"^Municipios_da_Amazonia_Legal_\d{4}\.xls$")
    linhas = sorted({(c,) for r in _planilha(url) if (c := _cod7(r[0]))})
    _gravar("ibge_amazonia_legal", ["municipio"], linhas, f"IBGE — Municípios da Amazônia Legal ({url})")


def semiarido() -> None:
    url = _mais_recente(GEOFTP + "organizacao_do_territorio/estrutura_territorial/semiarido_brasileiro/",
                        r"^lista_municipios_Semiarido_\d{4}\.xlsx$")
    linhas = sorted({(c,) for r in _planilha(url) if (c := _cod7(r[0]))})
    _gravar("ibge_semiarido", ["municipio"], linhas, f"IBGE/SUDENE — Delimitação do Semiárido ({url})")


def regioes_metropolitanas() -> None:
    url = _mais_recente(GEOFTP + "organizacao_do_territorio/estrutura_territorial/municipios_por_regioes_metropolitanas/",
                        r"^Composicao_RM_\d{4}(_v\d)?\.xlsx$")
    rows = _planilha(url)
    cab = {c.upper(): i for i, c in enumerate(rows[0])}
    vistos, linhas = set(), []
    for r in rows[1:]:
        cod = _cod7(r[cab["COD_MUN"]])
        if cod and cod not in vistos:   # município em mais de um recorte: o primeiro da lista oficial
            vistos.add(cod)
            linhas.append((cod, int(r[cab["COD_CATMETROPOL"]]), r[cab["NOME_CATMETROPOL"]].strip()))
    _gravar("ibge_regioes_metropolitanas", ["municipio", "codigo", "nome"], sorted(linhas),
            f"IBGE — Composição dos recortes metropolitanos (RM, RIDE e afins) ({url})")


def pantanal() -> None:
    url = GEOFTP + "informacoes_ambientais/estudos_ambientais/biomas/documentos/Lista_Municipio_Bioma_250mil.xls"
    linhas = sorted({(c,) for r in _planilha(url) if (c := _cod7(r[0])) and r[2].strip().lower() == "pantanal"})
    _gravar("ibge_pantanal", ["municipio"], linhas, f"IBGE — Municípios com área no bioma Pantanal, escala 1:250.000 ({url})")


def indigenas_ibge() -> None:
    dados = _sidra(9971, "350", "2[6794]|58[95253]|2661[32776,12869,12870]|1[6795,1,2]")
    por: dict[str, dict] = {}
    for res in dados[0]["resultados"]:
        cats = {c["id"]: list(c["categoria"])[0] for c in res["classificacoes"]}
        for s in res["series"]:
            por.setdefault(s["localidade"]["id"], {})[(cats["2661"], cats["1"])] = _num(s["serie"]["2022"])
    linhas = sorted((m, x.get(("32776", "6795"), 0), x.get(("12869", "6795"), 0), x.get(("12870", "1"), 0), x.get(("12870", "2"), 0))
                    for m, x in por.items())
    _gravar("ibge_indigenas_2022", ["municipio", "total", "em_terras_indigenas", "fora_urbana", "fora_rural"], linhas,
            "IBGE, Censo Demográfico 2022 — SIDRA 9971 (pessoas indígenas por localização e situação do domicílio)")


def atlas_ipea(arquivo: str) -> int:
    """IVS e IDHM municipais (edição mais recente, total de cor/sexo/situação) da base completa do Atlas da
    Vulnerabilidade Social do IPEA (zip ou xlsx `atlasivs_dadosbrutos`)."""
    import openpyxl
    p = Path(arquivo)
    fonte = p
    if p.suffix.lower() == ".zip":
        z = zipfile.ZipFile(p)
        nome = next(n for n in z.namelist() if n.lower().endswith(".xlsx"))
        fonte = io.BytesIO(z.read(nome))
    ws = openpyxl.load_workbook(fonte, read_only=True).worksheets[0]
    it = ws.iter_rows(values_only=True)
    ix = {c: i for i, c in enumerate(next(it))}
    por: dict[str, tuple] = {}
    for r in it:
        if r[ix["nivel"]] != "regiao,uf,rm,municipio":
            continue
        if not (str(r[ix["label_cor"]]).startswith("Total") and str(r[ix["label_sexo"]]).startswith("Total")
                and str(r[ix["label_sit_dom"]]).startswith("Total")):
            continue
        ano, cod = str(r[ix["ano"]]), str(r[ix["municipio_6digt"]])
        val = lambda c: float(str(r[ix[c]]).replace(",", ".")) if r[ix[c]] not in (None, "", "-") else None  # noqa: E731
        if cod.isdigit() and (cod not in por or ano > por[cod][0]):
            por[cod] = (ano, val("ivs"), val("idhm"))
    _gravar("ipea_ivs", ["municipio6", "ivs", "idhm", "edicao"],
            sorted((k, "" if v[1] is None else f"{v[1]:.3f}", "" if v[2] is None else f"{v[2]:.3f}", v[0]) for k, v in por.items()),
            f"IPEA — Atlas da Vulnerabilidade Social, IVS e IDHM municipais (arquivo {p.name}; total de cor, sexo e situação)")
    return len(por)


# ------------------------------------------------------------------ Ministério da Saúde (regionalização)

PAINEL_REGIONALIZACAO = "https://infoms.saude.gov.br/extensions/SEIDIGI_DEMAS_MACRORREGIOES/SEIDIGI_DEMAS_MACRORREGIOES.html"
_PALAVRAS = {   # termos frequentes nos nomes de regiões que o cadastro traz sem acento
    "REGIAO": "REGIÃO", "REGIOES": "REGIÕES", "MACRORREGIAO": "MACRORREGIÃO", "SAUDE": "SAÚDE", "SERTAO": "SERTÃO",
    "SAO": "SÃO", "JOAO": "JOÃO", "MEDIO": "MÉDIO", "SOLIMOES": "SOLIMÕES", "CANTAO": "CANTÃO", "PRODUCAO": "PRODUÇÃO",
    "AGUAS": "ÁGUAS", "ALEM": "ALÉM", "CORACAO": "CORAÇÃO", "CORACOES": "CORAÇÕES", "PLANICIE": "PLANÍCIE",
    "LITORANEA": "LITORÂNEA", "LITORANEO": "LITORÂNEO", "METROPOLITANA": "METROPOLITANA", "AMAZONIA": "AMAZÔNIA",
    "UNIAO": "UNIÃO", "VITORIA": "VITÓRIA", "MARAJO": "MARAJÓ", "TAPAJOS": "TAPAJÓS", "TOCANTINS": "TOCANTINS",
    "ARAGUAIA": "ARAGUAIA", "PANTANAL": "PANTANAL", "PLANALTO": "PLANALTO", "CERRADO": "CERRADO", "INTEGRACAO": "INTEGRAÇÃO",
    "ESTRADA": "ESTRADA", "MIRIM": "MIRIM", "CAMPOS": "CAMPOS", "TRIANGULO": "TRIÂNGULO", "SUDOESTE": "SUDOESTE",
    "NUCLEO": "NÚCLEO", "BAIXADA": "BAIXADA", "LAGOS": "LAGOS", "ARIPUANA": "ARIPUANÃ", "PARANA": "PARANÁ",
    "PARAIBA": "PARAÍBA", "PIAUI": "PIAUÍ", "CEARA": "CEARÁ", "AMAPA": "AMAPÁ", "GOIAS": "GOIÁS", "MARANHAO": "MARANHÃO",
    "ESPIRITO": "ESPÍRITO", "RONDONIA": "RONDÔNIA", "CAPIXABA": "CAPIXABA", "GAUCHA": "GAÚCHA", "MISSOES": "MISSÕES",
    "FRONTEIRA": "FRONTEIRA", "CAMPANHA": "CAMPANHA", "JACUI": "JACUÍ", "TAQUARI": "TAQUARI", "PARANHANA": "PARANHANA",
    "IGUACU": "IGUAÇU", "OESTE": "OESTE", "UNICA": "ÚNICA", "CONSORCIOS": "CONSÓRCIOS", "HISTORICO": "HISTÓRICO",
    "AQUIFERO": "AQUÍFERO", "CARBONIFERA": "CARBONÍFERA", "KARAJA": "KARAJÁ", "LUIS": "LUÍS", "ARIDO": "ÁRIDO", "CENTRO": "CENTRO", "MATA": "MATA", "ATLANTICA": "ATLÂNTICA", "AREA": "ÁREA",
}
_NAO_TROCAR = {"PARA", "E", "DO", "DA", "DE", "DOS", "DAS", "A", "O", "AS", "OS", "EM", "NA", "NO"}
_SIGLAS = [(r"(?<=ª )RS\b", "REGIONAL DE SAÚDE"), (r"\bNRS\b", "NÚCLEO REGIONAL DE SAÚDE"),
           (r"\bDRS\b", "DEPARTAMENTO REGIONAL DE SAÚDE"), (r"\bS\.\s?FRANCISCO\b", "SÃO FRANCISCO"),
           (r"\bMACRO-", "MACRORREGIÃO "), (r"\bMACRO\b", "MACRORREGIÃO"), (r"\bSEMI-ARIDO\b", "SEMIÁRIDO"),
           (r"\bPARA DE MINAS\b", "PARÁ DE MINAS")]


def _sem_acento(t: str) -> str:
    return unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode()


def _vocabulario(nomes: list[str]) -> dict[str, str]:
    """Palavra sem acento → forma acentuada, a partir de nomes oficiais acentuados (municípios, UFs)."""
    formas: dict[str, set[str]] = {}
    for n in nomes:
        for w in re.findall(r"[A-Za-zÀ-ÿ]+", n):
            formas.setdefault(_sem_acento(w).upper(), set()).add(w.upper())
    voc = {k: next(iter(v)) for k, v in formas.items()
           if len(v) == 1 and next(iter(v)) != k and k not in _NAO_TROCAR}   # ambíguo (com e sem acento) fica como está
    voc.update(_PALAVRAS)
    return voc


def nome_regional(t: str, voc: dict[str, str]) -> str:
    """Nome de região/macrorregião do cadastro do Ministério com acentos e siglas por extenso."""
    t = " ".join(str(t).split())
    for a, b in _SIGLAS:
        t = re.sub(a, b, t)
    def troca(m):   # palavra inteira (com acentos); só as em maiúsculas e ainda sem acento
        w = m.group(0)
        return voc.get(w, w) if w.isupper() and w.isascii() else w
    return re.sub(r"[A-Za-zÀ-ÿ]+", troca, t)


def regionalizacao(arquivo: str) -> int:
    """Importa a planilha "Exportar Dados XLSX" do painel Regionalização no SUS (Ministério da Saúde):
    região de saúde, macrorregião de saúde, macrorregião interestadual e população do Censo 2022 por município."""
    import openpyxl
    ws = openpyxl.load_workbook(arquivo, read_only=True).worksheets[0]
    linhas = [[("" if x is None else str(x).strip()) for x in r] for r in ws.iter_rows(values_only=True)]
    cab = {" ".join(_sem_acento(c).lower().split()): i for i, c in enumerate(linhas[0])}

    def col(*nomes):   # nome exato do cabeçalho (sem acento, minúsculo); aceita variações
        for n in nomes:
            if n in cab:
                return cab[n]
        raise RuntimeError(f"coluna não encontrada na planilha: {nomes[0]} (cabeçalho: {list(cab)})")
    c_mun, c_nome, c_uf = col("codigo municipio"), col("municipio"), col("uf")
    c_inter_c, c_inter = col("codigo macrorregiao interestadual de saude"), col("macrorregiao interestadual de saude")
    c_macro_c, c_macro = col("codigo macrorregiao de saude"), col("macrorregiao saude", "macrorregiao de saude")
    c_reg_c, c_reg = col("codigo regiao de saude"), col("regiao de saude")
    c_pop = col("populacao estimada ibge 2022", "populacao")
    corpo = [ln for ln in linhas[1:] if ln[c_mun].isdigit()]
    # vocabulário: nomes de municípios ("UF - Nome") e UFs, acentuados no próprio arquivo
    voc = _vocabulario([ln[c_nome].split(" - ", 1)[-1] for ln in corpo] + [ln[c_uf] for ln in corpo])
    out = []
    for ln in corpo:
        inter_c = ln[c_inter_c] if ln[c_inter_c].isdigit() else ""
        out.append((ln[c_mun][:6], ln[c_reg_c], nome_regional(ln[c_reg], voc), ln[c_macro_c], nome_regional(ln[c_macro], voc),
                    int(inter_c) if inter_c else "", ln[c_inter] if inter_c else "",
                    re.sub(r"\D", "", ln[c_pop])))
    _gravar("ms_regionalizacao", ["municipio6", "regiao_saude_codigo", "regiao_saude_nome", "macrorregiao_saude_codigo",
                                  "macrorregiao_saude_nome", "macrorregiao_interestadual_codigo", "macrorregiao_interestadual_nome",
                                  "populacao_2022"], sorted(out),
            f"Ministério da Saúde — Regionalização no SUS (painel {PAINEL_REGIONALIZACAO}; DGIP/SE/MS; "
            f"arquivo {Path(arquivo).name}); população: IBGE, Censo 2022")
    return len(out)


def atualizar(itens: list[str] | None = None) -> dict:
    tarefas = {"cid10": cid10, "sigtap": sigtap, "quilombolas": quilombolas_ibge, "favelas": favelas_ibge,
               "fronteira": fronteira_ibge, "palmares": quilombos_palmares, "amazonia": amazonia_legal,
               "semiarido": semiarido, "metropolitanas": regioes_metropolitanas, "pantanal": pantanal,
               "indigenas": indigenas_ibge}
    feitos, erros = [], {}
    for nome, fn in tarefas.items():
        if itens and nome not in itens:
            continue
        try:
            fn()
            feitos.append(nome)
        except Exception as e:  # noqa: BLE001 - uma fonte fora do ar não impede as demais
            log.error("referências: %s falhou: %s", nome, e)
            erros[nome] = str(e)
    return {"atualizadas": feitos, "erros": erros}
