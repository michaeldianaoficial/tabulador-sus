# SPDX-License-Identifier: AGPL-3.0-or-later
"""Configuração (config.toml) com valores padrão."""
from __future__ import annotations

import copy
import datetime as dt
import json
import os
import sys
import tomllib
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent   # código (referências e conversor vêm junto)


def _pasta_sistema(tipo: str) -> Path:
    """Pasta padrão do sistema operacional para dados ou configuração do aplicativo."""
    casa = Path.home()
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA" if tipo == "dados" else "APPDATA") or casa / "AppData" / "Local"
        return Path(base) / "tabsus"
    if sys.platform == "darwin":
        return casa / "Library" / "Application Support" / "tabsus"
    var = "XDG_DATA_HOME" if tipo == "dados" else "XDG_CONFIG_HOME"
    padrao = casa / ".local" / "share" if tipo == "dados" else casa / ".config"
    return Path(os.environ.get(var) or padrao) / "tabsus"


# dados (armazém, temporários, logs, análises salvas): TABSUS_DADOS ou a pasta padrão do sistema
DADOS = Path(os.path.expanduser(os.environ.get("TABSUS_DADOS") or _pasta_sistema("dados")))
# configuração de cada máquina (config.toml): TABSUS_CONFIG_DIR ou a pasta padrão do sistema
DIR_CONFIG = Path(os.path.expanduser(os.environ.get("TABSUS_CONFIG_DIR") or _pasta_sistema("config")))

