# SPDX-License-Identifier: AGPL-3.0-or-later
"""Procura palavras cortadas ou abreviadas nas tabelas auxiliares (regra: tudo por extenso).

Uso: python tests/validar_textos.py   — lista as sobras; sai com 1 se houver alguma.
Siglas consagradas e nomes científicos/próprios ("St. Louis", "M.A.P.A") são aceitos (EXCECOES).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tabsus import config  # noqa: E402
from tabsus.armazem import Armazem  # noqa: E402

PADRAO = re.compile(r"(\b(p|c|s|q|ñ)/|\b(Outr|outr|doenc|transt|neopl|malig|NCOP|NE|cerebr|hemorrag|Achad|exam|ocorr|prest|cuid|"
                    r"Afecç|comprom|Malf|deformid|enven|sist|tec|hemat|imunitár|laborat|clín|Sint|órg|cél|acomp|Univ|Fed|Feder|"
                    r"Cirg|Eletiv|MOD|FINANC|assoc|Territ|Terr|Indíg|ident|excl|aromát|medic)\b\.?)|\b[^\W\d_]{2,5}\.(\s|,|\))")
EXCECOES = {"Encefalite de St. Louis", "Encefalite de St. Louis (CID-10)", "MONITORIZACAO AMBULATORIAL DE PRESSAO ARTERIAL (M.A.P.A)",
            "ONASEMNOGENO ABEPARVOVEQUE SOLUÇÃO INJETÁVEL 2,0 × 10¹³ VG/ML. (POR FRASCO DE 5,5 ML)"}   # unidade de medida
IGNORAR_COLUNAS = {"codigo", "codigo_formatado", "fonte_nome", "fonte_descricao", "uf_sigla", "codigo_concla", "ucum",
                   "classificacao_dupla", "grupo_codigo", "familia_codigo", "ivs_origem"}
IGNORAR_TABELA_COLUNA: set[tuple[str, str]] = set()
# nomes do cadastro do CNES (por extenso em tabsus/expansoes.py, estabelecimento()): "NE" neles é parte do nome
# ou Nordeste ("ALBUQUERQUE NE", "DASA NTO NE"), nunca "não especificado"
NOMES_CNES = {("cnes_estabelecimentos", "nome"), ("cnes_estabelecimentos", "no_razao_social"),
              ("cnes_estabelecimentos", "no_mantenedora"), ("cnes_estabelecimentos", "responsavel")}
# abreviações de leitura ambígua no cadastro do CNES: ficam como o estabelecimento registrou
EXCECOES |= {"POLO DA ACADEMIA DE SAUDE MOD A ACADEMIA B A VILODRES", "C DE S FLORESTAL MOD DA VILA CEU DO MAPIA",
             "PSF MOD MED FAMILIA SEBASTIAO D FREITAS"}


def main() -> int:
    arm = Armazem(config.carregar())
    dic = json.loads(arm.arquivo_dicionario.read_text(encoding="utf-8"))["relacoes"]
    duck = duckdb.connect()
    sobras = 0
    for q, r in sorted(dic.items()):
        if r["tipo"] != "tabela":   # as views são cópias da tabela de origem
            continue
        tab = q.split(".", 1)[1]
        pq = str(arm.dir_auxiliares / f"{tab}.parquet")
        for col, info in r["colunas"].items():
            if col in IGNORAR_COLUNAS or (tab, col) in IGNORAR_TABELA_COLUNA or info["tipo"] not in ("text", "character"):
                continue
            todos = duck.execute(f'SELECT DISTINCT "{col}" FROM read_parquet(?) WHERE "{col}" IS NOT NULL', [pq]).fetchall()
            # ponto final de frase (comum nos nomes do SIGTAP) não é abreviação
            limpa = (lambda v: re.sub(r"\bNE\b", "", v)) if (tab, col) in NOMES_CNES else (lambda v: v)
            valores = [v for (v,) in todos if PADRAO.search(limpa(v).rstrip(".")) and v not in EXCECOES]
            if valores:
                sobras += len(valores)
                print(f"{tab}.{col}: {len(valores)}")
                for v in valores[:8]:
                    print("   ", v)
    print("sem abreviações" if not sobras else f"{sobras} texto(s) a revisar")
    return 1 if sobras else 0


if __name__ == "__main__":
    sys.exit(main())
