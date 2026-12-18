# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tabelas auxiliares (domínios) no armazém em arquivos.

A lógica de construção está em dominios.Construtor (TAB_SIH + referências oficiais, remodeladas):
cada tabela é montada num DuckDB em memória; aqui ela é gravada como Parquet em
<armazem>/auxiliares/, com a estrutura (colunas, tipos, comentários, chave, tabela de origem das
views) em dicionario.json. A troca é atômica: tudo é gravado em auxiliares.novo/ e o diretório
inteiro substitui o anterior de uma vez.

- Códigos presentes nos dados (toda auxiliar contém todos os códigos dos fatos): lidos dos Parquet.
- Nomes de CNES que o DATASUS não traz: API pública, com cache permanente em controle.sqlite
  (tabela consulta_externa).
- Reconstrução quando o pacote TAB_SIH muda, quando entram dados ou quando dominios.VERSAO muda.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import shutil
import time
from pathlib import Path


from . import cnes, complementos, dominios, referencias
from .armazem import Armazem, agora, tipo_catalogo
from .config import Config
from .fonte import criar_origem, ftp_disponivel, hash_diretorio_auxiliar
from .recursos import duckdb_conectar

log = logging.getLogger("tabsus")

# ---------------------------------------------------------------- códigos presentes nos dados


def observados(arm: Armazem, threads: int = 4) -> dict[str, set[str]]:
    """Códigos distintos de cada coluna com domínio, em todos os Parquet (agrupados pelo domínio lógico)."""
    t0 = time.time()
    duck = duckdb_conectar(threads, 3)
    out: dict[str, set[str]] = {}
    with arm.conectar() as c:
        for t in arm.tabelas(c):
            if not arm.arquivos_parquet(t):
                continue
            # colunas com domínio, inclusive as virtuais (calculadas na leitura, como pa_financ_subtipo)
            cols = [(x["nome"], x.get("expr") or f'"{x["nome"]}"') for x in arm.colunas_fato(c, t)
                    if x["nome"] in dominios.OBS]
            src = f"read_parquet('{arm.padrao(t)}')"
            for col, expr in cols:
                vals = duck.execute(f'SELECT DISTINCT CAST({expr} AS VARCHAR) AS v FROM {src} WHERE v IS NOT NULL').fetchall()
                out.setdefault(dominios.OBS[col], set()).update(v for (v,) in vals)
    log.info("domínios: códigos presentes nos dados coletados em %.1fs", time.time() - t0)
    return out


def ultimas_competencias(arm: Armazem, colunas=("cnes", "pa_coduni"), threads: int = 4) -> dict[int, tuple[str, str]]:
    """{código CNES: (AAAAMM do último arquivo do DATASUS com registro dele, sigla da UF desse arquivo)}."""
    duck = duckdb_conectar(threads, 3)
    with arm.conectar() as c:
        comp = [(i, s[:4] + s[5:7], uf) for i, s, uf in c.execute("SELECT id, competencia, uf FROM arquivo")]
        partes = []
        for t in arm.tabelas(c):
            cols = [r["nome"] for r in arm.campos(c, t) if r["nome"] in colunas]
            if cols and arm.arquivos_parquet(t):
                partes += [f"SELECT DISTINCT CAST(\"{col}\" AS INTEGER) AS codigo, arquivo_id FROM read_parquet('{arm.padrao(t)}') "
                           f"WHERE \"{col}\" IS NOT NULL" for col in cols]
    if not partes:
        return {}
    duck.execute("CREATE TABLE comp (arquivo_id INTEGER, competencia VARCHAR, uf VARCHAR)")
    duck.executemany("INSERT INTO comp VALUES (?, ?, ?)", comp)
    r = duck.execute(f"SELECT p.codigo, arg_max(c.competencia || '|' || c.uf, c.competencia) FROM ({' UNION '.join(partes)}) p "
                     "JOIN comp c USING (arquivo_id) GROUP BY 1").fetchall()
    duck.close()
    return {k: tuple(v.split("|")) for k, v in r}


# ---------------------------------------------------------------- complementos externos