PADRAO = {
    "origem": {
        # "diretorio": lê de um espelho local do FTP (ex.: mantido pelo datasus-sync.py)
        # "ftp": baixa direto do FTP do DATASUS
        "tipo": "ftp",                  # pode ser trocado por execução: tabsus sync --origem diretorio
        "dados": "~/Datasus/SIH/Dados",
        "auxiliares": "~/Datasus/SIH",
    },
    "ftp": {
        "host": "ftp.datasus.gov.br",
        "dados": "/dissemin/publicos/SIHSUS/200801_/Dados",
        "auxiliar_dir": "/dissemin/publicos/SIHSUS/200801_/Auxiliar",
        "auxiliar_zip": "TAB_SIH.zip",
        "manter_cache": False,
        "tentativas": 4,
    },
    "carga": {
        "prefixo": "RD",
        "arquivo_def": "RD2008.DEF",
        "anos_anteriores": 10,           # janela: (ano atual - N) .. ano atual
        "workers": 0,                    # 0 = automático
        "remover_ausentes": True,        # remove do armazém arquivos que sumiram da origem (dentro da janela)
        "min_arquivos_listagem": 500,    # trava: não remove nada se a listagem vier menor que isso
        "codificacao_padrao": "cp850",
        "diretorio_trabalho": ".",     # relativo à pasta de dados
        "consultar_apis": True,         # completa nomes de CNES ausentes no DATASUS via API pública
    },
    "armazem": {
        "diretorio": "armazem",          # relativo à pasta de dados; fatos em Parquet e controle (SQLite)
        "nivel_zstd": 9,                 # 9: ~5% menor que o 3, leitura igual, gravação um pouco mais lenta
        "linhas_por_grupo": 122880,      # linhas por grupo do Parquet (unidade de leitura e de poda)
        "threads_por_worker": 1,         # threads do DuckDB em cada worker da carga
    },
    "tabela": {
        "schema_dados": "sih",          # esquema das views dos fatos no DuckDB do BI (sih.rd, sih.sp; o PA usa sia)
        "nome": "rd",
        "schema_auxiliar": "sih_aux",   # esquema das auxiliares no DuckDB do BI
        # campos texto AAAAMMDD convertidos para date
        "campos_data": ["dt_inter", "dt_saida"],
        # campos C que no DATASUS são códigos só com dígitos e largura fixa -> inteiros
        # (verificado em 134 mi de AIH 2016-2026). Ficam texto: CIDs e etnia (tem 'X265'...).
        "campos_numericos": [
            "ano_cmpt", "mes_cmpt", "n_aih", "ident", "cep", "munic_res", "sexo", "proc_solic", "proc_rea",
            "cobranca", "nat_jur", "gestao", "munic_mov", "cod_idade", "nacional", "car_int",
            "cnes", "complex", "financ", "faec_tp", "raca_cor", "fonte_orc",
            "espec",   # especialidade do leito: de volta em 2026-12-04 para a taxa de ocupação por modalidade
        ],
        # campos do DBF que NÃO são importados (sem uso analítico, ou sempre vazios/zerados na disseminação)
        "campos_excluidos": [
            "remessa", "sequencia", "homonimo", "nasc", "instru", "cbor", "cnaer", "vincprev", "num_filhos",
            "cgc_hosp", "cnpj_mant", "uf_zi", "natureza", "gestrisco", "ind_vdrl", "insc_pn",
            "contracep1", "contracep2", "marca_uti", "marca_uci", "us_tot", "regct",
            "gestor_cod", "gestor_tp", "gestor_cpf", "gestor_dt", "aud_just", "sis_just",
            # sempre vazios/zerados em 2016-2026
            "uti_mes_in", "uti_mes_an", "uti_mes_al", "uti_int_in", "uti_int_an", "uti_int_al",
            "val_sadt", "val_rn", "val_acomp", "val_ortp", "val_sangue", "val_sadtsr", "val_transp",
            "val_obsang", "val_ped1ac", "rubrica", "tot_pt_sp", "num_proc", "cpf_aut", "infehosp", "diag_secun",
            # removidos a pedido (sem uso nas análises): sequencial de longa permanência e tipos de diagnóstico secundário
            "seq_aih5", "tpdisec1", "tpdisec2", "tpdisec3", "tpdisec4", "tpdisec5", "tpdisec6", "tpdisec7", "tpdisec8", "tpdisec9",
        ],
        # ajustes de tipo por coluna (prevalecem sobre a regra por nº de dígitos)
        "tipos": {"proc_rea": "integer", "proc_solic": "integer"},   # SIGTAP: maior código 09xxxxxxxx cabe em int4
        # indicadores 0/1 -> boolean
        "campos_booleanos": ["morte"],
        # CID-10: "0000" (não preenchido) e códigos fora da forma da CID-10 (schema.CID10_FORMA) -> NULL
        "campos_cid": ["diag_princ", "cid_asso", "cid_morte", "cid_notif",
                       "diagsec1", "diagsec2", "diagsec3", "diagsec4", "diagsec5", "diagsec6", "diagsec7",
                       "diagsec8", "diagsec9"],
    },
    # Tabelas de dados sincronizadas, na ordem. Cada conjunto sobrepõe carga.prefixo/arquivo_def,
    # [tabela] acima (que vale como padrão = RD).
    "sincronizar": ["rd", "sp", "pa"],
    "conjuntos": {
        "rd": {"prefixo": "RD", "arquivo_def": "RD2008.DEF", "tabela": {}},
        "sp": {
            "prefixo": "SP", "arquivo_def": "SP2008.DEF",
            "tabela": {
                "nome": "sp",
                # só estes campos do DBF são importados; os demais repetem o RD (junção por
                # ano_arquivo, uf_arquivo, n_aih, dt_saida) ou são sempre vazios
                "campos_incluidos": ["sp_naih", "sp_dtsaida", "sp_atoprof", "in_tp_val", "sp_qtd_ato",
                                     "sp_qt_proc", "sp_valato", "sp_financ", "sp_co_faec", "sp_pf_cbo"],
                "campos_excluidos": [],
                "renomear": {"sp_naih": "n_aih", "sp_dtsaida": "dt_saida", "sp_valato": "sp_valato_cent"},
                "campos_data": ["dt_saida"],
                "campos_numericos": ["n_aih", "sp_atoprof", "in_tp_val", "sp_financ", "sp_co_faec"],
                "tipos": {"sp_atoprof": "integer", "sp_valato_cent": "integer", "in_tp_val": "smallint"},
                "campos_booleanos": [],
                "campos_cid": [],
                # valor com 2 decimais guardado em centavos (int4, 4 bytes); sp_valato é coluna virtual
                "campos_centavos": ["sp_valato_cent"],
                # vazio -> 0 (evita o bitmap de nulos, que aumentaria cada linha em 8 bytes)
                "campos_nulo_zero": ["sp_co_faec"],
            },
        },
        # SIASUS, produção ambulatorial (BPA-C, BPA-I, APAC, RAAS). Arquivos grandes vêm em partes
        # (PASP2501a.dbc, PASP2501b.dbc...); cada parte vira um Parquet.
        "pa": {
            "prefixo": "PA", "arquivo_def": "Producao_Ambulatorial.DEF",
            "ftp": {"dados": "/dissemin/publicos/SIASUS/200801_/Dados",
                    "auxiliar_dir": "/dissemin/publicos/SIASUS/200801_/Auxiliar", "auxiliar_zip": "TAB_SIA.zip"},
            "tabela": {
                "schema_dados": "sia", "nome": "pa", "schema_auxiliar": "sih_aux",   # domínios compartilhados com o SIH
                # 36 dos 62 campos, escolhidos pelo usuário em 2026-11-27; pa_condic retirado em 2026-12-07 (fora: documentos e
                # identificadores de pessoas, atributos do procedimento, controle interno do SIA)
                "campos_incluidos": [
                    "pa_coduni", "pa_ufmun", "pa_nat_jur",
                    "pa_mvm", "pa_cmp", "pa_proc_id", "pa_tpfin", "pa_subfin", "pa_fntorc", "pa_nivcpl",
                    "pa_docorig", "pa_autoriz", "pa_catend", "pa_cbocod",
                    "pa_motsai", "pa_obito", "pa_encerr", "pa_perman", "pa_alta", "pa_transf",
                    "pa_cidpri", "pa_cidsec", "pa_cidcas",
                    "pa_idade", "pa_sexo", "pa_racacor", "pa_etnia", "pa_munpcn", "pa_ufdif", "pa_mndif",
                    "pa_qtdpro", "pa_qtdapr", "pa_valpro", "pa_valapr", "pa_vl_cf", "pa_vl_cl",
                ],
                "campos_excluidos": [],
                "renomear": {"pa_valpro": "pa_valpro_cent", "pa_valapr": "pa_valapr_cent",
                             "pa_vl_cf": "pa_vl_cf_cent", "pa_vl_cl": "pa_vl_cl_cent"},
                "campos_data": [],
                # códigos só com dígitos -> inteiros (CBO, sexo, instrumento, gestão e etnia têm letras)
                "campos_numericos": ["pa_coduni", "pa_ufmun", "pa_nat_jur", "pa_mvm", "pa_cmp", "pa_proc_id",
                                     "pa_tpfin", "pa_subfin", "pa_fntorc", "pa_nivcpl", "pa_autoriz", "pa_catend",
                                     "pa_motsai", "pa_idade", "pa_racacor", "pa_munpcn", "pa_ufdif", "pa_mndif"],
                "tipos": {"pa_proc_id": "integer", "pa_valpro_cent": "bigint", "pa_valapr_cent": "bigint",
                          "pa_vl_cf_cent": "bigint", "pa_vl_cl_cent": "bigint"},
                "campos_booleanos": ["pa_obito", "pa_encerr", "pa_perman", "pa_alta", "pa_transf"],
                "campos_cid": ["pa_cidpri", "pa_cidsec", "pa_cidcas"],
                "campos_centavos": ["pa_valpro_cent", "pa_valapr_cent", "pa_vl_cf_cent", "pa_vl_cl_cent"],
                "campos_nulo_zero": [],
            },
        },
    },
}


