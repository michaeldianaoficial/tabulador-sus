# SPDX-License-Identifier: AGPL-3.0-or-later
r"""Leitura dos arquivos DBC/DBF do DATASUS pelo módulo em Rust `tabsus._dbc` (rust/src/lib.rs).

Compile com tools/compilar_rust.sh (os pacotes publicados já trazem o módulo compilado).
Saída: texto tabulado em UTF-8 (escapes \\, \t, \n, \r; nulo = \N), lido depois pelo DuckDB.
`spec`: colunas de saída separadas por vírgula, `CAMPO:TIPO` (t texto, z texto com só zeros = nulo, s/i/b
inteiros, n numérico, d data AAAAMMDD, B booleano 0/1) ou `=VALOR` (constante).
"""
from __future__ import annotations

from pathlib import Path

try:
    from . import _dbc
except ImportError as e:  # instalação a partir do código sem compilar
    raise ImportError("módulo tabsus._dbc não compilado: rode tools/compilar_rust.sh "
                      "(requer Rust: https://www.rust-lang.org/tools/install)") from e


def campos(caminho: str | Path) -> tuple[int, list[tuple[str, str, int, int]]]:
    """(número de registros, [(nome, tipo, tamanho, decimais)])."""
    return _dbc.campos(str(caminho))


def para_tsv(caminho: str | Path, destino: str | Path, spec: str | None = None, codificacao: str = "cp850",
             cabecalho: bool = False) -> dict:
    """Grava o texto tabulado dos registros em `destino`. Sem `spec`, todos os campos como texto.
    Devolve {"linhas", "invalidos": {campo: (quantidade, exemplo)}, "ausentes": [...], "nao_mapeados": [...]}."""
    return _dbc.para_tsv(str(caminho), str(destino), spec, codificacao, cabecalho)


def descomprimir(caminho: str | Path, destino: str | Path) -> None:
    """DBC → DBF comum."""
    _dbc.descomprimir(str(caminho), str(destino))