def _cache_cnes(arm: Armazem, c, codigos: set[int], consultar_api: bool) -> dict[int, tuple[str, str]]:
    """{código: (nome, fonte)} dos CNES sem nome no DATASUS, consultando a API para os que faltam no cache."""
    if consultar_api and codigos:
        limite = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=complementos.DIAS_RECONSULTA)).isoformat()
        ja = {r[0] for r in c.execute("SELECT codigo FROM consulta_externa WHERE tipo = 'cnes' AND "
                                      "(encontrado OR consultado_em > ?)", (limite,))}
        pend = sorted(x for x in codigos if x not in ja)
        if pend:
            log.info("  consultando %s CNES em API pública ...", len(pend))
        for n in pend:
            r = complementos._consultar_cnes(n)
            if r is None:
                continue
            enc, campos, fonte, j = r
            with arm.transacao(c):
                c.execute("""INSERT INTO consulta_externa (tipo, codigo, encontrado, razao_social, nome_fantasia, uf_sigla,
                                 municipio, situacao, atividade, fonte, consultado_em, resposta)
                             VALUES ('cnes', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                             ON CONFLICT (tipo, codigo) DO UPDATE SET encontrado = excluded.encontrado,
                                 razao_social = excluded.razao_social, nome_fantasia = excluded.nome_fantasia,
                                 fonte = excluded.fonte, consultado_em = excluded.consultado_em, resposta = excluded.resposta""",
                          (n, enc, *campos, fonte, agora(), json.dumps(j, ensure_ascii=False) if j else None))
            time.sleep(0.4)
    out = {}
    for cod, rs, nf, fonte in c.execute("SELECT codigo, razao_social, nome_fantasia, fonte FROM consulta_externa "
                                        "WHERE tipo = 'cnes' AND encontrado"):
        if cod in codigos and (nf or rs):
            out[cod] = (nf or rs, fonte)
    return out


def _complementar(arm: Armazem, c, duck, consultar_api: bool) -> int:
    tab = "cnes_estabelecimentos"
    if not duck.execute("SELECT count(*) FROM duckdb_tables() WHERE table_name = ?", [tab]).fetchone()[0]:
        return 0
    faltam = {r[0] for r in duck.execute(f'SELECT codigo FROM "{tab}" WHERE nome IS NULL').fetchall()}
    try:
        nomes = _cache_cnes(arm, c, faltam, consultar_api)
    except Exception as e:  # noqa: BLE001 - complemento nunca derruba a rotina
        log.warning("  aviso: consulta de CNES falhou: %s", e)
        nomes = _cache_cnes(arm, c, faltam, False)
    for cod, (nome, fonte) in nomes.items():
        duck.execute(f'UPDATE "{tab}" SET nome = ?, fonte_nome = ? WHERE codigo = ? AND nome IS NULL', [nome, fonte, cod])
    log.info("complementos externos: %s nomes preenchidos", len(nomes))
    return len(nomes)


def _conferir_tipos(arm: Armazem, c, rels: dict) -> list[str]:
    """A chave 'codigo' de cada <coluna>_<assunto> precisa ter o mesmo tipo da coluna do fato."""
    fam = {"character": "text", "char(2)": "text"}
    tipos: dict[str, str] = {"uf_arquivo": "text"}
    for t in arm.tabelas(c):
        for r in arm.campos(c, t):
            tipos[r["nome"]] = tipo_catalogo(r["tipo"])
    avisos = []
    for q, r in rels.items():
        tab = q.split(".", 1)[1]
        if "codigo" not in r["colunas"]:
            continue
        col = next((x for x in sorted(tipos, key=len, reverse=True) if tab.startswith(x + "_")), None)
        tp = fam.get(r["colunas"]["codigo"]["tipo"], r["colunas"]["codigo"]["tipo"])
        if col and fam.get(tipos[col], tipos[col]) != tp:
            avisos.append(f"{tab}.codigo é {tp}, mas a coluna {col} é {tipos[col]}")
    return avisos


# ---------------------------------------------------------------- construção e troca


