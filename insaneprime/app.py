"""The InsanePrime program: one window per Windows user. Opening the desktop icon again brings the running window
up instead of starting a second copy. It also starts the local control API so Jarvis Book Writer can work it."""
from __future__ import annotations

import argparse
import getpass
import json
import logging
import sys
from pathlib import Path
from typing import Optional

from PyQt6.QtCore import QByteArray, pyqtSignal
from PyQt6.QtGui import QIcon
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import QApplication, QMainWindow, QMessageBox

from insaneprime.control import ControlServer, Controller
from insaneprime.jarvis_link import JarvisLink
from insaneprime.paths import home as default_home
from insaneprime.ui.studio import InsanePrimeTab
from insaneprime.workspace import StudioHub

log = logging.getLogger(__name__)
TITLE = "InsanePrime Game Studio"
ICON = Path(__file__).resolve().parent / "assets" / "insaneprime.ico"
WAIT_MS = 1500


def instance_name() -> str:
    return "InsanePrime-" + "".join(c for c in getpass.getuser() if c.isalnum())[:40]


def hand_off(name: str, message: dict) -> bool:
    """Tells an InsanePrime that is already running what to show. True when one answered."""
    sock = QLocalSocket()
    sock.connectToServer(name)
    if not sock.waitForConnected(WAIT_MS):
        return False
    sock.write(QByteArray(json.dumps(message).encode("utf-8") + b"\n"))
    sock.flush()
    sock.waitForBytesWritten(WAIT_MS)
    sock.disconnectFromServer()
    return True


class MainWindow(QMainWindow):
    show_requested = pyqtSignal(str)  # a game folder, or "" for just the window; safe to emit from any thread

    def __init__(self, hub: StudioHub, link: Optional[JarvisLink] = None, ask=None):
        super().__init__()
        self.setWindowTitle(TITLE)
        self.setWindowIcon(QIcon(str(ICON)))
        self.resize(1280, 800)
        self.hub = hub
        self.studio = InsanePrimeTab(hub, self, ask=ask, link=link)
        self.setCentralWidget(self.studio)
        self.show_requested.connect(self.bring_up)
        self._server: Optional[QLocalServer] = None
        self.studio.check_jarvis()

    def bring_up(self, folder: str = "") -> None:
        if folder:
            self.studio.load(folder)
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def listen(self, name: str) -> bool:
        """Becomes the one InsanePrime for this user; later launches hand off to it."""
        server = QLocalServer(self)
        if not server.listen(name):
            QLocalServer.removeServer(name)  # left behind by a crash
            if not server.listen(name):
                return False
        server.newConnection.connect(lambda: self._accept(server))
        self._server = server
        return True

    def _accept(self, server: QLocalServer) -> None:
        while server.hasPendingConnections():
            sock = server.nextPendingConnection()
            sock.readyRead.connect(lambda s=sock: self._read(s))

    def _read(self, sock: QLocalSocket) -> None:
        while sock.canReadLine():
            try:
                msg = json.loads(bytes(sock.readLine()).decode("utf-8"))
            except ValueError:
                continue
            if isinstance(msg, dict) and msg.get("show"):
                self.bring_up(str(msg.get("game") or ""))

    def closeEvent(self, event) -> None:
        app = QApplication.instance()
        if app is not None and not app.quitOnLastWindowClosed():  # started for Jarvis: keep running, just hide
            event.ignore()
            self.hide()
            return
        self.shutdown()
        super().closeEvent(event)

    def shutdown(self) -> None:
        self.studio.shutdown()
        if self._server is not None:
            self._server.close()
            self._server = None


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="insaneprime", description=TITLE)
    ap.add_argument("--game", default="", help="a game folder to open")
    ap.add_argument("--background", action="store_true", help="start without showing the window (for Jarvis)")
    ap.add_argument("--no-control", action="store_true", help="don't start the control API for Jarvis")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName(TITLE)
    name = instance_name()
    game = str(Path(args.game).expanduser()) if args.game else ""
    if hand_off(name, {"show": not args.background, "game": game}):
        return 0
    home = default_home()
    hub = StudioHub(home)
    link = JarvisLink()
    win = MainWindow(hub, link)
    win.listen(name)
    control = None
    if not args.no_control:
        control = ControlServer(Controller(hub, link, show=lambda folder: win.show_requested.emit(folder or "")), home)
        try:
            control.start()
        except OSError as exc:
            log.warning("the control API for Jarvis didn't start: %s", exc)
            control = None
    if game:
        win.studio.load(game)
    if not args.background:
        win.show()
    app.setQuitOnLastWindowClosed(not args.background)
    app.aboutToQuit.connect(win.shutdown)
    try:
        return app.exec()
    finally:
        if control is not None:
            control.stop()


if __name__ == "__main__":
    sys.exit(main())
