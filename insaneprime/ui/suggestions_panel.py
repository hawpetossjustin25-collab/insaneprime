"""The Suggestions tab: write an idea for InsanePrime itself and send it to the self-improver on GitHub. The list
shows each suggestion's state (waiting to send, waiting for the self-improver, built and shipped) and opens its
GitHub page on a double-click. Sending and reading back run on a worker thread, after every new suggestion, when
the tab is shown and every few minutes, so one typed offline goes out by itself later."""
from __future__ import annotations

import html
import logging
import threading
from typing import Callable, Optional

from PyQt6.QtCore import QObject, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton,
                             QVBoxLayout, QWidget)

from insaneprime.suggestions import DONE, MAX_CHARS, SENT, UNSENT, SuggestionBox
from insaneprime.workspace import InsanePrimeError

log = logging.getLogger(__name__)
ROLE = Qt.ItemDataRole.UserRole
SYNC_MS = 10 * 60 * 1000


class _Relay(QObject):
    done = pyqtSignal(object)  # a sync's result (or an Exception)


class SuggestionsPanel(QWidget):
    def __init__(self, box: SuggestionBox, parent=None,
                 open_url: Optional[Callable[[str], object]] = None, sync_ms: int = SYNC_MS):
        super().__init__(parent)
        self.box = box
        self.open_url = open_url or (lambda url: QDesktopServices.openUrl(QUrl(url)))
        self._closed = False
        self._running = False
        self._again: Optional[bool] = None  # a sync asked for mid-sync runs right after (True: with sign-in)
        self.relay = _Relay(self)
        self.relay.done.connect(self._finished)
        lay = QVBoxLayout(self)
        intro = QLabel("Suggest something for InsanePrime itself (not for one game). It goes to the self-improver on "
                       "GitHub, which builds it, runs every test, and ships it to this program as an automatic update.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self.text = QPlainTextEdit()
        self.text.setPlaceholderText("For example: add a button that makes a day/night cycle in my game")
        self.text.setMaximumHeight(90)
        lay.addWidget(self.text)
        row = QHBoxLayout()
        self.send_btn = QPushButton("Send suggestion")
        self.send_btn.clicked.connect(lambda: self.send())
        self.sign_in_btn = QPushButton("Sign in to GitHub")
        self.sign_in_btn.clicked.connect(self.sign_in)
        self.sign_in_btn.setVisible(False)
        self.check_btn = QPushButton("Check now")
        self.check_btn.clicked.connect(lambda: self.sync())
        self.remove_btn = QPushButton("Take back selected")
        self.remove_btn.clicked.connect(self.remove_selected)
        for b in (self.send_btn, self.sign_in_btn, self.check_btn, self.remove_btn):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.status)
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(self._open)
        lay.addWidget(self.list, 1)
        self._timer = QTimer(self)
        self._timer.setInterval(sync_ms)
        self._timer.timeout.connect(lambda: self.sync())
        self._timer.start()
        self.show_items(self.box.items())

    # ---- actions
    def send(self, text: Optional[str] = None) -> bool:
        text = self.text.toPlainText() if text is None else text
        try:
            self.box.add(text)
        except InsanePrimeError as exc:
            self._say(str(exc), error=True)
            return False
        self.text.clear()
        self.show_items(self.box.items())
        self._say("Saved. Sending it to the self-improver...")
        self.sync()
        return True

    def sign_in(self) -> bool:
        self._say("A GitHub sign-in window is opening. Sign in there and click Authorize.")
        return self.sync(interactive=True)

    def remove_selected(self) -> bool:
        item = self.list.currentItem()
        if item is None:
            self._say("Click a suggestion that hasn't been sent yet first.", error=True)
            return False
        try:
            done = self.box.remove(item.data(ROLE)["id"])
        except InsanePrimeError as exc:
            self._say(str(exc), error=True)
            return False
        self.show_items(self.box.items())
        if done.get("pending"):
            self._say("Taken back. It may have reached GitHub already, so the next check closes it there.")
            self.sync()
        else:
            self._say("Taken back.")
        return True

    def sync(self, interactive: bool = False) -> bool:
        if self._closed:
            return False
        if self._running:
            self._again = bool(self._again) or interactive
            return False
        self._running = True
        self.check_btn.setEnabled(False)

        def run() -> None:
            try:
                result = self.box.sync(interactive=interactive)
            except Exception as exc:  # shown in the tab, never raised on a worker thread
                log.exception("suggestions sync failed")
                result = exc
            if not self._closed:
                self.relay.done.emit(result)
        threading.Thread(target=run, name="insaneprime-suggestions", daemon=True).start()
        return True

    def _finished(self, result) -> None:
        self._running = False
        if self._closed:
            return
        self.check_btn.setEnabled(True)
        if isinstance(result, Exception):
            self._say(f"Couldn't check the suggestions: {result}", error=True)
        elif result.get("busy"):
            pass
        else:
            self.sign_in_btn.setVisible(not result.get("signed_in", True))
            if not result.get("ok"):
                self._say(result.get("why", "Couldn't reach GitHub."), error=True)
            else:
                parts = []
                if result.get("sent"):
                    parts.append(f"Sent {result['sent']} to the self-improver.")
                if result.get("finished"):
                    parts.append(f"{result['finished']} built and shipped.")
                self._say(" ".join(parts) or "Up to date with GitHub.")
            self.show_items(result.get("items") or self.box.items())
        if self._again is not None:
            again, self._again = self._again, None
            self.sync(interactive=again)

    # ---- showing
    def show_items(self, items: list[dict]) -> None:
        current = self.list.currentItem().data(ROLE)["id"] if self.list.currentItem() else None
        self.list.clear()
        for i in items:
            first = i["text"].splitlines()[0]
            num = f" #{i['issue']}" if i.get("issue") else ""
            row = QListWidgetItem(f"[{i['words']}{num}] {first[:120]}")
            tip = i["text"][:MAX_CHARS] + (f"\n\nLast problem: {i['error']}" if i.get("error") else "")
            if i.get("url"):
                tip += "\n\nDouble-click to open it on GitHub."
            row.setToolTip(tip)
            row.setData(ROLE, i)
            if i["state"] == DONE:
                row.setForeground(Qt.GlobalColor.darkGreen)
            elif i["state"] == UNSENT and i.get("error"):
                row.setForeground(Qt.GlobalColor.darkRed)
            self.list.addItem(row)
            if i["id"] == current:
                self.list.setCurrentItem(row)
        waiting = sum(1 for i in items if i["state"] in (UNSENT, SENT))
        self.remove_btn.setEnabled(any(i["state"] == UNSENT for i in items))
        self.setToolTip(f"{waiting} suggestion(s) waiting" if waiting else "")

    def _say(self, text: str, error: bool = False) -> None:
        color = "#b00020" if error else "#1b5e20"
        self.status.setText(f"<span style='color:{color}'>{html.escape(text)}</span>")

    def _open(self, item: QListWidgetItem) -> None:
        url = (item.data(ROLE) or {}).get("url")
        if url:
            self.open_url(url)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.sync()

    def shutdown(self) -> None:
        self._closed = True
        self._timer.stop()