def construir(arm: Armazem, c, cfg: Config, raiz: Path, fonte: str, consultar_api: bool,
              raiz_sia: Path | None = None, sem_rede: bool = False) -> dict:
    """Monta todas as auxiliares e troca o diretório auxiliares/ de uma vez."""
    esquema = cfg["tabela"]["schema_auxiliar"]
    destino = arm.dir_auxiliares
    novo = destino.with_name(destino.name + ".novo")
    velho = destino.with_name(destino.name + ".velho")
    shutil.rmtree(novo, ignore_errors=True)
    novo.mkdir(parents=True)
    aux = dominios.Aux(raiz)
    obs = observados(arm)
    # base completa do CNES: os estabelecimentos dos dados ausentes da base mais recente vêm da base da
    # competência do último registro deles nos dados (procurados uma vez por competência, guardado no controle)
    cn = cnes.Cnes(arm, cfg)
    cnes_info = None
    if cn.arquivo_atual.exists() and not sem_rede:
        try:
            cnes_info = cn.recuperar(c, ultimas_competencias(arm))
        except Exception as e:  # noqa: BLE001 - sem rede: usa o que já foi recuperado
            log.warning("CNES: busca dos estabelecimentos ausentes falhou: %s", e)
    duck = duckdb_conectar(2, 2)
    aux_sia = dominios.Aux(raiz_sia) if raiz_sia else None
    b = dominios.Construtor(duck, esquema, aux, obs, novo, cnes=[cn.arquivo_atual, cn.arquivo_recuperados],
                            aux_sia=aux_sia)
    b.construir()
    for tab, cod, desc in dominios.ROTULOS_EXTRAS:
        if f"{esquema}.{tab}" in b.rels:
            duck.execute(f'UPDATE "{tab}" SET descricao = ? WHERE codigo = ? AND descricao IS NULL', [desc, cod])
    for tab, cod, desc in dominios.RENOMEAR:
        if f"{esquema}.{tab}" in b.rels:
            duck.execute(f'UPDATE "{tab}" SET descricao = ? WHERE codigo = ?', [desc, cod])
    n_compl = _complementar(arm, c, duck, consultar_api)
    avisos = _conferir_tipos(arm, c, b.rels)
    for a in avisos:
        log.warning("domínios: %s", a)
    for q in b.rels:
        nome = q.split(".", 1)[1]
        duck.execute(f"""COPY "{nome}" TO '{novo / (nome + ".parquet")}' (FORMAT parquet, COMPRESSION zstd)""")
    dic = {"gerado_em": agora(), "origem": "armazem", "esquema": esquema, "fonte": fonte, "versao": dominios.VERSAO,
           "arquivos": sorted(aux.usados), "relacoes": b.rels}
    (novo / "dicionario.json").write_text(json.dumps(dic, ensure_ascii=False, indent=1), encoding="utf-8")
    shutil.rmtree(velho, ignore_errors=True)
    if destino.exists():
        os.replace(destino, velho)
    os.replace(novo, destino)
    shutil.rmtree(velho, ignore_errors=True)
    return {"tabelas": len(b.criadas), "views": len(b.views), "linhas": sum(n for _t, n in b.criadas),
            "nomes_complementados": n_compl, "avisos_tipo": avisos, "cnes": cnes_info}


