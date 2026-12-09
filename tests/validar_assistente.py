# SPDX-License-Identifier: AGPL-3.0-or-later
"""Bateria de perguntas do assistente (sem modelo de IA): confere se a escolha do conjunto e das variáveis
manda ao modelo o que a pergunta precisa, e mede o tamanho do pedido.

Cada caso: pergunta, conjunto esperado, expressões que devem casar com o rótulo de alguma variável usada e,
opcionalmente, o que a análise deve ter: UFs e anos do recorte, códigos de um filtro (os valores filtrados na variável
cujo rótulo casa com a expressão precisam estar entre os permitidos) e "total" (sem dimensões).
Uso: python tests/validar_assistente.py [-v]
Com --modelo, também envia as perguntas ao primeiro modelo da fila e confere se a análise passa na validação
(custa chamadas: use um modelo local ou barato).
"""
from __future__ import annotations

import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

CASOS = [
    ("Quantas internações houve em 2025 no Brasil?", "sih.rd", []),
    ("Taxa de mortalidade por região de saúde em Minas Gerais", "sih.rd", [r"regi[aã]o de sa[uú]de"], {"ufs": ["MG"]}),
    ("Internações por câncer de mama em mulheres de 50 a 69 anos", "sih.rd", [r"diagn[oó]stico principal", r"^sexo", r"idade|faixa"]),
    ("Evolução mensal das internações por COVID-19 em 2021", "sih.rd", [r"diagn[oó]stico principal", r"m[eê]s"]),
    ("Valor total pago em internações por hospital em São Paulo", "sih.rd", [r"estabelecimento"]),
    ("Média de permanência em UTI por macrorregião", "sih.rd", [r"macrorregi"]),
    ("Fluxo de pacientes da residência para o município de atendimento no Pará", "sih.rd", [r"munic[ií]pio.*resid", r"munic[ií]pio"]),
    ("Partos cesáreos por município de residência em 2024", "sih.rd", [r"procedimento", r"munic[ií]pio.*resid"]),
    ("Internações por raça/cor e sexo", "sih.rd", [r"ra[cç]a", r"^sexo"]),
    ("Internações de urgência versus eletivas por ano", "sih.rd", [r"car[aá]ter"]),
    ("Quantos atos profissionais de anestesiologistas nas internações de 2025?", "sih.rd", [r"ocupa|cbo"]),
    ("Pirâmide etária das internações por AVC", "sih.rd", [r"^sexo", r"faixa|idade", r"diagn[oó]stico"]),
    ("Internações em hospitais filantrópicos por natureza jurídica", "sih.rd", [r"natureza jur"]),
    ("Quantidade aprovada de quimioterapia por UF em 2025", "sia.pa", [r"forma|procedimento"]),
    ("Sessões de hemodiálise aprovadas por estabelecimento", "sia.pa", [r"estabelecimento"]),
    ("Consultas médicas ambulatoriais por município do estabelecimento", "sia.pa", [r"munic[ií]pio"]),
    ("Valor aprovado da produção ambulatorial por tipo de financiamento", "sia.pa", [r"financiamento"]),
    ("Exames ambulatoriais por mês de atendimento em 2024", "sia.pa", [r"atendimento"]),
    ("Taxa de ocupação de leitos de UTI adulto por hospital", "sih.ocupacao", [r"modalidade", r"estabelecimento"]),
    ("Leitos SUS médios por região de saúde", "sih.ocupacao", [r"regi[aã]o de sa[uú]de"]),
    ("Atendimentos na atenção primária por hipertensão por faixa etária", "aps.ai_diagnostico", [r"faixa", r"diagn|problema"]),
    ("Atendimentos individuais da APS por CIAP2 de diabetes em 2025", "aps.ai_diagnostico", [r"diagn|problema"]),
    ("Atendimentos individuais na APS por categoria profissional", "aps.ai_profissional", [r"categoria profissional"]),
    ("Visitas domiciliares por motivo da visita", "aps.vd_motivo", [r"motivo"]),
    ("Visitas domiciliares por agentes comunitários por tipo de equipe", "aps.vd_profissional", [r"equipe"]),
    ("Atendimentos odontológicos na atenção primária por município", "aps.od_profissional", [r"munic[ií]pio"]),
    ("Atividades coletivas da APS em 2025 por UF", "aps.ac_profissional", [r"uf|munic"]),
    ("Procedimentos da atenção primária por código SIGTAP", "aps.pr_sigtap", [r"procedimento"]),
    ("Óbitos hospitalares por capítulo da CID em 2025", "sih.rd", [r"cap[ií]tulo"]),
    ("Gastos com internações por grupo de procedimento", "sih.rd", [r"grupo"]),
    ("Internações por saúde mental em Minas Gerais no ano de 2025", "sih.rd", [r"cap[ií]tulo"],
     {"ufs": ["MG"], "anos": (2025, 2025), "filtro": (r"cap[ií]tulo", {5}), "total": True}),
    ("Internações por transtornos mentais por sexo no Rio Grande do Sul em 2024", "sih.rd", [r"^sexo", r"cap[ií]tulo"],
     {"ufs": ["RS"], "anos": (2024, 2024), "filtro": (r"cap[ií]tulo", {5})}),
    ("Internações em leitos de psiquiatria em 2025", "sih.rd", [r"especialidade"],
     {"anos": (2025, 2025), "filtro": (r"especialidade", {5, 14, 87})}),
    ("Internações de urgência em São Paulo em 2023", "sih.rd", [r"car[aá]ter"],
     {"ufs": ["SP"], "anos": (2023, 2023), "filtro": (r"car[aá]ter", {2}), "total": True}),
    ("Quantas internações por doenças do aparelho circulatório houve em Pernambuco em 2025?", "sih.rd", [r"cap[ií]tulo"],
     {"ufs": ["PE"], "anos": (2025, 2025), "filtro": (r"cap[ií]tulo", {9}), "total": True}),
    ("Internações de mulheres por neoplasias na Bahia de 2021 a 2024", "sih.rd", [r"^sexo", r"cap[ií]tulo"],
     {"ufs": ["BA"], "anos": (2021, 2024), "filtro": (r"cap[ií]tulo", {2})}),
]


