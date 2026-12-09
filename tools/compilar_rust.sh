#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Compila o módulo Rust (rust/) e coloca tabsus/_dbc.abi3.so (Linux/macOS) ou tabsus/_dbc.pyd (Windows)
# ao lado do código Python. Requer cargo e um compilador C para o linker (Fedora: sudo dnf install rust cargo gcc).
# Uso: tools/compilar_rust.sh [PYTHON]   (padrão: o Python do ambiente do Tabulador SUS)
set -euo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
PY="${1:-${TABSUS_VENV:-$HOME/.local/share/virtualenvs/tabsus}/bin/python}"
# arquivos intermediários fora da pasta do código (que pode estar numa pasta sincronizada com a nuvem)
export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-${XDG_CACHE_HOME:-$HOME/.cache}/tabsus/rust}"
cd "$RAIZ/rust"
PYO3_PYTHON="$PY" cargo build --release
T="$CARGO_TARGET_DIR/release"
case "$(uname -s)" in
  Darwin) cp "$T/lib_dbc.dylib" "$RAIZ/tabsus/_dbc.abi3.so" ;;
  MINGW*|MSYS*|CYGWIN*) cp "$T/_dbc.dll" "$RAIZ/tabsus/_dbc.pyd" ;;
  *) cp "$T/lib_dbc.so" "$RAIZ/tabsus/_dbc.abi3.so" ;;
esac
"$PY" -c "from tabsus import _dbc; print('tabsus._dbc ok:', _dbc.__file__)"
