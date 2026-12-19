# SPDX-License-Identifier: AGPL-3.0-or-later
"""Execução automática (timer): sincroniza o armazém em arquivos (Parquet + controle em SQLite,
auxiliares incluídas), regera o catálogo do BI e mostra o resultado numa notificação."""
from __future__ import annotations

import logging
import shutil
import subprocess
import time

from . import ingestao
from .armazem import EmExecucao
from .config import DADOS, Config

log = logging.getLogger("tabsus")

MARCA = DADOS / "ultima_sincronizacao"
APP = "Tabulador SUS"


# ------------------------------------------------------------------ notificação

def notificar(titulo: str, corpo: str, urgencia: str = "normal") -> None:
    if not shutil.which("notify-send"):
        log.warning("notify-send indisponível; notificação não exibida: %s", titulo)
        return
    try:
        p = subprocess.run(["notify-send", "-a", APP, "-i", "drive-harddisk", "-u", urgencia, titulo, corpo],
                           capture_output=True, text=True, check=False, timeout=30)
    except (subprocess.TimeoutExpired, OSError) as e:
        log.warning("falha ao notificar: %s", e)
        return
    if p.returncode != 0:
        log.warning("falha ao notificar: %s", p.stderr.strip())


def _milhar(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def _comp(c: str) -> str:
    a, m = c.split("-")
    return f"{m}/{a}"


ROTULOS = {"rd": ("RD (internações)", "AIH"), "sp": ("SP (itens das AIH)", "itens"),
           "aps": ("Atenção Primária (SIAPS)", "arquivos")}


def _intervalo(f: dict, unidade: str) -> str:
    de, ate = _comp(f["de"]), _comp(f["ate"])
    comp = de if de == ate else f"{de} a {ate}"
    ufs = f["ufs"]
    ufs_txt = f"{len(ufs)} UFs" if len(ufs) > 6 else ", ".join(ufs)
    return f"{comp} — {f['arquivos']} arquivo(s) ({ufs_txt}), {_milhar(f['linhas'])} {unidade}"


def _texto_tabela(res: dict, unidade: str) -> list[str]:
    comp = res.get("competencias") or {}
    linhas = []
    if res.get("baixados"):   # Atenção Primária (repositório de dados)
        linhas.append(f"  Baixados: {res['baixados']} arquivo(s), {res.get('bytes', 0) / 2**20:.0f} MB".replace(".", ","))
    if res.get("removidos"):
        linhas.append(f"  Eliminados: {res['removidos']} arquivo(s)")
    for chave, rotulo in (("incluidas", "Incluídas"), ("atualizadas", "Atualizadas"), ("removidas", "Eliminadas")):
        if comp.get(chave):
            linhas.append(f"  {rotulo}: {_intervalo(comp[chave], unidade)}")
    ex = res.get("expurgo") or {}
    exp = ex.get("pastas_removidas") or []
    if exp:
        anos = sorted(int(e["pasta"].rsplit("=", 1)[-1]) for e in exp)
        n = sum(e["linhas"] for e in exp)
        linhas.append(f"  Eliminadas (fora da janela): {anos[0]}"
                      + (f" a {anos[-1]}" if anos[-1] != anos[0] else "") + f" — {_milhar(n)} {unidade}")
    sem = (res.get("arquivos") or {}).get("sem_alteracao")
    if sem:
        linhas.append(f"  {sem} arquivo(s) republicado(s) sem mudança de conteúdo")
    return linhas


def texto_resultado(res: dict) -> str:
    tabelas = res.get("tabelas") or {"rd": res}
    linhas = []
    for nome, r in tabelas.items():
        rot, unidade = ROTULOS.get(nome, (nome.upper(), "linhas"))
        t = _texto_tabela(r, unidade)
        if t:
            linhas += [f"<b>{rot}</b>"] + t
    if not linhas:
        linhas.append("Nenhuma novidade no DATASUS.")
    if res.get("erros"):
        linhas.append(f"<b>Erros em {len(res['erros'])} arquivo(s)</b>: "
                      + ", ".join(e["arquivo"] for e in res["erros"][:5]) + " (veja tabsus status)")
    return "\n".join(linhas)


# ------------------------------------------------------------------ fluxo

def _atualizar_catalogo_bi() -> None:
    """Regera o catálogo do BI (variáveis, contagens, ligações validadas); o servidor web recarrega sozinho."""
    try:
        from .bi import conexao, metadados
        from .bi.armazenamento import Armazenamento
        metadados.construir(conexao.carregar_config(), Armazenamento().classes())
    except Exception as e:  # noqa: BLE001 - o BI é opcional; não falha a sincronização
        log.warning("catálogo do BI não atualizado: %s", e)


def recente(horas: float) -> bool:
    try:
        return time.time() - MARCA.stat().st_mtime < horas * 3600
    except OSError:
        return False


def marcar() -> None:
    MARCA.parent.mkdir(parents=True, exist_ok=True)
    MARCA.touch()


def executar(cfg: Config, intervalo_horas: float = 20) -> int:
    from .selecao import garantir
    garantir()   # primeira execução: escolha de dados gravada (a de uma instalação anterior, se houver)
    if recente(intervalo_horas):
        log.info("última sincronização tem menos de %s h (%s); nada a fazer", intervalo_horas, MARCA)
        return 0
    notificar("Tabulador SUS", "Sincronizando o RD e o SP (SIH/SUS) com o DATASUS…", urgencia="low")
    t0 = time.time()
    codigo = 0
    try:
        res = ingestao.sincronizar(cfg, comando="sync")
        marcar()
        _atualizar_catalogo_bi()
        try:   # referências oficiais (IBGE, CID-10...): a cada 30 dias, com aviso do que mudou
            from . import avisos
            avisos.atualizar_referencias_periodico()
        except Exception as e:  # noqa: BLE001 - não impede o resto
            log.warning("referências: verificação periódica falhou: %s", e)
        titulo = "Tabulador SUS: sincronização concluída" + (" com erros" if res.get("erros") else "")
        corpo = texto_resultado(res)
        codigo = 1 if res.get("erros") else 0
    except EmExecucao as e:
        log.warning("%s", e)
        titulo, corpo, codigo = "Tabulador SUS: sincronização não realizada", str(e), 75
    except Exception as e:  # noqa: BLE001
        log.exception("falha na sincronização")
        titulo, corpo, codigo = "Tabulador SUS: falha na sincronização", f"{type(e).__name__}: {e}", 1
    minutos = (time.time() - t0) / 60
    corpo += f"\n\nDuração: {minutos:.0f} min." if minutos >= 1 else f"\n\nDuração: {time.time() - t0:.0f} s."
    notificar(titulo, corpo, urgencia="critical" if codigo else "normal")
    return codigo
