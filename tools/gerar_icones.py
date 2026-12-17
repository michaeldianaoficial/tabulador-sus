#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gera os ícones do macOS (.icns) e do Windows (.ico) a partir de tabsus/bi/static/icone.svg.

Rode só quando o SVG mudar e registre os arquivos gerados no Git: assim os instaladores não dependem de nenhuma
ferramenta de imagem. Requer o Google Chrome (ou Chromium) e o Pillow.

Uso: python3 tools/gerar_icones.py
"""
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

RAIZ = Path(__file__).resolve().parent.parent
SVG = RAIZ / "tabsus" / "bi" / "static" / "icone.svg"


def desenhar(chrome: str, lado: int, pasta: Path) -> Image.Image:
    """O SVG desenhado em lado × lado pixels, com fundo transparente."""
    pagina, png = pasta / f"{lado}.html", pasta / f"{lado}.png"
    # a janela do Chrome tem largura mínima: desenha no canto de uma janela maior e recorta
    janela = max(lado, 600)
    pagina.write_text(f'<body style="margin:0"><img src="{SVG.as_uri()}" width="{lado}" height="{lado}" '
                      'style="display:block">', encoding="utf-8")
    subprocess.run([chrome, "--headless=new", f"--user-data-dir={pasta / 'perfil'}", "--hide-scrollbars",
                    "--allow-file-access-from-files", "--default-background-color=00000000",
                    f"--window-size={janela},{janela}", f"--screenshot={png}", pagina.as_uri()],
                   check=True, capture_output=True)
    im = Image.open(png).convert("RGBA").crop((0, 0, lado, lado))
    if im.getextrema()[3] != (0, 255):
        raise SystemExit(f"ícone de {lado} px saiu sem desenho ou sem fundo transparente")
    return im


def main() -> None:
    chrome = next((c for c in ("google-chrome", "chromium", "chromium-browser") if shutil.which(c)), None)
    if not chrome:
        raise SystemExit("Falta o Google Chrome ou o Chromium.")
    with tempfile.TemporaryDirectory() as tmp:
        ims = {n: desenhar(chrome, n, Path(tmp)) for n in (16, 24, 32, 48, 64, 128, 256, 512, 1024)}
    icns = RAIZ / "instaladores" / "macos" / "icone.icns"
    ims[1024].save(icns, append_images=[ims[n] for n in (32, 64, 128, 256, 512)])
    ico = RAIZ / "instaladores" / "windows" / "icone.ico"
    lados = (16, 24, 32, 48, 64, 128, 256)
    ims[256].save(ico, sizes=[(n, n) for n in lados], append_images=[ims[n] for n in lados[:-1]])
    print(icns, ico, sep="\n")


if __name__ == "__main__":
    main()
