#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Instala o painel como serviço de usuário do systemd.  Uso: systemd/instalar-web.sh [PORTA] [HOST]
# Padrão: porta 8050 em todas as interfaces (acesso pela rede local).
set -euo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
PORTA="${1:-8050}"
HOST="${2:-0.0.0.0}"
DEST="$HOME/.config/systemd/user"
VENV="${TABSUS_VENV:-$HOME/.local/share/virtualenvs/tabsus}"   # ambiente Python, fora da pasta do código
mkdir -p "$DEST"
sed -e "s#@RAIZ@#$RAIZ#g" -e "s#@VENV@#$VENV#g" -e "s#@PORTA@#$PORTA#g" -e "s#@HOST@#$HOST#g" \
    "$RAIZ/systemd/tabsus-web.service.in" > "$DEST/tabsus-web.service"
# serviços do nome antigo (pgtab) ocupariam a mesma porta
for u in pgtab-web.service pgtab-sync.timer pgtab-siaps.service pgtab-replica.timer; do
  systemctl --user disable --now "$u" 2>/dev/null || true
done
systemctl --user daemon-reload
systemctl --user enable --now tabsus-web.service
systemctl --user restart tabsus-web.service
sleep 2
systemctl --user --no-pager status tabsus-web.service | head -5 || true
echo
IP="$(ip -4 -o addr show scope global | awk '{print $4}' | cut -d/ -f1 | head -1)"
echo "Abra: http://localhost:$PORTA   (na rede local: http://${IP:-IP-desta-máquina}:$PORTA)"
echo "Logs: journalctl --user -u tabsus-web -f"
echo "Para o serviço subir mesmo sem você logado: loginctl enable-linger $USER"
