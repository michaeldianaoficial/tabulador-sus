# SPDX-License-Identifier: AGPL-3.0-or-later
"""Validação do motor do BI contra SQL escrito à mão (Etapa 6).

Cada caso monta uma especificação como a interface faria, executa pelo motor (DuckDB sobre os
Parquet do armazém) e compara TODAS as células (detalhe e totais de linha, coluna e geral) com
uma consulta independente escrita à mão (SQL padrão, sem passar pelo motor). Em 2026-11-27, antes
da migração, as mesmas referências foram conferidas contra a base anterior: 19/19 iguais.

Uso: python tests/validar_bi.py [-v]
"""
from __future__ import annotations

import sys
import time
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tabsus.bi import conexao, metadados, motor  # noqa: E402

R = "sih.rd:"
S = "sih.sp:"
RECORTE_RD = [{"var": R + "ano_arquivo", "op": "entre", "valores": [2024, 2025]}, {"var": R + "uf_arquivo", "op": "em", "valores": ["AC", "RR"]}]
RECORTE_SP = [{"var": S + "ano_arquivo", "op": "entre", "valores": [2025, 2025]}, {"var": S + "uf_arquivo", "op": "em", "valores": ["RR"]}]
# Referências: o recorte vai numa subconsulta (lê só as partições do recorte).
RD = "(SELECT * FROM sih.rd WHERE ano_arquivo BETWEEN 2024 AND 2025 AND uf_arquivo IN ('AC','RR')) r"
RD_RR = "(SELECT * FROM sih.rd WHERE ano_arquivo BETWEEN 2024 AND 2025 AND uf_arquivo = 'RR') r"
SP = "(SELECT * FROM sih.sp WHERE ano_arquivo = 2025 AND uf_arquivo = 'RR') s"
J_RD = "JOIN (SELECT * FROM sih.rd WHERE ano_arquivo = 2025 AND uf_arquivo = 'RR') r USING (ano_arquivo, uf_arquivo, n_aih, dt_saida)"
W_RD = W_SP = "TRUE"

