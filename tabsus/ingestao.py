# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sincronização para o armazém em arquivos (Parquet + controle SQLite).

Para cada tabela de dados (RD, SP...): expurgo da janela, listagem da origem, plano (novos,
atualizados, ausentes) e carga paralela. Cada arquivo DBC vira um Parquet: o módulo dbc (Rust) descomprime,
valida os tipos e recodifica para UTF-8, e o DuckDB grava o Parquet num arquivo temporário,
que substitui o anterior de uma vez (os.replace). O controle só é atualizado depois disso; se algo
falhar no meio, a versão anterior continua no lugar.
"""
from __future__ import annotations

import datetime as dt
import logging
import multiprocessing as mp
import os
import shutil
import time
import traceback
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from . import schema
from .armazem import Armazem, agora
from . import dbc as dbc_mod
from .config import Config
from .dbf import ler_cabecalho
from .fonte import ArquivoOrigem, criar_origem, sha256_arquivo
from .recursos import duckdb_conectar

log = logging.getLogger("tabsus")

# letra da spec do módulo dbc por tipo no Parquet (valida faixa/forma; inválido vira nulo e é contado)
_LETRA = {"SMALLINT": "s", "INTEGER": "i", "BIGINT": "b", "DATE": "d", "BOOLEAN": "B", "DOUBLE": "n"}

CID10_FORMA = schema.CID10_FORMA
_INEXISTENTES = ", ".join(f"'{c}'" for c in schema.CID10_INEXISTENTES)
# versão da regra acima; os Parquet gravados antes dela são corrigidos uma vez (ver limpar_cid)
_CID_VERSAO = "2"


def cid_valido(expr: str) -> str:
    """Expressão SQL: o código CID-10 se tiver a forma válida (schema.CID10_FORMA) e existir, senão NULL."""
    return f"CASE WHEN regexp_full_match({expr}, '{CID10_FORMA}') AND {expr} NOT IN ({_INEXISTENTES}) THEN {expr} END"

def _dict(r) -> dict:
    return {k: r[k] for k in r.keys()}



def _limite_memoria() -> float:
    from .recursos import efetivo
    return float(efetivo()["memoria_gb"])


# ------------------------------------------------------------------ conversão de um arquivo


def plano_colunas(cfg: Config, campos: list) -> tuple[str, dict, list[str]]:
    """(spec do módulo dbc sem a constante inicial, colunas tipadas para o read_csv, expressões do SELECT).
    `campos`: linhas da tabela campo (todas as colunas da tabela, na ordem)."""
    regras = schema.regras_tipos(cfg)
    cids = {c.lower() for c in cfg["tabela"].get("campos_cid", [])}
    spec, leitura, select = [], {"arquivo_id": "INTEGER"}, ["arquivo_id"]
    for c in campos:
        col, tipo, dbf = c["nome"], c["tipo"], c["campo_dbf"]
        if col in regras["centavos"]:
            spec.append(f"{dbf}:n")
            leitura[col] = "DECIMAL(18,2)"
            expr = f"CAST(round({col} * 100) AS {tipo})"
        elif tipo.startswith("DECIMAL"):
            spec.append(f"{dbf}:n")
            leitura[col] = tipo
            expr = col
        elif tipo == "VARCHAR":
            spec.append(f"{dbf}:{'z' if col in cids else 't'}")
            leitura[col] = "VARCHAR"
            # o módulo dbc escapa \\, \t, \n e \r no texto tabulado; códigos quase nunca têm
            expr = (f"CASE WHEN strpos({col}, '\\') > 0 THEN replace(replace(replace(replace(replace({col}, "
                    f"'\\\\', chr(1)), '\\t', chr(9)), '\\n', chr(10)), '\\r', chr(13)), chr(1), '\\') ELSE {col} END")
        else:
            spec.append(f"{dbf}:{_LETRA[tipo]}")
            leitura[col] = tipo
            expr = col
        if col in cids:
            expr = cid_valido(expr)
        if col in regras["nulo_zero"]:
            expr = f"coalesce({expr}, 0)"
        select.append(f"{expr} AS {col}" if expr != col else col)
    return ",".join(spec), leitura, select


def converter(cfg: Config, dbc: Path, destino: Path, arquivo_id: int, campos: list, codificacao: str,
              threads: int = 1) -> tuple[int, Counter]:
    """DBC -> Parquet (destino é substituído de uma vez). Retorna (linhas, valores inválidos por coluna)."""
    spec, leitura, select = plano_colunas(cfg, campos)
    destino.parent.mkdir(parents=True, exist_ok=True)
    tsv = destino.with_name(destino.stem + f".{os.getpid()}.tsv")
    tmp = destino.with_name(destino.stem + f".{os.getpid()}.parquet.tmp")
    ruins: Counter = Counter()
    try:
        r = dbc_mod.para_tsv(dbc, tsv, f"={arquivo_id}," + spec, codificacao)
        for campo, (qtd, _exemplo) in r["invalidos"].items():
            ruins[campo.lower()] += int(qtd)
        # memória: a do perfil dividida entre os arquivos convertidos ao mesmo tempo
        con = duckdb_conectar(threads, max(0.5, _limite_memoria() / max(1, cfg.workers)))
        try:
            con.execute("SET preserve_insertion_order = true")
            cols = "{" + ", ".join(f"'{k}': '{v}'" for k, v in leitura.items()) + "}"
            q = (f"COPY (SELECT {', '.join(select)} FROM read_csv(?, delim = '\t', header = false, quote = '', "
                 f"escape = '', nullstr = '\\N', auto_detect = false, columns = {cols})) "
                 f"TO '{tmp}' (FORMAT parquet, COMPRESSION zstd, COMPRESSION_LEVEL {int(cfg['armazem']['nivel_zstd'])}, "
                 f"ROW_GROUP_SIZE {int(cfg['armazem']['linhas_por_grupo'])})")
            linhas = con.execute(q, [str(tsv)]).fetchone()[0]
        finally:
            con.close()
        os.replace(tmp, destino)
        return int(linhas), ruins
    finally:
        tsv.unlink(missing_ok=True)
        tmp.unlink(missing_ok=True)


# ------------------------------------------------------------------ worker

_W: dict = {}


def iniciar_worker(cfg: Config):
    _W["cfg"] = cfg
    _W["arm"] = Armazem(cfg)


def _novos_campos(cfg: Config, cab, campos_atuais: list) -> list:
    existentes = {c["nome"] for c in campos_atuais}
    regras = schema.regras_tipos(cfg)
    from .comentarios import COLUNAS as COM
    out = []
    for c in cab.campos:
        if not schema.campo_importado(cfg, c.nome):
            continue
        col = schema.coluna(cfg, c.nome)
        if col not in existentes:
            out.append((col, c, schema.tipo_pg(c, regras, col), COM.get(f"{cfg['tabela']['nome']}.{col}") or COM.get(col)))
    return out


def processar(job: dict) -> dict:
    """Carga de um arquivo (nunca levanta exceção; o resultado diz o que houve)."""
    cfg: Config = _W["cfg"]
    arm: Armazem = _W["arm"]
    tabela = cfg["tabela"]["nome"]
    inicio_t, inicio = time.time(), agora()
    arq = ArquivoOrigem(job["nome"], job["prefixo"], job["uf"], job["ano"], job["mes"], job["tamanho"],
                        dt.datetime.fromisoformat(job["modificado"]))
    local, temporario = None, False
    try:
        if job["remoto"]:
            if _W.get("ftp") is None:
                from .fonte import OrigemFTP
                _W["ftp"] = OrigemFTP(cfg)
            local, temporario = _W["ftp"].obter(arq, cfg.trabalho)
        else:
            local = Path(job["local"])
        sha = sha256_arquivo(local)
        destino = arm.caminho(tabela, arq.ano, arq.uf, arq.nome)
        with arm.conectar() as c:
            if not job["forcar"] and job["sha_anterior"] == sha and destino.exists():
                with arm.transacao(c):
                    c.execute("""UPDATE arquivo SET origem_tamanho = ?, origem_modificado = ?, ultima_verificacao = ?,
                                 erro = NULL WHERE id = ?""", (arq.tamanho, arq.modificado.isoformat(), agora(), job["arquivo_id"]))
                    arm.evento(c, job["execucao_id"], job["arquivo_id"], "sem_alteracao", inicio,
                               mensagem="data/tamanho mudaram na origem, mas o conteúdo (sha256) é o mesmo")
                return {"nome": arq.nome, "acao": "sem_alteracao", "linhas": 0, "removidas": 0,
                        "segundos": time.time() - inicio_t, "caminho": str(destino)}
            cab = ler_cabecalho(local)   # o cabeçalho DBF do .dbc não é comprimido
            campos = arm.campos(c, tabela)
            novos = _novos_campos(cfg, cab, campos)
            if novos:   # campo novo no layout (ex.: FONTE_ORC em 2025): entra no fim do esquema
                with arm.transacao(c):
                    criados = arm.adicionar_campos(c, tabela, novos, arq.nome)
                if criados:
                    log.info("%s: campos novos %s", arq.nome, ", ".join(criados))
                campos = arm.campos(c, tabela)
            linhas_antes = job.get("linhas_anteriores") or 0
        linhas, ruins = converter(cfg, local, destino, job["arquivo_id"], campos,
                                  cab.codificacao(cfg["carga"]["codificacao_padrao"]),
                                  int(cfg["armazem"]["threads_por_worker"]))
        acao = "atualizacao" if job["versao"] > 0 else "inclusao"
        detalhes = {"campos": len(campos), "registros_dbf": cab.n_registros, "valores_invalidos": dict(ruins),
                    "colunas": len(campos), "bytes_parquet": destino.stat().st_size}
        with arm.conectar() as c, arm.transacao(c):
            c.execute("""UPDATE arquivo SET situacao = 'carregado', origem_tamanho = ?, origem_modificado = ?, sha256 = ?,
                                linhas = ?, versao = versao + 1, primeira_carga = coalesce(primeira_carga, ?),
                                ultima_carga = ?, ultima_verificacao = ?, erro = NULL WHERE id = ?""",
                      (arq.tamanho, arq.modificado.isoformat(), sha, linhas, agora(), agora(), agora(), job["arquivo_id"]))
            arm.evento(c, job["execucao_id"], job["arquivo_id"], acao, inicio, removidas=linhas_antes,
                       inseridas=linhas, detalhes=detalhes)
        if job.get("apagar_origem") and not job["remoto"]:
            Path(local).unlink(missing_ok=True)
        return {"nome": arq.nome, "acao": acao, "linhas": linhas, "removidas": linhas_antes,
                "invalidos": sum(ruins.values()), "segundos": time.time() - inicio_t, "caminho": str(destino),
                "colunas": len(campos)}
    except Exception as e:  # noqa: BLE001
        msg = f"{type(e).__name__}: {e}"
        try:
            with arm.conectar() as c, arm.transacao(c):
                c.execute("""UPDATE arquivo SET erro = ?, ultima_verificacao = ?,
                             situacao = CASE WHEN situacao = 'carregado' THEN situacao ELSE 'erro' END WHERE id = ?""",
                          ((msg + "\n" + traceback.format_exc(limit=3))[:4000], agora(), job["arquivo_id"]))
                arm.evento(c, job["execucao_id"], job["arquivo_id"], "erro", inicio, mensagem=msg[:4000])
        except Exception:  # noqa: BLE001
            pass
        return {"nome": arq.nome, "acao": "erro", "erro": msg, "segundos": time.time() - inicio_t}
    finally:
        if temporario and local is not None:
            Path(local).unlink(missing_ok=True)


# ------------------------------------------------------------------ orquestração


def _pool(cfg: Config, workers: int):
    return ProcessPoolExecutor(max_workers=workers, mp_context=mp.get_context("spawn"),
                               initializer=iniciar_worker, initargs=(cfg,))


def _precisa_atualizar(r: dict, a: ArquivoOrigem) -> bool:
    if r["origem_tamanho"] != a.tamanho or not r["origem_modificado"]:
        return True
    return abs((dt.datetime.fromisoformat(r["origem_modificado"]) - a.modificado).total_seconds()) > 60


def expurgar(arm: Armazem, c, cfg: Config, eid) -> dict:
    """Remove o que ficou fora do período e das UFs escolhidos para o conjunto (pastas ano_arquivo=<AAAA> e
    uf_arquivo=<UF>), marcando os arquivos como expurgados no controle."""
    ano_min, ano_max, ufs = cfg.ano_minimo, cfg.ano_maximo, cfg.ufs_selecionadas
    tabela, prefixo = cfg["tabela"]["nome"], cfg["carga"]["prefixo"]
    removidas = []

    def remover(pasta: Path, ano: int, uf: str | None, motivo: str):
        cond, args = "substr(competencia, 1, 4) = ? AND prefixo = ?", [str(ano), prefixo]
        if uf:
            cond, args = cond + " AND uf = ?", args + [uf]
        with arm.transacao(c):
            linhas = c.execute(f"SELECT coalesce(sum(linhas), 0) FROM arquivo WHERE situacao = 'carregado' AND {cond}",
                               args).fetchone()[0]
            ids = [r[0] for r in c.execute(f"SELECT id FROM arquivo WHERE {cond} AND situacao <> 'expurgado'", args)]
            c.execute(f"UPDATE arquivo SET situacao = 'expurgado', linhas = 0, ultima_verificacao = ? WHERE {cond}",
                      [agora(), *args])
            for aid in ids:
                arm.evento(c, eid, aid, "expurgo", agora(), mensagem=f"{motivo}: {pasta.name} removida")
        shutil.rmtree(pasta)
        log.info("expurgo: %s/%s removida (%s linhas, %s arquivos): %s", tabela, pasta.relative_to(arm.dir_fato(tabela)),
                 linhas, len(ids), motivo)
        removidas.append({"pasta": f"{tabela}/{pasta.relative_to(arm.dir_fato(tabela))}", "linhas": int(linhas),
                          "arquivos": len(ids)})

    d = arm.dir_fato(tabela)
    for p in sorted(d.glob("ano_arquivo=*")) if d.is_dir() else []:
        ano = int(p.name.split("=", 1)[1])
        if ano < ano_min or ano > ano_max:
            remover(p, ano, None, f"fora do período escolhido ({ano_min}–{ano_max})")
        elif ufs:
            for q in sorted(p.glob("uf_arquivo=*")):
                uf = q.name.split("=", 1)[1].upper()
                if uf not in ufs:
                    remover(q, ano, uf, "UF fora da seleção")
    c.execute("""UPDATE arquivo SET situacao = 'expurgado' WHERE (competencia < ? OR competencia >= ?)
                 AND situacao <> 'expurgado' AND prefixo = ?""", (f"{ano_min:04d}-01-01", f"{ano_max + 1:04d}-01-01", prefixo))
    return {"ano_minimo": ano_min, "ano_maximo": ano_max, "ufs": ufs, "pastas_removidas": removidas}


def sincronizar(cfg: Config, ufs=None, anos=None, arquivos=None, forcar=False, dry_run=False,
                workers=None, comando="sync", tabelas=None, apagar_origem=False, sem_auxiliares=False) -> dict:
    """Sincroniza cada tabela de dados com o armazém em arquivos e, ao final, as auxiliares (uma vez)."""
    workers = workers or cfg.workers
    tabelas = tabelas or cfg.conjuntos
    arm = Armazem(cfg)
    arm.criar_controle()
    resumo: dict = {"tabelas": {}, "armazem": str(arm.raiz)}
    situacao = "erro"
    with arm.trava(), arm.conectar() as c:
        params = {"tabelas": tabelas, "ufs": ufs, "anos": anos, "arquivos": arquivos, "forcar": forcar,
                  "dry_run": dry_run, "workers": workers, "janela": [cfg.ano_minimo, cfg.ano_maximo],
                  "origem": cfg["origem"]["tipo"], "destino": "parquet"}
        eid = None if dry_run else arm.iniciar_execucao(c, comando, params)
        try:
            for nome in tabelas:
                cfgt = cfg.conjunto(nome)
                log.info("==== tabela %s (%s*) -> Parquet ====", nome, cfgt["carga"]["prefixo"])
                resumo["tabelas"][nome] = _sincronizar_tabela(arm, c, cfgt, eid, ufs, anos, arquivos, forcar,
                                                              dry_run, workers, apagar_origem)
            # Atenção Primária: pacote pronto do repositório de dados (GitHub), conforme a escolha do painel;
            # só na sincronização completa (sem filtro de tabela, UF, ano ou arquivo) e com escolha gravada
            sel_aps = (cfg.get("selecao") or {}).get("aps")
            if not dry_run and sel_aps is not None and not (ufs or anos or arquivos) and tabelas == cfg.conjuntos:
                from . import aps_pacote
                try:
                    resumo["tabelas"]["aps"] = aps_pacote.sincronizar(arm, cfg, sel_aps)
                except Exception as e:  # noqa: BLE001 - sem rede ou GitHub fora do ar: não invalida o resto
                    log.error("aps: repositório de dados indisponível: %s", e)
                    resumo["tabelas"]["aps"] = {"erros": [{"arquivo": "aps (repositório de dados)", "erro": str(e)}]}
            tabs = resumo["tabelas"].values()
            resumo["houve_carga"] = any(t.pop("_houve_carga", False) for t in tabs)
            # auxiliares: refeitas se o pacote TAB_SIH mudou ou se entraram dados (todo código presente
            # nos dados precisa existir na auxiliar)
            if not sem_auxiliares and not dry_run:
                from . import auxiliares
                resumo["dominios"] = auxiliares.sincronizar(arm, c, cfg, eid, houve_carga=resumo["houve_carga"])
            # ocupação de leitos (SIH × leitos do CNES): leitos novos do CNES e anos com RD/SP alterados
            ocup = (cfg.get("selecao") or {}).get("ocupacao", {"ativo": True}).get("ativo", True)
            if not dry_run and ocup and not (ufs or anos or arquivos) and {"rd", "sp"} & set(tabelas):
                from . import ocupacao
                try:
                    resumo["ocupacao"] = ocupacao.atualizar(arm, cfg)
                except Exception as e:  # noqa: BLE001 - não invalida a sincronização dos dados
                    log.error("ocupação de leitos não atualizada: %s", e)
                    resumo["ocupacao"] = {"erro": str(e)}
            resumo["linhas_inseridas"] = sum(t.get("linhas_inseridas", 0) for t in tabs)
            resumo["linhas_removidas"] = sum(t.get("linhas_removidas", 0) for t in tabs)
            resumo["erros"] = [e for t in tabs for e in t.get("erros", [])][:50]
            situacao = "parcial" if resumo["erros"] else "sucesso"
            return resumo
        except Exception as e:
            resumo["erro_fatal"] = f"{type(e).__name__}: {e}"
            raise
        finally:
            if eid is not None:
                arm.finalizar_execucao(c, eid, situacao, resumo)


def _sincronizar_tabela(arm: Armazem, c, cfg: Config, eid, ufs, anos, arquivos, forcar, dry_run, workers,
                        apagar_origem) -> dict:
    resumo: dict = {}
    tabela, prefixo = cfg["tabela"]["nome"], cfg["carga"]["prefixo"]
    origem = criar_origem(cfg)
    if not dry_run:
        resumo["expurgo"] = expurgar(arm, c, cfg, eid)
        resumo["limpeza_cid"] = limpar_cid(arm, c, cfg, eid)
    sel = cfg.ufs_selecionadas
    ufs = [u for u in ufs if u in sel] if ufs and sel else (ufs or sel)

    listagem = origem.listar()
    log.info("origem (%s): %s arquivos %s*", origem.tipo, len(listagem), prefixo)
    filtro_nomes = {n.upper() for n in arquivos} if arquivos else None

    def no_escopo(uf, ano, nome):
        return (not ufs or uf in ufs) and (not anos or ano in anos) and (filtro_nomes is None or nome.upper() in filtro_nomes)

    janela = [a for a in listagem if cfg.ano_minimo <= a.ano <= cfg.ano_maximo and no_escopo(a.uf, a.ano, a.nome)]
    regs = {r["nome"].upper(): _dict(r) for r in c.execute("SELECT * FROM arquivo WHERE prefixo = ?", (prefixo,))}
    novos, atualizar = [], []
    for a in janela:
        r = regs.get(a.nome.upper())
        destino = arm.caminho(tabela, a.ano, a.uf, a.nome)
        if r is None or r["situacao"] in ("pendente", "removido", "expurgado") or \
                (r["situacao"] == "erro" and r["versao"] == 0):
            novos.append(a)
        elif forcar or r["situacao"] == "erro" or r["erro"] or not destino.exists() or _precisa_atualizar(r, a):
            atualizar.append(a)
    presentes = {a.nome.upper() for a in listagem}
    ausentes = [r for n, r in regs.items() if r["situacao"] == "carregado" and n not in presentes
                and cfg.ano_minimo <= int(r["competencia"][:4]) <= cfg.ano_maximo
                and no_escopo(r["uf"], int(r["competencia"][:4]), r["nome"])]
    if ausentes and (not cfg["carga"]["remover_ausentes"] or len(listagem) < int(cfg["carga"]["min_arquivos_listagem"])):
        if cfg["carga"]["remover_ausentes"]:
            log.warning("listagem com só %s arquivos (< min_arquivos_listagem): remoção de %s ausentes ignorada",
                        len(listagem), len(ausentes))
        ausentes = []
    log.info("plano: %s novos, %s possivelmente atualizados, %s ausentes na origem", len(novos), len(atualizar), len(ausentes))
    resumo["plano"] = {"novos": len(novos), "verificar_atualizacao": len(atualizar), "ausentes": len(ausentes)}
    if dry_run:
        resumo.update(novos=[a.nome for a in novos][:200], atualizar=[a.nome for a in atualizar][:200],
                      ausentes=[r["nome"] for r in ausentes][:200])
        return resumo

    with arm.transacao(c):
        for a in novos:
            c.execute("""INSERT INTO arquivo (nome, prefixo, uf, competencia, situacao) VALUES (?, ?, ?, ?, 'pendente')
                         ON CONFLICT (nome) DO UPDATE SET situacao = CASE WHEN situacao = 'carregado' THEN situacao
                                                                         ELSE 'pendente' END""",
                      (a.nome, a.prefixo, a.uf, a.competencia.isoformat()))
    regs = {r["nome"].upper(): _dict(r) for r in c.execute("SELECT * FROM arquivo WHERE prefixo = ?", (prefixo,))}

    # esquema inicial: sem campos ainda, lê o cabeçalho do arquivo mais recente e maior
    alvo = novos + atualizar
    if alvo and not arm.campos(c, tabela):
        a = max(alvo, key=lambda x: (x.competencia, x.tamanho))
        caminho, temp = origem.obter(a, cfg.trabalho)
        try:
            cab = ler_cabecalho(caminho)
        finally:
            if temp:
                Path(caminho).unlink(missing_ok=True)
        with arm.transacao(c):
            criados = arm.adicionar_campos(c, tabela, _novos_campos(cfg, cab, []), a.nome)
        log.info("esquema de %s criado com %s colunas (de %s)", tabela, len(criados), a.nome)
    n_campos = len(arm.campos(c, tabela))
    # descrições das colunas: comentarios.py é a referência (podem mudar sem campo novo)
    from .comentarios import COLUNAS as COM
    with arm.transacao(c):
        for r in arm.campos(c, tabela):
            d = COM.get(f"{tabela}.{r['nome']}") or COM.get(r["nome"])
            if d and d != r["descricao"]:
                c.execute("UPDATE campo SET descricao = ? WHERE tabela = ? AND nome = ?", (d, tabela, r["nome"]))

    # remoção dos ausentes na origem
    rem_total = 0
    for r in ausentes:
        p = arm.caminho(tabela, int(r["competencia"][:4]), r["uf"], r["nome"])
        with arm.transacao(c):
            n = int(r["linhas"] or 0)
            c.execute("UPDATE arquivo SET situacao = 'removido', linhas = 0, ultima_verificacao = ? WHERE id = ?",
                      (agora(), r["id"]))
            arm.evento(c, eid, r["id"], "remocao", agora(), removidas=n, mensagem="arquivo não existe mais na origem")
        p.unlink(missing_ok=True)
        rem_total += n
        log.info("removido %s (%s linhas): não existe mais na origem", r["nome"], n)
    resumo["removidos"] = {"arquivos": len(ausentes), "linhas": rem_total}

    jobs = []
    for a in alvo:
        r = regs[a.nome.upper()]
        jobs.append({"arquivo_id": r["id"], "nome": a.nome, "prefixo": a.prefixo, "uf": a.uf, "ano": a.ano, "mes": a.mes,
                     "tamanho": a.tamanho, "modificado": a.modificado.isoformat(), "sha_anterior": r["sha256"],
                     "versao": r["versao"], "linhas_anteriores": int(r["linhas"] or 0), "execucao_id": eid,
                     "forcar": forcar, "remoto": origem.tipo == "ftp", "apagar_origem": apagar_origem,
                     "local": str(origem.dir_dados / a.nome) if origem.tipo == "diretorio" else None})
    jobs.sort(key=lambda j: -j["tamanho"])
    resultados = []
    if jobs:
        t0, tot = time.time(), 0
        with _pool(cfg, min(workers, len(jobs))) as ex:
            futs = [ex.submit(processar, j) for j in jobs]
            for i, f in enumerate(as_completed(futs), 1):
                r = f.result()
                resultados.append(r)
                tot += r.get("linhas", 0)
                el = time.time() - t0
                if r["acao"] == "erro":
                    log.error("[%d/%d] %s ERRO: %s", i, len(jobs), r["nome"], r["erro"])
                else:
                    log.info("[%d/%d] %s %s: %s linhas em %.1fs | total %s linhas, %.0f linhas/s", i, len(jobs),
                             r["nome"], r["acao"], r.get("linhas", 0), r["segundos"], tot, tot / el if el else 0)

    # campo novo no meio da carga: os Parquet antigos ganham a coluna (nula) para manter um só esquema
    if len(arm.campos(c, tabela)) != n_campos or any(r.get("colunas", n_campos) != n_campos for r in resultados):
        resumo["uniformizacao"] = uniformizar(arm, c, cfg, eid)

    resumo["_houve_carga"] = any(r["acao"] in ("inclusao", "atualizacao") for r in resultados) or bool(ausentes)
    cont = Counter(r["acao"] for r in resultados)
    resumo["arquivos"] = dict(cont)
    resumo["linhas_inseridas"] = sum(r.get("linhas", 0) for r in resultados)
    resumo["linhas_removidas"] = sum(r.get("removidas", 0) for r in resultados) + rem_total
    resumo["erros"] = [{"arquivo": r["nome"], "erro": r["erro"]} for r in resultados if r["acao"] == "erro"][:50]
    _faixa = schema.faixa   # resumo de competências que a notificação usa
    por_nome = {j["nome"]: j for j in jobs}
    resumo["competencias"] = {
        "incluidas": _faixa([(por_nome[r["nome"]], r.get("linhas", 0)) for r in resultados if r["acao"] == "inclusao"]),
        "atualizadas": _faixa([(por_nome[r["nome"]], r.get("linhas", 0)) for r in resultados if r["acao"] == "atualizacao"]),
        "removidas": _faixa([({"ano": int(r["competencia"][:4]), "mes": int(r["competencia"][5:7]), "uf": r["uf"]},
                              int(r["linhas"] or 0)) for r in ausentes]),
    }
    return resumo


def uniformizar(arm: Armazem, c, cfg: Config, eid) -> dict:
    """Reescreve os Parquet que não têm todas as colunas da tabela `campo` (acrescenta as que faltam,
    nulas, na ordem certa). Só acontece quando o DATASUS acrescenta um campo ao layout."""
    tabela = cfg["tabela"]["nome"]
    campos = arm.campos(c, tabela)
    esperado = ["arquivo_id"] + [r["nome"] for r in campos]
    tipos = {r["nome"]: r["tipo"] for r in campos}
    con = duckdb_conectar(int(cfg['armazem']['threads_por_worker']), max(0.5, _limite_memoria() / max(1, cfg.workers)))
    feitos = 0
    try:
        for p in arm.arquivos_parquet(tabela):
            atuais = [r[0] for r in con.execute("SELECT name FROM parquet_schema(?) WHERE num_children IS NULL", [str(p)]).fetchall()]
            if atuais == esperado:
                continue
            sel = ", ".join(n if n in atuais else f"CAST(NULL AS {tipos[n]}) AS {n}" for n in esperado)
            tmp = p.with_name(p.stem + ".uniformizar.tmp")
            con.execute(f"COPY (SELECT {sel} FROM read_parquet(?)) TO '{tmp}' (FORMAT parquet, COMPRESSION zstd, "
                        f"COMPRESSION_LEVEL {int(cfg['armazem']['nivel_zstd'])}, ROW_GROUP_SIZE {int(cfg['armazem']['linhas_por_grupo'])})",
                        [str(p)])
            os.replace(tmp, p)
            feitos += 1
    finally:
        con.close()
    if feitos:
        with arm.transacao(c):
            arm.evento(c, eid, None, "uniformizacao", agora(), mensagem=f"{feitos} arquivos de {tabela} com colunas novas")
        log.info("uniformização: %s arquivos de %s reescritos com as colunas novas", feitos, tabela)
    return {"arquivos": feitos}


def limpar_cid(arm: Armazem, c, cfg: Config, eid) -> dict:
    """Grava como nulo, nos Parquet já carregados, os códigos de diagnóstico fora da forma da CID-10
    (CID10_FORMA). Roda uma vez por tabela; a carga nova já aplica a regra na conversão."""
    tabela = cfg["tabela"]["nome"]
    marca = arm.dir_fato(tabela) / ".cid_limpo"
    nomes = {r["nome"] for r in arm.campos(c, tabela)}
    cids = [k for k in (x.lower() for x in cfg["tabela"].get("campos_cid", [])) if k in nomes]
    if not cids or not arm.dir_fato(tabela).is_dir() or (marca.exists() and marca.read_text(encoding="utf-8").strip() == _CID_VERSAO):
        return {"arquivos": 0, "linhas": 0}
    con = duckdb_conectar(int(cfg['armazem']['threads_por_worker']) * max(1, cfg.workers), _limite_memoria())
    feitos = linhas = 0
    ruim = " OR ".join(f"{k} IS NOT NULL AND {cid_valido(k)} IS NULL" for k in cids)
    try:
        for p in arm.arquivos_parquet(tabela):
            n = con.execute(f"SELECT count(*) FROM read_parquet(?) WHERE {ruim}", [str(p)]).fetchone()[0]
            if not n:
                continue
            atuais = [r[0] for r in con.execute("SELECT name FROM parquet_schema(?) WHERE num_children IS NULL",
                                                [str(p)]).fetchall()]
            sel = ", ".join(f"{cid_valido(k)} AS {k}" if k in cids else k for k in atuais)
            tmp = p.with_name(p.stem + ".cid.tmp")
            con.execute("SET preserve_insertion_order = true")
            con.execute(f"COPY (SELECT {sel} FROM read_parquet(?)) TO '{tmp}' (FORMAT parquet, COMPRESSION zstd, "
                        f"COMPRESSION_LEVEL {int(cfg['armazem']['nivel_zstd'])}, "
                        f"ROW_GROUP_SIZE {int(cfg['armazem']['linhas_por_grupo'])})", [str(p)])
            os.replace(tmp, p)
            feitos += 1
            linhas += n
    finally:
        con.close()
    if feitos:
        with arm.transacao(c):
            arm.evento(c, eid, None, "uniformizacao", agora(),
                       mensagem=f"{linhas} registros de {tabela} com diagnóstico fora da CID-10 gravados como nulo "
                                f"({feitos} arquivos)")
        log.info("CID-10: %s registros de %s em %s arquivos com código inválido gravado como nulo", linhas, tabela, feitos)
    marca.write_text(_CID_VERSAO, encoding="utf-8")
    return {"arquivos": feitos, "linhas": linhas}


def status(cfg: Config) -> dict:
    arm = Armazem(cfg)
    if not arm.arquivo_controle.exists():
        return {"armazem": str(arm.raiz), "situacao": "vazio"}
    with arm.conectar() as c:
        por = [_dict(r) for r in c.execute("""SELECT prefixo, situacao, count(*) AS arquivos, sum(linhas) AS linhas
                                               FROM arquivo GROUP BY 1, 2 ORDER BY 1, 2""")]
        ult = arm.ultima_sincronizacao()
    tam = {t: sum(p.stat().st_size for p in arm.arquivos_parquet(t)) for t in cfg.conjuntos}
    return {"armazem": str(arm.raiz), "ultima_sincronizacao": ult, "arquivos": por,
            "bytes_por_tabela": tam}
