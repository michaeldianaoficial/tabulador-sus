#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Instala o Tabulador SUS num Fedora (testado no 45).
#
#   systemd/instalar-fedora.sh               painel e carga diária do DATASUS
#   systemd/instalar-fedora.sh --so-painel   só o painel (os dados chegam de outro jeito, ex.: cópia de outra máquina)
#
# Não usa sudo: se faltar pacote, mostra o comando dnf para você rodar e para.
set -euo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
SO_PAINEL=0
case "${1:-}" in "") ;; --so-painel) SO_PAINEL=1 ;; *) sed -n '2,8p' "$0"; exit 2 ;; esac
cd "$RAIZ"
VENV="${TABSUS_VENV:-$HOME/.local/share/virtualenvs/tabsus}"   # ambiente Python, fora da pasta do código
DADOS="${TABSUS_DADOS:-${XDG_DATA_HOME:-$HOME/.local/share}/tabsus}"   # armazém, logs, análises salvas

# 1. pacotes do sistema
PACOTES=(python3 git)
FALTAM=()
for p in "${PACOTES[@]}"; do rpm -q "$p" >/dev/null 2>&1 || FALTAM+=("$p"); done
if [ ${#FALTAM[@]} -gt 0 ]; then
  echo "Faltam pacotes. Rode e depois execute este instalador de novo:"
  echo "  sudo dnf install -y ${FALTAM[*]}"
  exit 1
fi

# 2. ambiente Python
[ -x "$VENV/bin/python" ] || python3 -m venv "$VENV"
"$VENV/bin/python" -m pip install -q --upgrade pip
"$VENV/bin/python" -m pip install -q -e '.[web,app,ia]'
# comando "tabsus" no terminal (~/.local/bin já está no PATH do Fedora)
mkdir -p "$HOME/.local/bin" && ln -sf "$VENV/bin/tabsus" "$HOME/.local/bin/tabsus"
# módulo de leitura dos DBC (Rust): compila se não veio pronto
if ! ls tabsus/_dbc*.so >/dev/null 2>&1; then
  for p in rust cargo gcc; do rpm -q "$p" >/dev/null 2>&1 || { echo "Para compilar o módulo Rust: sudo dnf install -y rust cargo gcc"; exit 1; }; done
  TABSUS_VENV="$VENV" bash tools/compilar_rust.sh
fi

# 3. pasta de dados; config.toml opcional em ~/.config/tabsus (ver config.exemplo.toml)
mkdir -p "$DADOS"
# maquina.toml de versões antigas, que só guardava o papel na cópia entre máquinas (agora no projeto sync-tabsus)
MAQUINA="${XDG_CONFIG_HOME:-$HOME/.config}/tabsus/maquina.toml"
[ -f "$MAQUINA" ] && grep -q '^\[replica\]' "$MAQUINA" && rm -f "$MAQUINA"

# 4. serviços do systemd (usuário)
bash systemd/instalar-web.sh   # bash: cópias e pastas sincronizadas nem sempre guardam a permissão de execução
if [ "$SO_PAINEL" = 1 ]; then
  systemctl --user disable --now tabsus-sync.timer tabsus-siaps.service 2>/dev/null || true
else
  bash systemd/instalar.sh
fi

# atalho no menu de aplicativos: abre o Tabulador SUS em janela própria
APLIC="${XDG_DATA_HOME:-$HOME/.local/share}/applications"; ICONES="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/scalable/apps"
mkdir -p "$APLIC" "$ICONES"
cp tabsus/bi/static/icone.svg "$ICONES/tabsus.svg"
printf '[Desktop Entry]
Type=Application
Name=Tabulador SUS
Comment=Tabulação dos dados públicos do SUS (DATASUS)
Exec=%s/bin/tabsus app
Icon=tabsus
Terminal=false
Categories=Office;
StartupWMClass=tabsus
' "$VENV" > "$APLIC/tabsus.desktop"

echo
echo "Para os serviços rodarem sem você logado: loginctl enable-linger $USER"
[ -f "$DADOS/bi.toml" ] || echo "Assistente: sem chave de IA em $DADOS/bi.toml (ver README, \"Assistente em linguagem natural\"); o modo manual funciona sem ela."
