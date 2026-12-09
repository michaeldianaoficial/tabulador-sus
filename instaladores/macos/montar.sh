#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Monta o instalador do macOS: "Tabulador SUS.app" (com Python próprio, dependências e o módulo Rust) dentro de
# um .dmg. Roda num Mac (é o que o GitHub Actions faz) e gera o pacote da arquitetura da máquina: arm64 (chip
# Apple) ou x86_64 (Intel).
#
# Uso: bash instaladores/macos/montar.sh [versão] [pasta de saída]
# Requer: Xcode Command Line Tools (compilador), cargo (Rust) e librsvg (rsvg-convert, para o ícone).
#
# O Python vem do python-build-standalone (Astral), feito para ser copiado para qualquer pasta. A versão é fixa e
# o arquivo é conferido pela soma SHA-256 publicada pelo projeto.
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/../.." && pwd)"
VERSAO="${1:-dev}"
SAIDA="${2:-$RAIZ/dist}"
PBS="20261201"
PY="3.12.16"
case "$(uname -m)" in
  arm64)  ALVO=aarch64-apple-darwin; SHA=0e261d16dc690890b864c7e4895dd353b2b90d53177822ad3c16c5949e1417c2; ARQ=arm64 ;;
  x86_64) ALVO=x86_64-apple-darwin;  SHA=5f511089f588c511ed3c26bbbc1de5047dcbead229d2a715160f4dd159c0180e; ARQ=intel ;;
  *) echo "arquitetura não suportada: $(uname -m)" >&2; exit 1 ;;
esac
ID=io.github.michaeldianaoficial.TabuladorSUS

TRAB="$(mktemp -d)"
trap 'rm -rf "$TRAB"' EXIT
APP="$TRAB/dmg/Tabulador SUS.app"
R="$APP/Contents/Resources"
mkdir -p "$APP/Contents/MacOS" "$R"

echo "1. Python $PY ($ALVO)"
ARQUIVO="cpython-$PY+$PBS-$ALVO-install_only.tar.gz"
curl -fsSL -o "$TRAB/$ARQUIVO" "https://github.com/astral-sh/python-build-standalone/releases/download/$PBS/$ARQUIVO"
echo "$SHA  $TRAB/$ARQUIVO" | shasum -a 256 -c -
tar -xzf "$TRAB/$ARQUIVO" -C "$R"          # cria $R/python
P="$R/python/bin/python3"

echo "2. Dependências"
"$P" -m pip install -q --upgrade pip
"$P" -m pip install -q "$RAIZ[web,app,ia]"
"$P" -m pip uninstall -q -y tabsus         # o programa fica fora do site-packages, na pasta "programa"

echo "3. Programa e módulo Rust"
mkdir -p "$R/programa"
git -C "$RAIZ" archive HEAD | tar -x -C "$R/programa"
PYTHONPATH="$RAIZ" CARGO_TARGET_DIR="$TRAB/rust" bash "$RAIZ/tools/compilar_rust.sh" "$P"
cp "$RAIZ/tabsus/_dbc.abi3.so" "$R/programa/tabsus/"

echo "4. Ícone"
mkdir -p "$TRAB/icone.iconset"
for t in 16 32 128 256 512; do
  rsvg-convert -w $t -h $t "$RAIZ/tabsus/bi/static/icone.svg" -o "$TRAB/icone.iconset/icon_${t}x${t}.png"
  rsvg-convert -w $((t * 2)) -h $((t * 2)) "$RAIZ/tabsus/bi/static/icone.svg" -o "$TRAB/icone.iconset/icon_${t}x${t}@2x.png"
done
iconutil -c icns "$TRAB/icone.iconset" -o "$R/icone.icns"

echo "5. Lançadores"
# janela (o que o Finder abre) e linha de comando (Contents/MacOS/tabsus sync, status...)
cat > "$APP/Contents/MacOS/tabulador-sus" <<'EOF'
#!/bin/bash
R="$(cd "$(dirname "$0")/../Resources" && pwd)"
export PYTHONPATH="$R/programa"
exec "$R/python/bin/python3" -m tabsus app "$@"
EOF
cat > "$APP/Contents/MacOS/tabsus" <<'EOF'
#!/bin/bash
R="$(cd "$(dirname "$0")/../Resources" && pwd)"
export PYTHONPATH="$R/programa"
exec "$R/python/bin/python3" -m tabsus "$@"
EOF
chmod +x "$APP/Contents/MacOS/"*

cat > "$APP/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Tabulador SUS</string>
  <key>CFBundleDisplayName</key><string>Tabulador SUS</string>
  <key>CFBundleIdentifier</key><string>$ID</string>
  <key>CFBundleVersion</key><string>$VERSAO</string>
  <key>CFBundleShortVersionString</key><string>$VERSAO</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>tabulador-sus</string>
  <key>CFBundleIconFile</key><string>icone</string>
  <key>CFBundleDevelopmentRegion</key><string>pt-BR</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>LSApplicationCategoryType</key><string>public.app-category.productivity</string>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
EOF

echo "6. Teste"
PYTHONPATH="$R/programa" "$P" -c "import tabsus.cli, tabsus._dbc, tabsus.bi.app, webview; print('ok')"

echo "7. Assinatura local e .dmg"
# Assinatura "ad hoc" (sem certificado da Apple): o macOS exige alguma assinatura no código nativo. Sem a
# certificação da Apple, o primeiro uso pede confirmação (ver README).
find "$R/python" "$R/programa" -name '__pycache__' -prune -exec rm -rf {} +
codesign --force --deep -s - "$APP"
ln -s /Applications "$TRAB/dmg/Aplicativos"
mkdir -p "$SAIDA"
DMG="$SAIDA/tabulador-sus-$VERSAO-macos-$ARQ.dmg"
hdiutil create -quiet -volname "Tabulador SUS" -srcfolder "$TRAB/dmg" -ov -format UDZO "$DMG"
echo "pronto: $DMG"
