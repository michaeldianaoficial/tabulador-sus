# SPDX-License-Identifier: AGPL-3.0-or-later
"""Avisos de atualização para quem usa o painel: Tabela SUS (SIGTAP) com competência nova, pacotes de tabelas
auxiliares do DATASUS alterados, base do CNES nova, referências oficiais atualizadas ou que precisam ser
conferidas à mão (as que não têm download automático: CBO do MTE, natureza jurídica da CONCLA, IVS do IPEA,
regionalização). Ficam em <dados>/avisos.json (os mais recentes primeiro) e aparecem no menu ⋯ › Avisos."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
from pathlib import Path

from .config import DADOS

log = logging.getLogger("tabsus")
ARQ = DADOS / "avisos.json"
MAXIMO = 200
# referências importadas de arquivo (sem download automático): conferir versão nova depois deste prazo
MANUAIS = {
    "mte_cbo": ("Estrutura da CBO (MTE)", "https://cbo.mte.gov.br — Downloads › Estrutura CBO (CSV)",
                "tabsus referencias cbo ARQUIVO.zip", 365),
    "concla_natureza_juridica": ("Tabela de Natureza Jurídica (CONCLA/IBGE)",
                                 "https://concla.ibge.gov.br — Natureza Jurídica › Estrutura detalhada",
                                 "tabsus referencias natureza ARQUIVO", 365),
    "ipea_ivs": ("Índice de Vulnerabilidade Social (IPEA)", "https://ivs.ipea.gov.br", "tabsus referencias ivs ARQUIVO", 730),
    "ms_regionalizacao": ("Regiões e macrorregiões de saúde (Ministério da Saúde)",
                       "painel de regionalização do Ministério da Saúde", "tabsus referencias regionalizacao ARQUIVO", 180),
}
# referências baixadas de fontes oficiais por `tabsus referencias atualizar` (repetido a cada INTERVALO_DIAS)
INTERVALO_DIAS = 30


def _ler() -> list[dict]:
    try:
        return json.loads(ARQ.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _gravar(lista: list[dict]) -> None:
    ARQ.parent.mkdir(parents=True, exist_ok=True)
    tmp = ARQ.with_suffix(".tmp")
    tmp.write_text(json.dumps(lista[:MAXIMO], ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(ARQ)


def registrar(tipo: str, titulo: str, detalhe: str = "", chave: str | None = None) -> None:
    """Novo aviso (o mesmo `chave` não se repete enquanto não for lido)."""
    lista = _ler()
    chave = chave or hashlib.sha1(f"{tipo}|{titulo}|{detalhe}".encode()).hexdigest()[:12]
    if any(a["chave"] == chave and not a.get("lido") for a in lista):
        return
    lista.insert(0, {"chave": chave, "tipo": tipo, "titulo": titulo, "detalhe": detalhe,
                     "em": dt.datetime.now().astimezone().isoformat(timespec="seconds"), "lido": False})
    _gravar(lista)
    log.info("aviso: %s — %s", titulo, detalhe)


def listar() -> dict:
    lista = _ler()
    return {"avisos": lista, "nao_lidos": sum(1 for a in lista if not a.get("lido"))}


def marcar_lidos() -> None:
    lista = _ler()
    for a in lista:
        a["lido"] = True
    _gravar(lista)


# ------------------------------------------------------------------ verificações


def mudancas_auxiliares(anterior: str | None, nova: str) -> list[str]:
    """Motivos de uma reconstrução das auxiliares, comparando as assinaturas (pacotes|sigtap|versão|cnes)."""
    if not anterior:
        return []
    def partes(a: str) -> dict:
        p = a.split("|")
        out = {"pacotes": p[0]}
        for x in (y for y in p[1:] if y != "sem_rede"):
            k, _, v = x.partition(":")
            out[k if v else "versao"] = v or k
        return out
    a, n = partes(anterior), partes(nova)
    motivos = []
    if a.get("pacotes") != n.get("pacotes"):
        motivos.append("o DATASUS publicou um pacote novo de tabelas auxiliares (TAB_SIH ou TAB_SIA)")
    if a.get("sigtap") != n.get("sigtap") and n.get("sigtap"):
        c = n["sigtap"]
        motivos.append(f"Tabela SUS (SIGTAP) da competência {c[4:]}/{c[:4]}")
    if a.get("cnes") != n.get("cnes") and n.get("cnes") not in (None, "None"):
        c = n["cnes"]
        motivos.append(f"base completa do CNES de {c[4:6]}/{c[:4]}" if len(c) >= 6 else "base completa do CNES nova")
    if a.get("versao") != n.get("versao"):
        motivos.append("nova versão do programa (regras das tabelas auxiliares)")
    return motivos


def verificar_manuais(fontes: dict, hoje: dt.date | None = None) -> None:
    """Referências importadas de arquivo: avisa quando passaram do prazo (ou nunca foram importadas)."""
    hoje = hoje or dt.date.today()
    for nome, (titulo, onde, comando, dias) in MANUAIS.items():
        f = fontes.get(nome)
        if f is None:
            if nome in ("mte_cbo", "concla_natureza_juridica"):
                registrar("referencia", f"{titulo}: não importada",
                          f"Sem ela, os nomes usam as tabelas do DATASUS. Baixe em {onde} e rode: {comando}",
                          chave=f"manual:{nome}:ausente")
            continue
        try:
            obtido = dt.date.fromisoformat(f["obtido_em"])
        except (KeyError, ValueError):
            continue
        if (hoje - obtido).days > dias:
            registrar("referencia", f"{titulo}: confira se há versão nova",
                      f"Importada em {obtido:%d/%m/%Y}. Baixe em {onde} e rode: {comando}",
                      chave=f"manual:{nome}:{hoje:%Y-%m}")


def _hash_csv(pasta: Path) -> dict[str, str]:
    return {p.stem: hashlib.sha1(p.read_bytes()).hexdigest() for p in pasta.glob("*.csv")} if pasta.is_dir() else {}


def atualizar_referencias_periodico() -> dict | None:
    """Baixa as referências oficiais a cada INTERVALO_DIAS e avisa o que mudou (chamado pela carga diária)."""
    from . import referencias
    marca = DADOS / "referencias" / ".ultima_verificacao"
    try:
        ult = dt.date.fromisoformat(marca.read_text(encoding="utf-8").strip())
        if (dt.date.today() - ult).days < INTERVALO_DIAS:
            verificar_manuais(referencias.fontes())
            return None
    except (OSError, ValueError):
        pass
    antes = _hash_csv(referencias.ATUALIZADAS)
    itens = [k for k in ("cid10", "quilombolas", "favelas", "fronteira", "palmares", "amazonia", "semiarido",
                         "metropolitanas", "pantanal", "indigenas")]   # SIGTAP: incremental na carga diária (auxiliares)
    res = referencias.atualizar(itens)
    depois = _hash_csv(referencias.ATUALIZADAS)
    mudaram = sorted(k for k, h in depois.items() if antes.get(k) and antes[k] != h)
    novas = sorted(k for k in depois if k not in antes) if antes else []   # 1ª vez: tudo é novo, sem aviso
    if mudaram or novas:
        registrar("referencia", "Referências oficiais atualizadas",
                  "Mudaram: " + ", ".join(mudaram + novas) + ". As tabelas auxiliares são refeitas na próxima carga.")
    if res.get("erros"):
        registrar("erro", "Referências oficiais: falha ao baixar", "; ".join(f"{k}: {v}" for k, v in res["erros"].items()))
    marca.parent.mkdir(parents=True, exist_ok=True)
    marca.write_text(dt.date.today().isoformat(), encoding="utf-8")
    verificar_manuais(referencias.fontes())
    return {"mudaram": mudaram + novas, **res}