def conferir(cat, estado: dict, exp: dict) -> list[str]:
    """O que a análise montada tem de diferente do esperado (UFs, anos, códigos do filtro, total sem dimensões)."""
    erros = []
    rec = estado.get("recorte") or {}
    if "ufs" in exp and sorted(rec.get("ufs") or []) != sorted(exp["ufs"]):
        erros.append(f"UFs {rec.get('ufs')} (esperado {exp['ufs']})")
    if "anos" in exp and (rec.get("de"), rec.get("ate")) != exp["anos"]:
        erros.append(f"anos {rec.get('de')}–{rec.get('ate')} (esperado {exp['anos'][0]}–{exp['anos'][1]})")
    if "filtro" in exp:
        expr, permitidos = exp["filtro"]
        achou = [it for it in estado["filtros"]["itens"] if re.search(expr, cat.vars[it["var"]].rotulo, re.I)]
        vals = {int(x) if str(x).isdigit() else x for it in achou for x in it.get("valores") or []}
        if not achou or not vals or not vals <= permitidos:
            erros.append(f"filtro {expr}: {sorted(vals, key=str) if achou else 'ausente'} (permitidos {sorted(permitidos)})")
    if exp.get("total") and (estado["linhas"] or estado["colunas"]):
        erros.append("dimensões a mais: " + ", ".join(cat.vars[d["var"]].rotulo for d in estado["linhas"] + estado["colunas"]))
    return erros


def main() -> int:
    verboso = "-v" in sys.argv
    from tabsus.bi import assistente, contexto
    from tabsus.bi.app import Estado
    est = Estado()
    cat = est.cat
    todos = list(f for f in cat.fatos if cat.fatos[f].no_seletor)
    completo = len(assistente.SISTEMA_ANALISE) + len(assistente.montar_pedido(cat, "x", todos, None)[0])
    ok_fato = ok_vars = 0
    tamanhos = []
    codigos = est.codigos(cat, todos)
    for pergunta, fato, exprs, *_ in CASOS:
        fatos, vars_ = assistente.selecionar(cat, pergunta, None)
        usuario, _ = assistente.montar_pedido(cat, pergunta, fatos, vars_, codigos=codigos)
        tamanhos.append(len(assistente.SISTEMA_ANALISE) + len(usuario))
        enviados = [v.rotulo for f in fatos for v in contexto._visiveis(cat, f)]
        faltam = [e for e in exprs if not any(re.search(e, r, re.I) for r in enviados)]
        acertou = fato in fatos
        ok_fato += acertou
        ok_vars += acertou and not faltam
        if verboso or not acertou or faltam:
            print(f"{'OK ' if acertou and not faltam else 'ERR'} {pergunta}\n    conjuntos: {fatos} (esperado {fato})"
                  + (f"\n    faltam variáveis: {faltam}" if faltam else "") + f"\n    {len(enviados)} variáveis, {tamanhos[-1]} caracteres")
    n = len(CASOS)
    media = sum(tamanhos) / n
    print(f"\nConjunto certo: {ok_fato}/{n}; conjunto e variáveis: {ok_vars}/{n}")
    print(f"Pedido médio: {media:,.0f} caracteres (~{media / 3.5:,.0f} tokens); todos os conjuntos juntos (sem os "
          f"códigos): {completo:,} caracteres".replace(",", "."))
    if "--modelo" in sys.argv:
        a = assistente.configuracao(est.cfg)
        if not a["configurado"]:
            print("nenhum modelo configurado")
            return 1
        validas = completas = 0
        for pergunta, fato, exprs, *extra in CASOS:
            t0 = time.time()
            try:
                estado, _spec, info = assistente.interpretar(a, cat, pergunta, reaproveitar=False,
                                                             resolver=lambda e: est.resolver_rotulos(cat, e),
                                                             codigos=codigos)
                validas += 1
                # variáveis usadas na análise (dimensões e filtros) contra as esperadas para a pergunta
                usadas = [cat.vars[d["var"]].rotulo for d in estado["linhas"] + estado["colunas"] + estado["filtros"]["itens"]]
                faltam = [e for e in exprs if not any(re.search(e, r, re.I) for r in usadas)]
                faltam += conferir(cat, estado, extra[0] if extra else {})
                ok = estado["fato"] == fato and not faltam
                completas += ok
                print(f"{'OK ' if ok else 'INC'} {time.time() - t0:5.1f} s  {info['tentativas']} tent.  {estado['fato']:<20} {pergunta}"
                      + (f"\n    {estado.get('explicacao', '')}\n    usou: {usadas}; problemas: {faltam}" if not ok or verboso else ""))
            except assistente.ErroAssistente as e:
                print(f"ERR {time.time() - t0:5.1f} s  {pergunta}: {e}")
        print(f"Análises válidas: {validas}/{n}; com o conjunto e as variáveis esperadas: {completas}/{n}")
    return 0 if ok_vars == n else 1


if __name__ == "__main__":
    sys.exit(main())
