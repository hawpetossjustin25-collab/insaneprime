"""The InsanePrime program: one window per Windows user. Opening the desktop icon again brings the running window
up instead of starting a second copy. It also starts the local control API so Jarvis Book Writer can work it."""
from __future__ import annotations

import argparse
import getpass
import json
import logging
import sys
import threading
import time
from pathlib import Path
from typing import Optional

from PyQt6.QtCore import QByteArray, QObject, QTimer, pyqtSignal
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
    # Windows pipes drop what the running InsanePrime hasn't read yet once this end closes: wait for its "ok".
    deadline = time.monotonic() + WAIT_MS / 1000
    while b"ok" not in bytes(sock.peek(64)) and time.monotonic() < deadline:
        sock.waitForReadyRead(100)
    sock.disconnectFromServer()
    return True


class MainWindow(QMainWindow):
    show_requested = pyqtSignal(str)  # a game folder, or "" for just the window; safe to emit from any thread

    def __init__(self, hub: StudioHub, link: Optional[JarvisLink] = None, ask=None, controller=None):
        super().__init__()
        self.setWindowTitle(TITLE)
        self.setWindowIcon(QIcon(str(ICON)))
        self.resize(1280, 800)
        self.hub = hub
        self.studio = InsanePrimeTab(hub, self, ask=ask, link=link, controller=controller)
        self.setCentralWidget(self.studio)
        self.show_requested.connect(self.bring_up)
        self._server: Optional[QLocalServer] = None
        self._socks: set[QLocalSocket] = set()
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
            if sock is None:
                break
            self._socks.add(sock)
            sock.readyRead.connect(lambda s=sock: self._read(s))
            sock.disconnected.connect(lambda s=sock: self._drop(s))
            if sock.bytesAvailable():
                self._read(sock)

    def _read(self, sock: QLocalSocket) -> None:
        # Qt slots must never raise (PyQt would end the program), and a socket can be gone by its last signal.
        try:
            lines = []
            while sock.canReadLine():
                lines.append(bytes(sock.readLine()))
            connected = sock.state() == QLocalSocket.LocalSocketState.ConnectedState
        except RuntimeError:
            self._socks.discard(sock)
            return
        for line in lines:
            try:
                msg = json.loads(line.decode("utf-8"))
            except ValueError:
                continue
            if not isinstance(msg, dict):
                continue
            if connected:
                try:
                    sock.write(b"ok\n")
                    sock.flush()
                except RuntimeError:
                    pass
            if msg.get("show"):
                self.bring_up(str(msg.get("game") or ""))

    def _drop(self, sock: QLocalSocket) -> None:
        self._read(sock)
        self._socks.discard(sock)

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


def self_check() -> int:
    """Imports everything and builds the real window on a scratch home: a broken update fails here, not on screen."""
    import tempfile
    with tempfile.TemporaryDirectory(prefix="insaneprime-check-") as tmp:
        win = MainWindow(StudioHub(Path(tmp)), JarvisLink())
        win.studio.shutdown()
        win.deleteLater()
    print("InsanePrime self-check ok")
    return 0


class AutoUpdates(QObject):
    """Installed copies look for a new preview 2 minutes after start and then every 4 hours, download, test and stage
    it off the window thread (updater.Updater), and confirm a good start of a fresh update after CONFIRM_MS."""
    FIRST_MS = 2 * 60 * 1000
    EVERY_MS = 4 * 3600 * 1000
    CONFIRM_MS = 60 * 1000
    finished = pyqtSignal(dict)

    def __init__(self, hub: StudioHub, win: MainWindow, app_dir: Optional[Path] = None):
        super().__init__(win)
        from insaneprime import updater
        from insaneprime.paths import app_root
        self.hub, self.win = hub, win
        self.app_dir = Path(app_dir) if app_dir else app_root()
        self.root = updater.install_root(self.app_dir)
        self._busy = threading.Lock()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.round)
        self.finished.connect(win.studio.show_auto_update)
        win.studio.auto_update_box.toggled.connect(self.switched)

    def start(self) -> bool:
        if self.root is None:
            return False
        QTimer.singleShot(self.CONFIRM_MS, self.confirm)  # a version already in trial is confirmed even when off
        if not self.hub.settings().get("auto_update", True):
            return False
        QTimer.singleShot(self.FIRST_MS, self.round)
        self.timer.start(self.EVERY_MS)
        return True

    def switched(self, on: bool) -> None:
        if self.root is None:
            return
        from insaneprime import launcher
        if not on:
            self.timer.stop()
            launcher.discard_staged(self.root)
        elif not self.timer.isActive():
            QTimer.singleShot(self.FIRST_MS, self.round)
            self.timer.start(self.EVERY_MS)

    def confirm(self) -> bool:
        from insaneprime import launcher
        return launcher.confirm(self.root, self.app_dir)

    def round(self) -> bool:
        if not self.hub.settings()["auto_update"] or not self._busy.acquire(blocking=False):
            return False

        def work():
            from insaneprime import updater
            try:
                up = updater.Updater(self.root, self.hub.home, self.hub.installed_commit(),
                                     **({"get": self.hub.fetch} if self.hub.fetch else {}))
                result = up.step()
            except Exception as exc:  # a failed round is reported, never fatal
                log.exception("update round failed")
                result = {"state": "failed", "error": repr(exc)}
            finally:
                self._busy.release()
            if not self.hub.settings()["auto_update"]:  # switched off while this round was staging
                from insaneprime import launcher
                if launcher.discard_staged(self.root):
                    result = launcher.read_state(self.root)
            self.finished.emit(result)
        threading.Thread(target=work, name="insaneprime-updates", daemon=True).start()
        return True


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="insaneprime", description=TITLE)
    ap.add_argument("--game", default="", help="a game folder to open")
    ap.add_argument("--background", action="store_true", help="start without showing the window (for Jarvis)")
    ap.add_argument("--no-control", action="store_true", help="don't start the control API for Jarvis")
    ap.add_argument("--self-check", action="store_true", help="build the window with a scratch home and exit 0 "
                    "(the launcher runs this before keeping an update)")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = QApplication.instance() or QApplication(sys.argv[:1])
    if args.self_check:
        return self_check()
    app.setApplicationName(TITLE)
    name = instance_name()
    game = str(Path(args.game).expanduser()) if args.game else ""
    if hand_off(name, {"show": not args.background, "game": game}):
        return 0
    home = default_home()
    hub = StudioHub(home)
    link = JarvisLink()
    controller = Controller(hub, link)
    win = MainWindow(hub, link, controller=controller)
    controller.show = lambda folder: win.show_requested.emit(folder or "")
    win.listen(name)
    control = None
    if not args.no_control:
        control = ControlServer(controller, home)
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
    auto = AutoUpdates(hub, win)
    auto.start()
    try:
        return app.exec()
    finally:
        if control is not None:
            control.stop()


if __name__ == "__main__":
    sys.exit(main())
