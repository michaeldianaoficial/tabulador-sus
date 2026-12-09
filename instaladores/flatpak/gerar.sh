#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Gera o pacote Flatpak do Tabulador SUS (arquivo .flatpak, instalável com flatpak install).
# Requisitos (sem sudo): flatpak install --user flathub org.flatpak.Builder org.gnome.Sdk//50 \
#                          org.gnome.Platform//50 org.freedesktop.Sdk.Extension.rust-stable//25.08
# Uso: bash instaladores/flatpak/gerar.sh [pasta de saída]   (padrão: ~/Downloads)
set -euo pipefail
AQUI="$(cd "$(dirname "$0")" && pwd)"
SAIDA="${1:-$HOME/Downloads}"
TRAB="${XDG_CACHE_HOME:-$HOME/.cache}/tabsus/flatpak"   # build fora da pasta do código
ID=io.github.michaeldianaoficial.TabuladorSUS
VERSAO="$(sed -n 's/^version = "\(.*\)"/\1/p' "$AQUI/../../pyproject.toml")"
mkdir -p "$TRAB" "$SAIDA"
# FLATPAK_USER_DIR: o construtor (ele mesmo um Flatpak) só acha o SDK instalado com --user assim
flatpak run --env=FLATPAK_USER_DIR="$HOME/.local/share/flatpak" --command=flatpak-builder org.flatpak.Builder --user --force-clean --disable-rofiles-fuse \
  --state-dir="$TRAB/estado" --repo="$TRAB/repo" "$TRAB/build" "$AQUI/$ID.yml"
flatpak build-bundle --runtime-repo=https://dl.flathub.org/repo/flathub.flatpakrepo \
  "$TRAB/repo" "$SAIDA/tabulador-sus-$VERSAO.flatpak" "$ID"
ls -lh "$SAIDA/tabulador-sus-$VERSAO.flatpak"
