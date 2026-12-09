# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tabulador SUS como aplicativo de janela própria (pywebview), sem precisar abrir o navegador.

`tabsus app` sobe o painel só para este computador (127.0.0.1, porta livre) e abre a janela. Se o painel já estiver
rodando como serviço (porta 8050), a janela usa esse. Sem pywebview, ou com --navegador, abre o navegador padrão
no mesmo endereço; o painel continua de pé até fechar a janela ou apertar Ctrl+C.

A janela usa o componente web do sistema: Edge WebView2 no Windows, WebKit no macOS e Qt WebEngine ou WebKitGTK
no Linux.
"""
from __future__ import annotations

import logging
import socket
import sys
import threading
import time
import urllib.request
import webbrowser

from .config import DADOS

log = logging.getLogger("tabsus")
TITULO = "Tabulador SUS"
_app_qt = None


def _responde(url: str) -> bool:
    try:
        with urllib.request.urlopen(url + "api/sistema", timeout=2) as r:
            return r.status == 200
    except OSError:
        return False


def _porta_livre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _subir_servidor() -> tuple[str, object]:
    import uvicorn
    from .bi.app import criar_app
    porta = _porta_livre()
    servidor = uvicorn.Server(uvicorn.Config(criar_app(), host="127.0.0.1", port=porta, log_level="warning",
                                             access_log=False, proxy_headers=False))
    threading.Thread(target=servidor.run, daemon=True, name="painel").start()
    url = f"http://127.0.0.1:{porta}/"
    for _ in range(600):   # catálogo grande: a primeira carga pode levar alguns segundos
        if _responde(url):
            return url, servidor
        time.sleep(0.1)
    raise RuntimeError("o painel não respondeu em 60 segundos")


def _backend() -> str | None:
    """Linux: WebKitGTK se as ligações GTK estiverem no Python em uso; senão, Qt WebEngine (pacotes do PyPI).
    Windows e macOS: o padrão do pywebview (Edge WebView2, WebKit)."""
    if sys.platform.startswith("linux"):
        import importlib.util
        return "gtk" if importlib.util.find_spec("gi") else "qt"
    return None


def _tema_escuro_linux() -> bool | None:
    """Preferência de tema do sistema pelo portal do desktop (GNOME, KDE e outros); senão, pelo GNOME."""
    import subprocess
    try:
        r = subprocess.run(["gdbus", "call", "--session", "--dest", "org.freedesktop.portal.Desktop",
                            "--object-path", "/org/freedesktop/portal/desktop", "--method",
                            "org.freedesktop.portal.Settings.ReadOne", "org.freedesktop.appearance", "color-scheme"],
                           capture_output=True, text=True, timeout=3)
        if r.returncode == 0 and "uint32" in r.stdout:
            return {"1": True, "2": False}.get(r.stdout.split("uint32")[1].strip(" >,)\n"))
        r = subprocess.run(["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"],
                           capture_output=True, text=True, timeout=3)
        if r.returncode == 0:
            return "dark" in r.stdout
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def _preparar_qt() -> None:
    """Integra a janela Qt ao sistema: diálogos nativos (portal do desktop), textos no idioma do sistema, tema claro
    ou escuro do sistema e o salvamento de arquivos exportados (corrige o pywebview com o Qt 6)."""
    import os
    os.environ.setdefault("QT_QPA_PLATFORMTHEME", "xdgdesktopportal")
    escuro = _tema_escuro_linux()
    if escuro is not None:
        flags = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
        if "preferredColorScheme" not in flags:   # 0 = escuro, 1 = claro (prefers-color-scheme da página)
            os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = f"{flags} --blink-settings=preferredColorScheme={0 if escuro else 1}".strip()
    from qtpy import QtWebEngineWidgets  # noqa: F401 - precisa vir antes da QApplication
    from qtpy.QtCore import QLibraryInfo, QLocale, QTranslator
    from qtpy.QtWidgets import QApplication, QFileDialog
    global _app_qt
    app = _app_qt = QApplication.instance() or QApplication(sys.argv)   # referência mantida: o pywebview a reutiliza
    app.setApplicationName("tabsus")
    app.setDesktopFileName("tabsus")
    caminho = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    app._tradutores = []
    for base in ("qtbase", "qtwebengine"):
        t = QTranslator(app)
        if t.load(QLocale.system(), base, "_", caminho):
            app.installTranslator(t)
            app._tradutores.append(t)

    from webview.platforms import qt as wqt

    def baixar(self, download):
        pasta = download.downloadDirectory() or os.path.expanduser("~")
        destino, _ = QFileDialog.getSaveFileName(self, "Salvar arquivo", os.path.join(pasta, download.downloadFileName()))
        if destino:
            download.setDownloadDirectory(os.path.dirname(destino))
            download.setDownloadFileName(os.path.basename(destino))
            download.accept()
        else:
            download.cancel()
    wqt.BrowserView.on_download_requested = baixar


def _primeira_vez() -> bool:
    """Nada escolhido nem baixado: abre direto em "Gerenciar dados"."""
    from .selecao import garantir
    return not any(v.get("ativo") for v in garantir().values())


_portal = None   # referência mantida: o proxy do portal avisa quando o tema do sistema muda


def _preparar_gtk() -> None:
    """Janela GTK (WebKitGTK): segue o tema claro ou escuro do sistema, também quando ele muda com a janela aberta.
    O WebKitGTK repassa a preferência do GTK à página (prefers-color-scheme); dentro do Flatpak o GTK 3 não a lê
    sozinho do portal do desktop, então ela é lida aqui."""
    global _portal
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        from gi.repository import Gio, GLib, Gtk
        Gtk.init(None)
        ajustes = Gtk.Settings.get_default()
        if ajustes is None:
            return

        def aplicar(valor) -> None:   # 1 = prefere escuro, 2 = prefere claro, 0 = sem preferência
            ajustes.set_property("gtk-application-prefer-dark-theme", valor == 1)

        try:
            _portal = Gio.DBusProxy.new_for_bus_sync(
                Gio.BusType.SESSION, Gio.DBusProxyFlags.NONE, None, "org.freedesktop.portal.Desktop",
                "/org/freedesktop/portal/desktop", "org.freedesktop.portal.Settings", None)
            r = _portal.call_sync("ReadOne", GLib.Variant("(ss)", ("org.freedesktop.appearance", "color-scheme")),
                                  Gio.DBusCallFlags.NONE, 3000, None)
            aplicar(r.unpack()[0])

            def mudou(_proxy, _remetente, sinal, params) -> None:
                if sinal == "SettingChanged":
                    ns, chave, valor = params.unpack()
                    if (ns, chave) == ("org.freedesktop.appearance", "color-scheme"):
                        aplicar(valor)
            _portal.connect("g-signal", mudou)
        except Exception:  # noqa: BLE001 - sem portal: preferência do GNOME, se houver
            escuro = _tema_escuro_linux()
            if escuro is not None:
                aplicar(1 if escuro else 2)
    except Exception as e:  # noqa: BLE001 - o tema não pode impedir a janela de abrir
        log.debug("tema do sistema não aplicado: %s", e)


def abrir(porta_servico: int = 8050, navegador: bool = False) -> int:
    url = f"http://127.0.0.1:{porta_servico}/"
    servidor = None
    if _responde(url):
        log.info("usando o painel já em execução em %s", url)
    else:
        url, servidor = _subir_servidor()
    if _primeira_vez():
        url += "#dados"
    if not navegador:
        try:
            import webview
        except ImportError:
            log.warning("pywebview não instalado: abrindo no navegador (pip install pywebview)")
            navegador = True
    if navegador:
        return _no_navegador(url, servidor)
    webview.settings["ALLOW_DOWNLOADS"] = True                  # Exportar (XLSX, CSV, imagem do gráfico)
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True   # links para fontes oficiais abrem no navegador
    webview.create_window(TITULO, url, width=1400, height=900, min_size=(900, 600), text_select=True)
    armazenamento = DADOS / "janela"   # preferências da interface (tema, painéis) entre aberturas
    armazenamento.mkdir(parents=True, exist_ok=True)
    gui = _backend()
    if gui == "qt":
        _preparar_qt()
    elif gui == "gtk":
        _preparar_gtk()
    try:
        webview.start(gui=gui, private_mode=False, storage_path=str(armazenamento))
    except Exception as e:  # noqa: BLE001 - sem componente web no sistema: cai para o navegador
        log.warning("janela indisponível (%s): abrindo no navegador", e)
        return _no_navegador(url, servidor)
    if servidor is not None:
        servidor.should_exit = True
    return 0


def _no_navegador(url: str, servidor) -> int:
    webbrowser.open(url)
    if servidor is None:   # painel do serviço: segue rodando sem este processo
        print(f"Tabulador SUS aberto no navegador: {url}")
        return 0
    print(f"Tabulador SUS aberto no navegador: {url}\nPara encerrar, Ctrl+C.")
    try:
        while not servidor.should_exit:
            time.sleep(1)
    except KeyboardInterrupt:
        servidor.should_exit = True
    return 0


def principal() -> int:
    """Ponto de entrada do atalho de menu e dos instaladores (tabsus-app): abre a janela."""
    from .cli import main
    return main(["app"])
