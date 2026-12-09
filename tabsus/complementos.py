# SPDX-License-Identifier: AGPL-3.0-or-later
"""Complementos de fontes externas para códigos que os arquivos do DATASUS não descrevem.

* CID-10: códigos incluídos pela OMS depois da tabela CID10.DBF do TAB_SIH (descrições
  curadas abaixo, com a fonte). Só são usadas quando o DATASUS não traz descrição.
* CNES sem nome: consulta a API de dados abertos do Ministério da Saúde
  (apidadosabertos.saude.gov.br); o resultado fica na tabela consulta_externa do controle.sqlite
  (cache permanente — cada código é consultado uma única vez; não encontrados são reconsultados após
  `DIAS_RECONSULTA`; ver auxiliares._cache_cnes). A consulta de CNPJ (BrasilAPI/minhareceita) continua
  disponível em _consultar_cnpj, mas não é usada: as colunas de CNPJ do RD não são importadas.
  Os nomes do DATASUS têm prioridade; a coluna fonte_nome indica a origem de cada nome.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

DIAS_RECONSULTA = 90
USER_AGENT = "tabsus/1.0 (dados abertos SIH-SUS)"

_OMS = "OMS - atualizações da CID-10"
CID10 = {
    # código: (descrição, fonte)
    "A97": ("Dengue", f"{_OMS} (2019; substitui A90/A91)"),
    "C823": ("Linfoma folicular grau IIIa", f"{_OMS} (2010)"),
    "C824": ("Linfoma folicular grau IIIb", f"{_OMS} (2010)"),
    "C825": ("Linfoma difuso de centro folicular", f"{_OMS} (2010)"),
    "C826": ("Linfoma cutâneo de centro folicular", f"{_OMS} (2010)"),
    "N181": ("Doença renal crônica, estádio 1", f"{_OMS} (2007); PCDT DRC - Ministério da Saúde"),
    "N182": ("Doença renal crônica, estádio 2", f"{_OMS} (2007); PCDT DRC - Ministério da Saúde"),
    "N183": ("Doença renal crônica, estádio 3", f"{_OMS} (2007); PCDT DRC - Ministério da Saúde"),
    "N184": ("Doença renal crônica, estádio 4", f"{_OMS} (2007); PCDT DRC - Ministério da Saúde"),
    "N185": ("Doença renal crônica, estádio 5", f"{_OMS} (2007); PCDT DRC - Ministério da Saúde"),
    "P354": ("Síndrome congênita associada à infecção pelo vírus Zika", _OMS),
    "U04": ("Síndrome respiratória aguda grave [SARS]", f"{_OMS} (2003)"),
    "U07": ("Uso emergencial de U07", f"{_OMS} (2019)"),
    "U070": ("Doença relacionada ao uso de cigarro eletrônico", f"{_OMS} (2019)"),
    "U071": ("COVID-19, vírus identificado", f"{_OMS} (2020); Notas técnicas MS"),
    "U072": ("COVID-19, vírus não identificado", f"{_OMS} (2020); Notas técnicas MS"),
    "U09": ("Condição de saúde posterior à COVID-19", f"{_OMS} (2020); Notas técnicas MS"),
    "U099": ("Condição de saúde posterior à COVID-19, não especificada", f"{_OMS} (2020); Notas técnicas MS"),
    "U10": ("Síndrome inflamatória multissistêmica associada à COVID-19", f"{_OMS} (2020); Notas técnicas MS"),
    "U109": ("Síndrome inflamatória multissistêmica associada à COVID-19, não especificada",
             f"{_OMS} (2020); Notas técnicas MS"),
    "U80": ("Agente resistente à penicilina e antibióticos relacionados", f"{_OMS} (2003)"),
    "U81": ("Agente resistente à vancomicina e antibióticos relacionados", f"{_OMS} (2003)"),
    "U89": ("Agente resistente a outros antibióticos e a antibióticos não especificados", f"{_OMS} (2003)"),
    "W46": ("Contato com agulha hipodérmica", f"{_OMS} (2006)"),
}


def cnpj_valido(n: int) -> bool:
    d = f"{n:014d}"
    if len(d) != 14 or d == d[0] * 14:
        return False
    for tam in (12, 13):
        pesos = list(range(tam - 7, 1, -1)) + list(range(9, 1, -1))
        s = sum(int(a) * p for a, p in zip(d[:tam], pesos))
        dv = 0 if s % 11 < 2 else 11 - s % 11
        if dv != int(d[tam]):
            return False
    return True


def _get(url: str, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def _consultar_cnpj(n: int):
    """-> (encontrado, campos, fonte, resposta) ou None se as APIs falharam (tentar outro dia)."""
    d = f"{n:014d}"
    for fonte, url in (("Receita Federal (BrasilAPI)", f"https://brasilapi.com.br/api/cnpj/v1/{d}"),
                       ("Receita Federal (minhareceita.org)", f"https://minhareceita.org/{d}")):
        for tentativa in range(3):
            try:
                j = _get(url)
                campos = (j.get("razao_social"), j.get("nome_fantasia") or None, j.get("uf"), j.get("municipio"),
                          j.get("descricao_situacao_cadastral"), j.get("cnae_fiscal_descricao"))
                j.pop("qsa", None)  # dados de sócios (pessoas físicas) não são necessários
                return True, campos, fonte, j
            except urllib.error.HTTPError as e:
                if e.code in (400, 404):
                    return False, (None,) * 6, fonte, None
                if e.code == 429:
                    time.sleep(5 * (tentativa + 1))
                    continue
                break
            except Exception:  # noqa: BLE001 - rede/timeout: tenta de novo e depois a outra API
                time.sleep(2)
    return None


def _consultar_cnes(n: int):
    fonte = "CNES (apidadosabertos.saude.gov.br)"
    for _ in range(3):
        try:
            j = _get(f"https://apidadosabertos.saude.gov.br/cnes/estabelecimentos/{n:07d}")
            if not j.get("codigo_cnes"):
                return False, (None,) * 6, fonte, None
            return True, (j.get("nome_razao_social"), j.get("nome_fantasia"), None, None, None, None), fonte, j
        except urllib.error.HTTPError as e:
            if e.code in (400, 404):
                return False, (None,) * 6, fonte, None
            time.sleep(3)
        except Exception:  # noqa: BLE001
            time.sleep(3)
    return None
