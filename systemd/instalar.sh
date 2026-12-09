#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Instala o serviço/timer de usuário do systemd.  Uso: systemd/instalar.sh [HH:MM:SS]   (padrão 14:00:00)
set -euo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
HORARIO="${1:-14:00:00}"
DEST="$HOME/.config/systemd/user"
VENV="${TABSUS_VENV:-$HOME/.local/share/virtualenvs/tabsus}"   # ambiente Python, fora da pasta do código
DADOS="${TABSUS_DADOS:-${XDG_DATA_HOME:-$HOME/.local/share}/tabsus}"   # armazém, logs, análises salvas
mkdir -p "$DEST" "$DADOS"
sed -e "s#@RAIZ@#$RAIZ#g" -e "s#@VENV@#$VENV#g" "$RAIZ/systemd/tabsus-sync.service.in" > "$DEST/tabsus-sync.service"
sed "s#@HORARIO@#$HORARIO#g" "$RAIZ/systemd/tabsus-sync.timer.in" > "$DEST/tabsus-sync.timer"
systemctl --user daemon-reload
systemctl --user enable --now tabsus-sync.timer
# versões antigas tinham a carga da Atenção Primária (SIAPS), que saiu do Tabulador SUS
systemctl --user disable --now tabsus-siaps.service 2>/dev/null || true
rm -f "$DEST/tabsus-siaps.service"
systemctl --user list-timers tabsus-sync.timer --no-pager
echo
echo "Logs: journalctl --user -u tabsus-sync -f   |   $DADOS/log/tabsus.log"
echo "Para rodar também quando você não estiver logado: loginctl enable-linger $USER"