def _merge(a: dict, b: dict) -> dict:
    out = copy.deepcopy(a)
    for k, v in b.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


class Config(dict):
    # Período e UFs: escolhidos por conjunto na interface (preferencias.json, seção "selecao"). Sem escolha
    # gravada, vale a janela antiga: ano atual e os `anos_anteriores` anteriores, todas as UFs.
    def _selecao(self) -> dict | None:
        sel = self.get("selecao") or {}
        nome = self.get("conjunto")
        if nome:
            return sel.get(nome)
        ativos = [v for v in sel.values() if v.get("ativo")]
        if not ativos:
            return None
        return {"ano_inicial": min(int(v["ano_inicial"]) for v in ativos),
                "ano_final": None if any(not v.get("ano_final") for v in ativos)
                else max(int(v["ano_final"]) for v in ativos)}

    @property
    def ano_minimo(self) -> int:
        s = self._selecao()
        if s and s.get("ano_inicial"):
            return int(s["ano_inicial"])
        return dt.date.today().year - int(self["carga"]["anos_anteriores"])

    @property
    def ano_maximo(self) -> int:
        s = self._selecao()
        return min(int(s["ano_final"]), dt.date.today().year) if s and s.get("ano_final") else dt.date.today().year

    @property
    def ufs_selecionadas(self) -> list[str] | None:
        """UFs escolhidas para este conjunto (None = todas)."""
        s = self._selecao()
        return [u.upper() for u in s["ufs"]] if s and s.get("ufs") else None

    @property
    def trabalho(self) -> Path:
        p = Path(os.path.expanduser(self["carga"]["diretorio_trabalho"]))
        return p if p.is_absolute() else DADOS / p

    def caminho(self, secao: str, chave: str) -> Path:
        return Path(os.path.expanduser(self[secao][chave]))

    @property
    def tabela_dados(self) -> str:
        t = self["tabela"]
        return f'{t["schema_dados"]}.{t["nome"]}'

    @property
    def conjuntos(self) -> list[str]:
        """Tabelas de dados a sincronizar: as marcadas na interface; sem escolha gravada, `sincronizar`."""
        sel = self.get("selecao")
        nomes = [n for n, v in sel.items() if v.get("ativo")] if sel else self.get("sincronizar", ["rd"])
        ordem = list(self.get("conjuntos", {}))
        return sorted((c for c in nomes if c in self.get("conjuntos", {})), key=ordem.index)

    def conjunto(self, nome: str) -> "Config":
        """Configuração efetiva de uma tabela de dados (rd, sp...)."""
        c = self["conjuntos"][nome]
        base = {k: v for k, v in self.items() if k not in ("conjuntos",)}
        out = Config(_merge(base, {"tabela": c.get("tabela", {}), "ftp": c.get("ftp", {}),
                                   "carga": {"prefixo": c["prefixo"],
                                             "arquivo_def": c.get("arquivo_def", self["carga"]["arquivo_def"])}}))
        out["conjunto"] = nome
        out["conjuntos"] = self["conjuntos"]
        return out

    @property
    def workers(self) -> int:
        """Arquivos convertidos ao mesmo tempo: `carga.workers` (> 0) ou o do perfil de uso da máquina."""
        w = int(self["carga"]["workers"])
        if w > 0:
            return w
        from .recursos import efetivo
        return efetivo({"recursos": self.get("recursos") or {}})["workers"]