# (nome, spec, SQL esperado). O SQL devolve as dimensões (códigos) e as métricas na mesma ordem
# da spec; os totais são calculados com GROUPING SETS independentes (ou subconsultas).
CASOS = [
    ("contagem por sexo (com totais)",
     {"fato": "sih.rd", "linhas": [{"var": R + "sexo"}], "valores": [{"tipo": "registros"}], "recorte": RECORTE_RD},
     f"SELECT sexo, count(*) FROM {RD} WHERE {W_RD} GROUP BY ROLLUP (sexo)"),
    ("tabela dinâmica caráter × sexo, contagem e taxa de mortalidade",
     {"fato": "sih.rd", "linhas": [{"var": R + "car_int"}], "colunas": [{"var": R + "sexo"}],
      "valores": [{"tipo": "registros"}, {"tipo": "metrica", "id": "taxa_mortalidade"}], "recorte": RECORTE_RD},
     f"SELECT car_int, sexo, count(*), 100.0 * count(*) FILTER (WHERE morte) / count(*) FROM {RD} WHERE {W_RD} "
     "GROUP BY GROUPING SETS ((car_int, sexo), (car_int), (sexo), ())"),
    ("soma, média, mediana, mínimo e máximo de valores",
     {"fato": "sih.rd", "linhas": [{"var": R + "complex"}],
      "valores": [{"tipo": "soma", "var": R + "val_tot"}, {"tipo": "media", "var": R + "dias_perm"},
                  {"tipo": "mediana", "var": R + "val_tot"}, {"tipo": "minimo", "var": R + "dt_inter"},
                  {"tipo": "maximo", "var": R + "val_uti"}], "recorte": RECORTE_RD},
     f"SELECT complex, sum(val_tot), avg(dias_perm), percentile_cont(0.5) WITHIN GROUP (ORDER BY val_tot::double precision), min(dt_inter), max(val_uti) "
     f"FROM {RD} WHERE {W_RD} GROUP BY ROLLUP (complex)"),
    ("contagem distinta com totais (não aditiva) em tabela dinâmica",
     {"fato": "sih.rd", "linhas": [{"var": R + "uf_arquivo"}], "colunas": [{"var": R + "competencia", "grao": "ano"}],
      "valores": [{"tipo": "contagem_distinta", "var": R + "cnes"}, {"tipo": "contagem_distinta", "var": R + "munic_res"}], "recorte": RECORTE_RD},
     f"SELECT uf_arquivo, extract(year FROM competencia)::int, count(DISTINCT cnes), count(DISTINCT munic_res) FROM {RD} WHERE {W_RD} "
     "GROUP BY GROUPING SETS ((1, 2), (1), (2), ())"),
    ("faixa etária (pirâmide IBGE) × atributo de domínio (região de saúde de residência)",
     {"fato": "sih.rd", "linhas": [{"var": R + "idade_anos~IBGE"}, {"var": R + "munic_res/regiao_saude_codigo"}],
      "valores": [{"tipo": "registros"}], "recorte": RECORTE_RD},
     f"""SELECT f.ordem, m.regiao_saude_codigo, count(*) FROM {RD}
         LEFT JOIN sih_aux.idade_anos_faixas f ON f.esquema = 'IBGE' AND ((r.idade_anos IS NULL AND f.idade_min IS NULL)
              OR (r.idade_anos >= f.idade_min AND (f.idade_max IS NULL OR r.idade_anos < f.idade_max)))
         LEFT JOIN sih_aux.munic_res_municipios m ON m.codigo = r.munic_res
         WHERE {W_RD} GROUP BY ROLLUP ((f.ordem, m.regiao_saude_codigo))"""),
    ("agrupamentos de data e parte inteira da idade",
     {"fato": "sih.rd", "linhas": [{"var": R + "dt_inter", "grao": "trimestre"}, {"var": R + "idade_anos", "grao": "inteiro"}],
      "valores": [{"tipo": "registros"}], "recorte": [RECORTE_RD[0], {"var": R + "uf_arquivo", "op": "em", "valores": ["RR"]}],
      "filtros": {"op": "e", "itens": [{"var": R + "idade_anos", "op": "menor", "valores": [5]}]}},
     f"SELECT date_trunc('quarter', dt_inter)::date, floor(idade_anos)::int, count(*) FROM {RD_RR} "
     "WHERE idade_anos < 5 GROUP BY ROLLUP ((1, 2))"),
    ("filtros: lista, não-lista com vazio, intervalo, texto e grupo OU",
     {"fato": "sih.rd", "linhas": [{"var": R + "raca_cor"}], "valores": [{"tipo": "registros"}], "recorte": RECORTE_RD,
      "filtros": {"op": "e", "itens": [
          {"var": R + "sexo", "op": "em", "valores": [3]},
          {"var": R + "etnia", "op": "nao_em", "valores": [None]},
          {"var": R + "dias_perm", "op": "entre", "valores": [1, 10]},
          {"op": "ou", "itens": [{"var": R + "diag_princ", "op": "contem", "valores": ["parto"]},
                                 {"var": R + "munic_res", "op": "comeca", "valores": ["Boa Vista"]}]}]}},
     f"""SELECT raca_cor, count(*) FROM {RD} LEFT JOIN sih_aux.diag_princ_cid10 c ON c.codigo = r.diag_princ
         LEFT JOIN sih_aux.munic_res_municipios m ON m.codigo = r.munic_res
         WHERE {W_RD} AND sexo = 3 AND etnia IS NOT NULL AND dias_perm BETWEEN 1 AND 10
           AND (c.descricao ILIKE '%parto%' OR m.nome ILIKE 'Boa Vista%') GROUP BY ROLLUP (raca_cor)"""),
    ("filtro vazio/ignorado e exclusão de valores",
     {"fato": "sih.rd", "linhas": [{"var": R + "cobranca"}], "valores": [{"tipo": "registros"}], "recorte": RECORTE_RD,
      "filtros": {"op": "e", "itens": [{"var": R + "cid_morte", "op": "nulo"}, {"var": R + "cobranca", "op": "nao_em", "valores": [11, 12]}]}},
     f"SELECT cobranca, count(*) FROM {RD} WHERE {W_RD} AND cid_morte IS NULL AND (cobranca IS NULL OR cobranca NOT IN (11, 12)) "
     "GROUP BY ROLLUP (cobranca)"),
    ("competência entre datas (equivalência com a partição)",
     {"fato": "sih.rd", "linhas": [{"var": R + "competencia", "grao": "mes"}], "valores": [{"tipo": "registros"}],
      "filtros": {"op": "e", "itens": [{"var": R + "competencia", "op": "entre", "valores": ["2025-02-01", "2025-04-01"]},
                                       {"var": R + "uf_arquivo", "op": "em", "valores": ["AP"]}]}},
     "SELECT competencia, count(*) FROM (SELECT * FROM sih.rd WHERE competencia BETWEEN '2025-02-01' AND '2025-04-01' "
     "AND uf_arquivo = 'AP' AND ano_arquivo = 2025) r GROUP BY ROLLUP (competencia)"),
    ("RD filtrado por item do SP (EXISTS) — internações com ato de profissional de saúde (CNES)",
     {"fato": "sih.rd", "linhas": [{"var": R + "complex"}], "valores": [{"tipo": "registros"}], "recorte": RECORTE_RD,
      "filtros": {"op": "e", "itens": [{"var": R + "!rd/sp_pf_cbo/saude", "op": "em", "valores": [True]}]}},
     f"""SELECT complex, count(*) FROM {RD} WHERE EXISTS (SELECT 1 FROM sih.sp s
           JOIN sih_aux.sp_pf_cbo_ocupacoes o ON o.codigo = s.sp_pf_cbo WHERE o.saude
           AND s.ano_arquivo BETWEEN 2024 AND 2025 AND s.uf_arquivo IN ('AC','RR')
           AND s.ano_arquivo = r.ano_arquivo AND s.uf_arquivo = r.uf_arquivo AND s.n_aih = r.n_aih AND s.dt_saida = r.dt_saida)
         GROUP BY ROLLUP (complex)"""),
    ("SP: itens e valor por sexo do paciente (dimensão do RD) e AIH distintas",
     {"fato": "sih.sp", "linhas": [{"var": S + "@rd/sexo"}], "colunas": [{"var": S + "in_tp_val/componente"}],
      "valores": [{"tipo": "registros"}, {"tipo": "soma", "var": S + "sp_valato_cent"}, {"tipo": "metrica", "id": "distintos_rd"}],
      "recorte": RECORTE_SP},
     f"""SELECT r.sexo, t.componente, count(*), sum(s.sp_valato_cent) / 100.0, count(DISTINCT (s.n_aih, s.dt_saida))
         FROM {SP} {J_RD} JOIN sih_aux.in_tp_val_tipos t ON t.codigo = s.in_tp_val
         WHERE {W_SP} GROUP BY GROUPING SETS ((1, 2), (1), (2), ())"""),
    ("SP: soma dos itens = val_tot do RD (consistência entre tabelas)",
     {"fato": "sih.sp", "linhas": [{"var": S + "@rd/car_int"}], "valores": [{"tipo": "soma", "var": S + "sp_valato_cent"}], "recorte": RECORTE_SP},
     "SELECT car_int, sum(val_tot) FROM (SELECT * FROM sih.rd WHERE ano_arquivo = 2025 AND uf_arquivo = 'RR') r GROUP BY ROLLUP (car_int)"),
    ("SP: grupo de procedimento × grande grupo CBO, ordenado por valor",
     {"fato": "sih.sp", "linhas": [{"var": S + "sp_atoprof/grupo_codigo"}, {"var": S + "sp_pf_cbo/grande_grupo_codigo"}],
      "valores": [{"tipo": "registros"}], "recorte": RECORTE_SP, "ordem": {"por": "valor", "indice": 0, "dir": "desc"}},
     f"""SELECT p.grupo_codigo, o.grande_grupo_codigo, count(*) FROM {SP}
         LEFT JOIN sih_aux.proc_rea_procedimentos p ON p.codigo = s.sp_atoprof
         LEFT JOIN sih_aux.sp_pf_cbo_ocupacoes o ON o.codigo = s.sp_pf_cbo
         WHERE {W_SP} GROUP BY ROLLUP ((1, 2))"""),
    ("atributos municipais: quilombos × fronteira, com IVS e favelas em filtro",
     {"fato": "sih.rd", "linhas": [{"var": R + "munic_res/quilombo_situacao_codigo"}],
      "colunas": [{"var": R + "munic_res/fronteira_situacao_codigo"}], "valores": [{"tipo": "registros"}],
      "recorte": [{"var": R + "ano_arquivo", "op": "entre", "valores": [2025, 2025]}, {"var": R + "uf_arquivo", "op": "em", "valores": ["RS", "MS"]}],
      "filtros": {"op": "e", "itens": [{"var": R + "munic_res/favela", "op": "em", "valores": [False]}]}},
     """SELECT m.quilombo_situacao_codigo, m.fronteira_situacao_codigo, count(*)
        FROM (SELECT * FROM sih.rd WHERE ano_arquivo = 2025 AND uf_arquivo IN ('RS','MS')) r
        LEFT JOIN sih_aux.munic_res_municipios m ON m.codigo = r.munic_res
        WHERE m.favela = false
        GROUP BY GROUPING SETS ((1, 2), (1), (2), ())"""),
    ("períodos derivados: mês/ano da internação × ano da competência",
     {"fato": "sih.rd", "linhas": [{"var": R + "internacao_ano"}], "colunas": [{"var": R + "ano_arquivo"}],
      "valores": [{"tipo": "registros"}, {"tipo": "metrica", "id": "valor_total"}],
      "recorte": RECORTE_RD,
      "filtros": {"op": "e", "itens": [{"var": R + "competencia_mes", "op": "em", "valores": ["2024-03-01", "2025-07-01"]}]}},
     f"""SELECT extract(year FROM dt_inter)::int, ano_arquivo, count(*), sum(val_tot) FROM {RD}
         WHERE date_trunc('month', competencia)::date IN ('2024-03-01', '2025-07-01')
         GROUP BY GROUPING SETS ((1, 2), (1), (2), ())"""),
    ("idade com unidade de medida (horas, dias, meses, anos; cod_idade 5 = anos + 100)",
     {"fato": "sih.rd", "linhas": [{"var": R + "idade_unidade"}], "valores": [{"tipo": "registros"}], "recorte": RECORTE_RD},
     f"""SELECT CASE WHEN cod_idade = 5 THEN 400100 + idade WHEN cod_idade IN (1, 2, 3, 4) THEN cod_idade * 100000 + idade END,
                count(*) FROM {RD}
         GROUP BY GROUPING SETS ((1), ())"""),
    ("diagnóstico secundário: capítulo de qualquer dos 9 (subitem só filtro)",
     {"fato": "sih.rd", "linhas": [{"var": R + "sexo"}], "valores": [{"tipo": "registros"}], "recorte": RECORTE_RD,
      "filtros": {"op": "e", "itens": [{"var": R + "diagsec/capitulo_numero", "op": "em", "valores": [9]}]}},
     f"""SELECT sexo, count(*) FROM {RD}
         WHERE EXISTS (SELECT 1 FROM unnest(ARRAY[diagsec1, diagsec2, diagsec3, diagsec4, diagsec5, diagsec6, diagsec7, diagsec8, diagsec9]) u(x)
                       JOIN sih_aux.diag_princ_cid10 d ON d.codigo = u.x WHERE d.capitulo_numero = 9)
         GROUP BY ROLLUP (sexo)"""),
    ("etnia indígena: valor fixo quando a raça/cor não é indígena",
     {"fato": "sih.rd", "linhas": [{"var": R + "etnia"}], "valores": [{"tipo": "registros"}], "recorte": RECORTE_RD},
     f"""SELECT CASE WHEN raca_cor = 5 THEN etnia ELSE 'NI' END, count(*) FROM {RD} GROUP BY ROLLUP (1)"""),
    ("SP: quantidade de procedimentos e valor dos itens (métricas prontas) por sexo do paciente",
     {"fato": "sih.sp", "linhas": [{"var": S + "@rd/sexo"}],
      "valores": [{"tipo": "metrica", "id": "quantidade_procedimentos"}, {"tipo": "metrica", "id": "valor_itens"}],
      "recorte": RECORTE_SP},
     f"""SELECT r.sexo, sum(s.sp_qt_proc), sum(s.sp_valato_cent) / 100.0 FROM {SP} {J_RD} GROUP BY ROLLUP (r.sexo)"""),
    ("Internações: métrica dos itens no RD (vai ao SP), procedimento do item em linha e filtro de ocupação item a item",
     {"fato": "sih.rd", "linhas": [{"var": R + "sexo"}, {"var": R + "!rd/sp_atoprof/grupo_codigo"}],
      "valores": [{"tipo": "metrica", "id": "item:valor_itens"}],
      "recorte": [{"var": R + "ano_arquivo", "op": "entre", "valores": [2025, 2025]}, {"var": R + "uf_arquivo", "op": "em", "valores": ["RR"]}],
      "filtros": {"op": "e", "itens": [{"var": R + "!rd/sp_pf_cbo/saude", "op": "em", "valores": [True]}]}},
     f"""SELECT r.sexo, left(lpad(s.sp_atoprof::text, 10, '0'), 2)::int, sum(s.sp_valato_cent) / 100.0 FROM {SP} {J_RD}
         JOIN sih_aux.sp_pf_cbo_ocupacoes o ON o.codigo = s.sp_pf_cbo
         WHERE o.saude GROUP BY GROUPING SETS ((1, 2), ())"""),
    ("PA: idade com unidade de medida (anos)",
     {"fato": "sia.pa", "linhas": [{"var": "sia.pa:idade_unidade"}], "valores": [{"tipo": "metrica", "id": "quantidade_aprovada"}],
      "recorte": [{"var": "sia.pa:ano_arquivo", "op": "entre", "valores": [2025, 2025]}, {"var": "sia.pa:uf_arquivo", "op": "em", "valores": ["AC"]},
                  {"var": "sia.pa:idade_anos", "op": "entre", "valores": [0, 200]}]},
     # idade sem informação fica fora: o grupo vazio e o total teriam a mesma chave na comparação
     """SELECT 400000 + floor(idade_anos)::int, sum(pa_qtdapr) FROM sia.pa
        WHERE ano_arquivo = 2025 AND uf_arquivo = 'AC' AND idade_anos BETWEEN 0 AND 200
        GROUP BY ROLLUP (1)"""),
    ("CID: categoria inclui subcategorias; diagnóstico secundário em qualquer das 9 posições",
     {"fato": "sih.rd", "linhas": [{"var": R + "diag_princ"}], "valores": [{"tipo": "registros"}], "recorte": RECORTE_RD,
      "filtros": {"op": "e", "itens": [{"var": R + "diag_princ", "op": "em", "valores": ["C50", "I219"]},
                                       {"var": R + "diagsec", "op": "em", "valores": ["I10", "E119"]}]}},
     f"""SELECT diag_princ, count(*) FROM {RD}
         WHERE (left(diag_princ, 3) = 'C50' OR diag_princ = 'I219')
           AND EXISTS (SELECT 1 FROM unnest(ARRAY[diagsec1, diagsec2, diagsec3, diagsec4, diagsec5, diagsec6, diagsec7, diagsec8, diagsec9]) x
                       WHERE left(x, 3) = 'I10' OR x = 'E119')
         GROUP BY GROUPING SETS ((1), ())"""),
    ("sem dimensões (indicadores)",
     {"fato": "sih.rd", "valores": [{"tipo": "registros"}, {"tipo": "metrica", "id": "obitos"}, {"tipo": "metrica", "id": "valor_medio_aih"}],
      "recorte": RECORTE_RD},
     f"SELECT count(*), count(*) FILTER (WHERE morte), avg(val_tot) FROM {RD} WHERE {W_RD}"),
    # Atenção Primária (SIAPS): tabela agregada, medida = soma da quantidade; UF calculada do município
    ("APS: atendimentos individuais por categoria profissional × tipo de equipe (soma, recorte de UF)",
     {"fato": "aps.ai_profissional", "linhas": [{"var": "aps.ai_profissional:categoria_profissional"}],
      "colunas": [{"var": "aps.ai_profissional:tipo_equipe"}], "valores": [{"tipo": "metrica", "id": "quantidade"}],
      "recorte": [{"var": "aps.ai_profissional:ano_arquivo", "op": "entre", "valores": [2026, 2026]},
                  {"var": "aps.ai_profissional:uf_arquivo", "op": "em", "valores": ["BA", "SE"]}]},
     "SELECT categoria_profissional, tipo_equipe, sum(quantidade) FROM aps.ai_profissional "
     "WHERE ano_arquivo = 2026 AND municipio // 10000 IN (29, 28) GROUP BY GROUPING SETS ((1, 2), (1), (2), ())"),
]


