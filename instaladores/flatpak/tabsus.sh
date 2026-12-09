#!/bin/sh
# Tabulador SUS no Flatpak: mesmas pastas de dados e de configuração da instalação comum
export TABSUS_DADOS="${TABSUS_DADOS:-$HOME/.local/share/tabsus}"
export TABSUS_CONFIG_DIR="${TABSUS_CONFIG_DIR:-$HOME/.config/tabsus}"
export PYTHONPATH="/app/share/tabsus${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m tabsus "$@"