# ajustes locais desta máquina (valem sobre o config.toml, que pode estar numa pasta sincronizada)
ARQ_MAQUINA = Path(os.environ.get("TABSUS_MAQUINA", DIR_CONFIG / "maquina.toml"))


# escolhas feitas na interface (conjuntos e períodos de dados, perfil da máquina): JSON gravado pelo painel
ARQ_PREFERENCIAS = Path(os.environ.get("TABSUS_PREFERENCIAS", DIR_CONFIG / "preferencias.json"))


def preferencias() -> dict:
    try:
        return json.loads(ARQ_PREFERENCIAS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def salvar_preferencias(prefs: dict) -> None:
    ARQ_PREFERENCIAS.parent.mkdir(parents=True, exist_ok=True)
    tmp = ARQ_PREFERENCIAS.with_suffix(".tmp")
    tmp.write_text(json.dumps(prefs, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, ARQ_PREFERENCIAS)


def carregar(caminho: str | Path | None = None) -> Config:
    caminho = Path(caminho) if caminho else Path(os.environ.get("TABSUS_CONFIG", DIR_CONFIG / "config.toml"))
    dados = {}
    if caminho.exists():
        with open(caminho, "rb") as f:
            dados = tomllib.load(f)
    if ARQ_MAQUINA.exists():   # vale sobre o config.toml
        with open(ARQ_MAQUINA, "rb") as f:
            dados = _merge(dados, tomllib.load(f))
    cfg = Config(_merge(PADRAO, dados))
    prefs = preferencias()
    for k in ("selecao", "recursos"):
        if prefs.get(k):
            cfg[k] = prefs[k]
    return cfg