def norm(x):
    if isinstance(x, Decimal):
        return round(float(x), 6)
    if isinstance(x, float):
        return round(x, 6)
    return x


def chave_ok(a, b) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        return abs(a - b) <= 1e-6 * max(1.0, abs(a), abs(b))
    return a == b


def main() -> int:
    verboso = "-v" in sys.argv
    cfg = conexao.carregar_config()
    cat = metadados.Catalogo.carregar()
    bd = conexao.banco(cfg)
    falhas = 0
    for nome, spec, esperado_sql in CASOS:
        t0 = time.time()
        comp = motor.compilar(cat, spec)
        cols, linhas_motor = bd.consultar(comp.consulta, comp.params)
        t_motor = time.time() - t0
        nd = len(spec.get("linhas", [])) + len(spec.get("colunas", []))
        nm = len(spec["valores"])
        obtido = {}
        for ln in linhas_motor:
            row = dict(zip(cols, ln))
            dims = tuple(norm(row[f"d{i}c"]) for i in range(nd))
            obtido[(row["tipo"], dims)] = tuple(norm(row[f"m{j}"]) for j in range(nm))
        esperado = {}
        for ln in bd.consultar(esperado_sql)[1]:
            dims, mets = tuple(norm(x) for x in ln[:nd]), tuple(norm(x) for x in ln[nd:])
            # tipo pelo padrão de NULL do ROLLUP/GROUPING SETS (válido aqui: os casos não têm NULL nos dados de dimensão
            # agrupados juntos com totais, exceto onde o motor também os agrupa)
            esperado[dims] = mets
        # compara: cada linha do motor deve existir no esperado com os mesmos valores
        erros = []
        for (tipo, dims), mets in obtido.items():
            exp = esperado.get(dims)
            if exp is None:
                erros.append(f"{tipo} {dims}: ausente no esperado")
            elif not all(chave_ok(a, b) for a, b in zip(mets, exp)):
                erros.append(f"{tipo} {dims}: motor {mets} × esperado {exp}")
        if len(obtido) != len(esperado):
            erros.append(f"{len(obtido)} linhas no motor × {len(esperado)} esperadas")
        ok = not erros
        falhas += 0 if ok else 1
        print(f"{'OK   ' if ok else 'FALHA'} {nome}: {len(obtido)} células, motor {t_motor:.2f}s")
        for e in erros[:8] if (erros or verboso) else []:
            print("      ", e)

    # drill-through: os registros de cada célula somam exatamente o valor da célula
    spec = {"fato": "sih.rd", "linhas": [{"var": R + "competencia", "grao": "mes"}, {"var": R + "idade_anos~IBGE"}],
            "colunas": [{"var": R + "sexo"}], "valores": [{"tipo": "registros"}],
            "recorte": [{"var": R + "ano_arquivo", "op": "entre", "valores": [2025, 2025]}, {"var": R + "uf_arquivo", "op": "em", "valores": ["RR"]}],
            "filtros": {"op": "e", "itens": [{"var": R + "car_int", "op": "em", "valores": [2]}]}}
    comp = motor.compilar(cat, spec)
    cols, linhas_motor = bd.consultar(comp.consulta, comp.params)
    celulas = [dict(zip(cols, ln)) for ln in linhas_motor if ln[cols.index("tipo")] == "d"][:40]
    divergentes = 0
    for c in celulas:
        celula = [{"var": d["var"], "grao": d.get("grao"), "valor": c[f"d{i}c"]}
                  for i, d in enumerate(spec["linhas"] + spec["colunas"])]
        q, p, _ = motor.Compilador(cat, spec).registros(celula, 5000)
        if len(bd.consultar(q, p)[1]) != c["m0"]:
            divergentes += 1
    ok = divergentes == 0
    falhas += 0 if ok else 1
    print(f"{'OK   ' if ok else 'FALHA'} ver registros: {len(celulas)} células conferidas ({divergentes} divergentes)")
    print(f"\n{len(CASOS) + 1 - falhas}/{len(CASOS) + 1} casos conferem.")
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
