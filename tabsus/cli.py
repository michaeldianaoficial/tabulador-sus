# SPDX-License-Identifier: AGPL-3.0-or-later
"""Linha de comando: tabsus <comando> [opções]"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from logging.handlers import RotatingFileHandler

from . import config as cfgmod
from .armazem import EmExecucao


def _log(cfg, verboso: bool):
    d = cfg.trabalho / "log"
    d.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S")
    raiz = logging.getLogger("tabsus")
    raiz.setLevel(logging.DEBUG if verboso else logging.INFO)
    h2 = RotatingFileHandler(d / "tabsus.log", maxBytes=20 << 20, backupCount=5, encoding="utf-8")
    h2.setFormatter(fmt)
    raiz.handlers[:] = [h2]
    if sys.stdout is not None:   # pythonw (atalho do Windows) não tem console
        h1 = logging.StreamHandler(sys.stdout)
        h1.setFormatter(fmt)
        raiz.handlers.insert(0, h1)


def _lista(v):
    return [x.strip().upper() for x in v.split(",") if x.strip()] if v else None


def _anos(v):
    return [int(x) for x in v.split(",")] if v else None


def _sync_recente(cfg, horas) -> bool:
    """True se houve sincronização concluída (sucesso ou parcial) nas últimas `horas`."""
    import datetime as dt
    from .armazem import Armazem
    fim = Armazem(cfg).ultima_sincronizacao()
    return bool(fim) and dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(fim) < dt.timedelta(hours=horas)


def cmd_sync(cfg, a):
    if a.se_desatualizado is not None and _sync_recente(cfg, a.se_desatualizado):
        logging.getLogger("tabsus").info("última sincronização tem menos de %s h; nada a fazer", a.se_desatualizado)
        return 0
    from . import ingestao
    res = ingestao.sincronizar(cfg, ufs=_lista(a.ufs), anos=_anos(a.anos), arquivos=_lista(a.arquivos),
                               forcar=a.forcar, dry_run=a.dry_run, workers=a.workers,
                               comando="sync" if not a.forcar else "recarregar",
                               tabelas=_tabelas(cfg, getattr(a, "tabelas", None)),
                               apagar_origem=getattr(a, "apagar_origem", False), sem_auxiliares=a.sem_auxiliares)
    print(json.dumps(res, indent=2, ensure_ascii=False, default=str))
    if not a.dry_run and not (a.ufs or a.anos or a.arquivos or getattr(a, "tabelas", None)):
        from . import automacao
        automacao.marcar()
    return 1 if res.get("erros") else 0


def _tabelas(cfg, txt):
    if not txt:
        return None
    t = [x.strip().lower() for x in txt.split(",") if x.strip()]
    ruins = [x for x in t if x not in cfg["conjuntos"]]
    if ruins:
        raise SystemExit(f"tabela(s) desconhecida(s): {', '.join(ruins)} (configuradas: {', '.join(cfg['conjuntos'])})")
    return t


def cmd_automatico(cfg, a):
    from . import automacao
    return automacao.executar(cfg, intervalo_horas=a.intervalo)


def cmd_dominios(cfg, a):
    from . import auxiliares
    from .armazem import Armazem
    arm = Armazem(cfg)
    arm.criar_controle()
    with arm.trava(), arm.conectar() as c:
        res = auxiliares.sincronizar(arm, c, cfg, None, forcar=a.forcar, sem_rede=a.sem_rede)
    print(json.dumps(res, indent=2, ensure_ascii=False, default=str))
    return 0


def cmd_status(cfg, a):
    from . import ingestao
    print(json.dumps(ingestao.status(cfg), indent=2, ensure_ascii=False, default=str))
    return 0


def cmd_sql(cfg, a):
    """SQL à mão no DuckDB do armazém: sih.rd, sih.sp, sia.pa, sih_aux.* e sih_ctl.* (cópia do controle)."""
    from .bi import conexao
    bd = conexao.Banco(conexao.carregar_config())
    bd.carregar_controle()
    con = bd.con
    con.execute("SET search_path = 'sih,sia,sih_aux,sih_ctl,main'")

    def rodar(texto: str) -> bool:
        try:
            for st in con.extract_statements(texto):
                rel = con.sql(st.query)
                if rel is None:
                    continue
                if a.csv:
                    rel.write_csv(a.csv)
                    print(f"{len(rel)} linha(s) → {a.csv}")
                else:
                    rel.show(max_rows=a.linhas, max_width=10_000)
            return True
        except Exception as e:  # noqa: BLE001 - mostra o erro e segue (modo interativo)
            print(f"erro: {e}", file=sys.stderr)
            return False

    if a.consulta or a.arquivo:
        texto = a.consulta if a.consulta else open(a.arquivo, encoding="utf-8").read()
        return 0 if rodar(texto) else 1
    if not sys.stdin.isatty():
        return 0 if rodar(sys.stdin.read()) else 1
    print("DuckDB sobre o armazém: sih.rd, sih.sp, sia.pa, sih_aux.*, sih_ctl.* (termine com ; e Enter; Ctrl+D sai)")
    buf: list[str] = []
    while True:
        try:
            linha = input("tabsus> " if not buf else "   ...> ")
        except EOFError:
            print()
            return 0
        except KeyboardInterrupt:
            print()
            buf = []
            continue
        buf.append(linha)
        if linha.rstrip().endswith(";"):
            rodar("\n".join(buf))
            buf = []


def cmd_web(cfg, a):
    from .bi import app as bi_app, conexao, metadados
    if a.acao == "metadados":
        from .bi.armazenamento import Armazenamento
        cat = metadados.construir(conexao.carregar_config(), Armazenamento().classes())
        for d in cat.diagnostico:
            if "validad" not in d["tipo"]:
                print(f"  {d['tipo']}: {d['objeto']} — {d['detalhe']}")
        print(f"{len(cat.vars)} variáveis em {len(cat.fatos)} tabelas de dados ({cat.duracao_s}s) → {conexao.ARQ_CATALOGO}")
        return 0
    if a.acao == "fichas":
        from .bi import fichas
        from .armazem import Armazem
        import json as _json
        arm = Armazem(cfg)
        dic = _json.loads(arm.arquivo_dicionario.read_text(encoding="utf-8")) if arm.arquivo_dicionario.exists() else {}
        destino = Path(a.pasta) if getattr(a, "pasta", None) else Path(__file__).resolve().parent.parent / "docs" / "fichas"
        feitos = fichas.gravar_todas(metadados.Catalogo.carregar(), destino, dic, {}, cfg, conexao.carregar_modelo())
        print(f"{len(feitos)} fichas técnicas → {destino}")
        return 0
    if a.acao == "assistente":
        from .bi import assistente, provedores
        ac = assistente.configuracao(conexao.carregar_config())
        if not ac["configurado"]:
            print("Assistente sem modelos. Configure no painel: menu ⋯ → Assistente de IA "
                  f"(fica em {provedores.ARQ_FILA}). Sem isso, a interface usa o modo manual (copiar e colar).")
            return 1
        falhas = 0
        for n, item in enumerate(ac["fila"], 1):
            try:
                r = provedores.chamar(item, "Responda em uma palavra.", "Diga OK.", False, 0.0, 60).strip()
                print(f"{n}. {provedores.rotulo(item)}: {r[:40]}")
            except provedores.ErroProvedor as e:
                falhas += 1
                print(f"{n}. {provedores.rotulo(item)}: falhou ({e})")
        return 1 if falhas == len(ac["fila"]) else 0
    bi_app.servir(a.host, a.porta)


def cmd_app(cfg, a):
    from . import janela
    return janela.abrir(a.porta, navegador=a.navegador)


def cmd_referencias(cfg, a):
    from . import referencias
    if a.embutidas:
        referencias.usar_embutidas()
    if a.acao == "regionalizacao":
        if not a.arquivo:
            print("uso: tabsus referencias regionalizacao ARQUIVO.xlsx (botão 'Exportar Dados XLSX' do painel "
                  "Regionalização no SUS do Ministério da Saúde)")
            return 2
        print(f"{referencias.regionalizacao(a.arquivo)} municípios → ms_regionalizacao.csv (referências)")
        return 0
    if a.acao == "ivs":
        if not a.arquivo:
            print("uso: tabsus referencias ivs ARQUIVO (CSV ou XLSX baixado de ivs.ipea.gov.br)")
            return 2
        n = referencias.atlas_ipea(a.arquivo) if a.arquivo.lower().endswith(".zip") or "atlasivs" in a.arquivo.lower() \
            else referencias.ivs(a.arquivo)
        print(f"{n} municípios com IVS/IDHM importados → ipea_ivs.csv (referências)")
        return 0
    if a.acao == "cbo":
        if not a.arquivo:
            print("uso: tabsus referencias cbo ARQUIVO.zip (\"Estrutura CBO (CSV)\" em cbo.mte.gov.br, página Downloads)")
            return 2
        n = referencias.cbo(a.arquivo)
        print("estrutura da CBO importada → mte_cbo.csv:", ", ".join(f"{k} {v}" for k, v in n.items()))
        print("Para aplicar nas auxiliares: tabsus dominios --forcar")
        return 0
    if a.acao == "natureza":
        if not a.arquivo:
            print("uso: tabsus referencias natureza ARQUIVO (CSV ou XLSX da Tabela de Natureza Jurídica da CONCLA)")
            return 2
        print(f"{referencias.natureza_juridica(a.arquivo)} naturezas jurídicas → concla_natureza_juridica.csv")
        print("Para aplicar nas auxiliares: tabsus dominios --forcar")
        return 0
    r = referencias.atualizar(a.itens.split(",") if a.itens else None)
    print("atualizadas:", ", ".join(r["atualizadas"]) or "nenhuma")
    for k, e in r["erros"].items():
        print(f"  {k}: {e}")
    print("Para aplicar nas auxiliares: tabsus dominios --forcar")
    return 1 if r["erros"] else 0


def cmd_ocupacao(cfg, a):
    """Leitos do CNES (LT) e fato de ocupação de leitos (sih.ocupacao)."""
    from . import ocupacao
    from .armazem import Armazem
    arm = Armazem(cfg)
    arm.criar_controle()
    with arm.trava():
        res = ocupacao.atualizar(arm, cfg, leitos=not a.sem_leitos, forcar=a.forcar)
    print(json.dumps(res, indent=2, ensure_ascii=False, default=str))
    if not a.sem_catalogo and res.get("anos_refeitos"):
        from .automacao import _atualizar_catalogo_bi
        _atualizar_catalogo_bi()
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="tabsus", description="Importa o RD e o SP (SIH/SUS) e o PA (SIA/SUS) do DATASUS para o armazém Parquet")
    p.add_argument("-c", "--config", help="arquivo de configuração (padrão: config.toml na pasta de configuração do usuário ou $TABSUS_CONFIG)")
    p.add_argument("-v", "--verboso", action="store_true")
    sp = p.add_subparsers(dest="cmd", required=True)

    s = sp.add_parser("sync", help="sincronização completa: expurgo, auxiliares, novos, atualizados e removidos")
    s.add_argument("--ufs", help="restringe às UFs (ex.: AC,RR)")
    s.add_argument("--anos", help="restringe aos anos de competência (ex.: 2025,2026)")
    s.add_argument("--arquivos", help="restringe a arquivos (ex.: RDSP2501.dbc,RDRJ2501.dbc)")
    s.add_argument("--forcar", action="store_true", help="recarrega mesmo sem alteração na origem")
    s.add_argument("--dry-run", action="store_true", help="só mostra o plano")
    s.add_argument("--sem-auxiliares", action="store_true", help="não atualiza as tabelas auxiliares")
    s.add_argument("--origem", choices=["ftp", "diretorio"], help="sobrepõe origem.tipo desta execução")
    s.add_argument("--workers", type=int)
    s.add_argument("--tabelas", help="restringe às tabelas de dados (ex.: rd ou sp; padrão: todas)")
    s.add_argument("--apagar-origem", action="store_true",
                   help="origem diretório: apaga cada arquivo local logo após carregá-lo com sucesso")
    s.add_argument("--se-desatualizado", type=float, metavar="HORAS",
                   help="só sincroniza se a última sincronização concluída tiver mais de HORAS (usado pelo timer)")

    s = sp.add_parser("automatico", help="(timer) sincroniza e notifica o resultado na área de trabalho")
    s.add_argument("--intervalo", type=float, default=20, metavar="HORAS",
                   help="não faz nada se a última sincronização tiver menos de HORAS (padrão 20)")

    s = sp.add_parser("dominios", help="(re)constrói as tabelas auxiliares (domínios)")
    s.add_argument("--forcar", action="store_true", help="reconstrói mesmo sem mudanças")
    s.add_argument("--sem-rede", action="store_true",
                   help="não usa o FTP: pacotes e base do CNES já baixados (a próxima execução com rede completa)")

    sp.add_parser("status", help="situação da carga")

    s = sp.add_parser("sql", help="SQL à mão no DuckDB do armazém (sih.rd, sih.sp, sia.pa, sih_aux.*, sih_ctl.*)")
    s.add_argument("consulta", nargs="?", help="consulta; sem ela, lê de -f, da entrada padrão ou abre o modo interativo")
    s.add_argument("-f", "--arquivo", help="arquivo .sql")
    s.add_argument("--csv", help="grava o resultado neste arquivo CSV em vez de mostrar")
    s.add_argument("--linhas", type=int, default=40, help="máximo de linhas mostradas (padrão 40)")

    s = sp.add_parser("referencias", help="atualiza as referências oficiais (CID-10, SIGTAP, IBGE, Palmares) ou importa o IVS")
    s.add_argument("acao", nargs="?", default="atualizar", choices=["atualizar", "ivs", "regionalizacao", "cbo", "natureza"])
    s.add_argument("arquivo", nargs="?", help="ivs: CSV/XLSX do IPEA; regionalizacao: XLSX do painel do Ministério da Saúde; "
                        "cbo: ZIP da estrutura da CBO (MTE); natureza: tabela de natureza jurídica (CONCLA)")
    s.add_argument("--itens", help="só estas (cid10,sigtap,quilombolas,favelas,fronteira,palmares,amazonia,semiarido,metropolitanas,pantanal,indigenas)")
    s.add_argument("--embutidas", action="store_true",
                   help="grava na cópia que acompanha o código (referencias/), para publicar uma nova versão do programa")

    s = sp.add_parser("app", help="abre o Tabulador SUS em janela própria (ou no navegador, com --navegador)")
    s.add_argument("--navegador", action="store_true", help="abre no navegador padrão em vez da janela")
    s.add_argument("--porta", type=int, default=8050, help="porta do painel já em execução, se houver (padrão 8050)")

    s = sp.add_parser("web", help="interface de análise (BI) no navegador")
    s.add_argument("acao", nargs="?", default="servir", choices=["servir", "metadados", "assistente", "fichas"],
                   help="servir (padrão), metadados (redescobre variáveis e valida ligações), assistente (testa os modelos de IA) ou fichas (gera docs/fichas)")
    s.add_argument("--pasta", help="fichas: pasta de destino (padrão: docs/fichas do projeto)")
    s.add_argument("--host", default="0.0.0.0", help="endereço de escuta (padrão 0.0.0.0: rede local)")
    s.add_argument("--porta", type=int, default=8050)

    s = sp.add_parser("ocupacao", help="taxa de ocupação de leitos: leitos mensais do CNES (LT) e fato sih.ocupacao")
    s.add_argument("--sem-leitos", action="store_true", help="não consulta o FTP dos leitos do CNES")
    s.add_argument("--forcar", action="store_true", help="refaz todos os anos")
    s.add_argument("--sem-catalogo", action="store_true", help="não atualiza o catálogo do BI")

    a = p.parse_args(argv)
    cfg = cfgmod.carregar(a.config)
    if getattr(a, "origem", None):
        cfg["origem"]["tipo"] = a.origem
    _log(cfg, a.verboso)
    fn = {"sync": cmd_sync, "automatico": cmd_automatico, "dominios": cmd_dominios, "status": cmd_status,
          "sql": cmd_sql, "web": cmd_web, "app": cmd_app, "referencias": cmd_referencias,
          "ocupacao": cmd_ocupacao}[a.cmd]
    if a.cmd in ("sync", "automatico", "dominios", "ocupacao", "referencias") or \
            (a.cmd == "web" and a.acao == "metadados"):
        from .recursos import prioridade_baixa
        prioridade_baixa()   # cargas não disputam o computador com quem está usando
    try:
        return fn(cfg, a) or 0
    except EmExecucao as e:
        logging.getLogger("tabsus").warning(str(e))
        return 75
    except Exception as e:
        logging.getLogger("tabsus").exception("falha em %s", a.cmd)
        if sys.stderr is None and a.cmd == "app":   # sem console o erro sumiria: avisa numa caixa de diálogo
            _avisar_falha(e, cfg.trabalho / "log" / "tabsus.log")
            return 1
        raise


def _avisar_falha(e: Exception, arq_log) -> None:
    if sys.platform != "win32":
        return
    import ctypes
    texto = (f"O Tabulador SUS não conseguiu abrir.\n\n{type(e).__name__}: {e}\n\n"
             f"Os detalhes estão em:\n{arq_log}")
    ctypes.windll.user32.MessageBoxW(None, texto, "Tabulador SUS", 0x10)


if __name__ == "__main__":
    sys.exit(main())