def sincronizar(arm: Armazem, c, cfg: Config, eid: int | None, houve_carga: bool = False, forcar: bool = False,
                origem=None, sem_rede: bool = False) -> dict:
    """Reconstrói as auxiliares quando o pacote TAB_SIH mudou, quando entraram dados (códigos novos)
    ou quando a lógica de construção mudou (dominios.VERSAO)."""
    origem = origem or criar_origem(cfg)
    # FTP fora do ar: tudo com o que já foi baixado (pacotes TAB_SIH/TAB_SIA e base do CNES)
    sem_rede = sem_rede or (origem.tipo == "ftp" and not ftp_disponivel(cfg["ftp"]["host"]))
    if sem_rede:
        log.warning("domínios: FTP do DATASUS indisponível; usando os pacotes e a base do CNES já baixados")
    raiz = (cfg.trabalho / "auxiliar") if sem_rede and (cfg.trabalho / "auxiliar").is_dir() \
        else origem.diretorio_auxiliares(cfg.trabalho)
    sha, n = hash_diretorio_auxiliar(raiz, cfg["carga"]["arquivo_def"])
    # base completa do CNES: baixada só quando sai competência nova (entra na assinatura)
    cn = cnes.Cnes(arm, cfg)
    try:
        if sem_rede:
            raise RuntimeError("FTP indisponível")
        comp_cnes = cn.atualizar(c)["competencia"]
    except Exception as e:  # noqa: BLE001 - sem rede: segue com a base já carregada
        log.warning("CNES: atualização da base completa falhou: %s", e)
        comp_cnes = cn.competencia_atual(c) if cn.arquivo_atual.exists() else None
    # pacote TAB_SIA (domínios do PA), quando o PA está entre as tabelas sincronizadas
    raiz_sia = None
    if "pa" in cfg.conjuntos:
        cfg_pa = cfg.conjunto("pa")
        try:
            alvo_sia = cfg.trabalho / "auxiliar_tab_sia"
            raiz_sia = alvo_sia if sem_rede and alvo_sia.is_dir() else criar_origem(cfg_pa).diretorio_auxiliares(cfg.trabalho)
            sha_sia, n_sia = hash_diretorio_auxiliar(raiz_sia, cfg_pa["carga"]["arquivo_def"])
            sha, n = f"{sha}+{sha_sia}", n + n_sia
        except Exception as e:  # noqa: BLE001 - sem rede: segue sem os domínios próprios do PA
            log.warning("domínios: pacote TAB_SIA indisponível: %s", e)
            raiz_sia = None
    # Tabela SUS (SIGTAP): acrescenta as competências novas (incremental; poucos MB por mês)
    if not sem_rede:
        try:
            referencias.sigtap()
        except Exception as e:  # noqa: BLE001 - sem o FTP2: segue com a tabela já lida
            log.warning("SIGTAP: atualização falhou: %s", e)
    sha = f"{sha}|sigtap:{referencias.ultima_sigtap()}"
    # sem rede, a construção fica incompleta (estabelecimentos antigos do CNES): a assinatura marca isso
    # e a próxima execução com o FTP no ar refaz tudo
    assinatura = f"{sha}|{dominios.VERSAO}|cnes:{comp_cnes}" + ("|sem_rede" if sem_rede else "")
    ult = c.execute("SELECT sha256 FROM pacote_auxiliar ORDER BY id DESC LIMIT 1").fetchone()
    try:
        existe = json.loads(arm.arquivo_dicionario.read_text(encoding="utf-8")).get("origem") == "armazem"
    except (OSError, ValueError):
        existe = False
    if not (forcar or houve_carga or not existe or not ult or ult[0] != assinatura):
        log.info("domínios: pacote e dados sem alterações (%s arquivos no pacote)", n)
        return {"atualizado": False}
    inicio = agora()
    t = time.time()
    log.info("domínios: construindo a partir de %s...", raiz)
    res = construir(arm, c, cfg, raiz, f"{origem.tipo}:{raiz}", bool(cfg["carga"].get("consultar_apis", True)),
                    raiz_sia=raiz_sia, sem_rede=sem_rede)
    with arm.transacao(c):
        c.execute("INSERT INTO pacote_auxiliar (origem, sha256, arquivos, tabelas, criado_em) VALUES (?, ?, ?, ?, ?)",
                  (str(raiz), assinatura, n, res["tabelas"], agora()))
        arm.evento(c, eid, None, "auxiliares", inicio, mensagem=f'{res["tabelas"]} tabelas + {res["views"]} views',
                   detalhes=res)
    from . import avisos
    motivos = avisos.mudancas_auxiliares(ult[0] if ult else None, assinatura)
    if motivos and not sem_rede:
        avisos.registrar("auxiliares", "Tabelas auxiliares atualizadas", "Motivo: " + "; ".join(motivos) + ".")
    log.info("domínios: %s tabelas + %s views (%s linhas) em %.1fs", res["tabelas"], res["views"], res["linhas"],
             time.time() - t)
    return {"atualizado": True, **res}
