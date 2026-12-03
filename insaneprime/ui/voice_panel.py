"""The Talk to Jarvis tab: say or type what you want and Jarvis runs InsanePrime for you (voice/agent.py). Talk
listens for one phrase; Keep listening listens until it's unticked and only acts on phrases that start with
"Jarvis" (or a yes/no right after he asked). Anything that changes a file or starts a program waits for Yes."""
from __future__ import annotations

import html
import logging
import threading
import time
from typing import Callable, Optional

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTextBrowser, QVBoxLayout,
                             QWidget)

from insaneprime.voice import intents
from insaneprime.voice.agent import VoiceAgent
from insaneprime.voice.speech import Speaker, SpeechListener

log = logging.getLogger(__name__)
ANSWER_S = 30  # Keep listening: a bare yes/no counts this long after Jarvis asked


class _Relay(QObject):
    speech = pyqtSignal(object)   # a listener event (from its reader thread)
    reply = pyqtSignal(object)    # the agent's reply (from a worker thread)


class VoicePanel(QWidget):
    acted = pyqtSignal()  # an action changed something: the studio refreshes

    def __init__(self, agent: VoiceAgent, parent=None, speaker: Optional[Speaker] = None,
                 listener: Optional[Callable[[Callable[[dict], None]], SpeechListener]] = None):
        super().__init__(parent)
        self.agent = agent
        self.relay = _Relay(self)
        self.relay.speech.connect(self._on_speech)
        self.relay.reply.connect(self._done)
        self.listener = (listener or SpeechListener)(self.relay.speech.emit)
        self.speaker = speaker if speaker is not None else Speaker()
        self._busy = False
        self._closed = False
        self._asked_at = 0.0
        self._deaf_until = 0.0

        lay = QVBoxLayout(self)
        self.status = QLabel()
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        self.log = QTextBrowser()
        self.log.setOpenExternalLinks(False)
        lay.addWidget(self.log, 1)
        ask = QHBoxLayout()
        self.waiting_label = QLabel()
        self.waiting_label.setWordWrap(True)
        self.yes_btn = QPushButton("Yes, do it")
        self.no_btn = QPushButton("No")
        self.yes_btn.clicked.connect(lambda: self.confirm(True))
        self.no_btn.clicked.connect(lambda: self.confirm(False))
        ask.addWidget(self.waiting_label, 1)
        ask.addWidget(self.yes_btn)
        ask.addWidget(self.no_btn)
        lay.addLayout(ask)
        row = QHBoxLayout()
        self.text = QLineEdit()
        self.text.setPlaceholderText("Tell Jarvis what to do, e.g. \"make a new game called Pirate Cove about sword "
                                     "fights\" or \"play-test it\"")
        self.text.returnPressed.connect(lambda: self.send())
        self.send_btn = QPushButton("Send")
        self.send_btn.clicked.connect(lambda: self.send())
        self.talk_btn = QPushButton("Talk")
        self.talk_btn.clicked.connect(self.talk)
        row.addWidget(self.text, 1)
        row.addWidget(self.send_btn)
        row.addWidget(self.talk_btn)
        lay.addLayout(row)
        opts = QHBoxLayout()
        self.keep_box = QCheckBox("Keep listening (start with \"Jarvis\")")
        self.keep_box.toggled.connect(self.keep_listening)
        self.speak_box = QCheckBox("Say replies out loud")
        self.speak_box.setChecked(self.speaker.ready)
        self.speak_box.setEnabled(self.speaker.ready)
        if not self.speaker.ready:
            self.speak_box.setToolTip(self.speaker.why)
        opts.addWidget(self.keep_box)
        opts.addWidget(self.speak_box)
        opts.addStretch(1)
        lay.addLayout(opts)

        ok, why = self.listener.available()
        self.talk_btn.setEnabled(ok)
        self.keep_box.setEnabled(ok)
        self._set_status(why or "Press Talk and say what you want, or type it. Say \"help\" to hear what I can do.")
        self._show_waiting()

    # ---- requests -----------------------------------------------------------------------------------------
    def send(self, text: Optional[str] = None) -> bool:
        said = (self.text.text() if text is None else text).strip()
        if not said or self._closed:
            return False
        if self._busy:
            self._set_status("Jarvis is still working on the last request.")
            return False
        if text is None:
            self.text.clear()
        self._busy = True
        self.send_btn.setEnabled(False)
        self._add("You", said)
        self._set_status("Jarvis is thinking...")

        def work() -> None:
            try:
                out = self.agent.handle(said)
            except Exception as exc:  # shown in the tab, never raised on the worker thread
                log.exception("voice request failed")
                out = {"heard": said, "say": f"Something went wrong: {exc}", "ran": [], "waiting": [],
                       "changed": False}
            if not self._closed:
                self.relay.reply.emit(out)
        # Not a daemon: closing the studio waits for a running action, so a Godot check can still put a broken file back.
        threading.Thread(target=work, name="insaneprime-voice").start()
        return True

    def confirm(self, yes: bool) -> bool:
        if self._busy or not self.agent.waiting():
            return False
        return self.send("yes" if yes else "no")

    def _done(self, out: dict) -> None:
        self._busy = False
        self.send_btn.setEnabled(True)
        if self._closed:
            return
        say = out.get("say") or ""
        self._add("Jarvis", say)
        for r in out.get("ran") or []:
            if r["call"] == "run_output" and isinstance(r.get("result"), dict) and r["result"].get("output"):
                self.log.append("<pre>" + html.escape("\n".join(r["result"]["output"][-20:])) + "</pre>")
        if out.get("waiting"):
            self._asked_at = time.monotonic()
        self._show_waiting()
        ask = 'Say "Jarvis, yes" or "no", or press a button.' if self.keep_box.isChecked() else \
            "Say yes or no, or press a button."
        self._set_status(ask if out.get("waiting") else "Ready.")
        if self.speak_box.isChecked() and self.speaker.say(say):
            self._deaf_until = time.monotonic() + 0.5 + 0.42 * len(say.split())  # don't hear Jarvis's own voice
        if out.get("changed"):
            self.acted.emit()

    # ---- listening ----------------------------------------------------------------------------------------
    def talk(self) -> bool:
        if self.keep_box.isChecked() or self._closed:
            return False
        self.speaker.stop()
        self._deaf_until = 0.0
        if self.listener.start(once=True):
            self.talk_btn.setEnabled(False)
            self._set_status("Listening... say what you want.")
            return True
        return False

    def keep_listening(self, on: bool) -> None:
        if on:
            self.talk_btn.setEnabled(False)
            if self.listener.start(once=False):
                self._set_status("Listening. Start with \"Jarvis\", like \"Jarvis, run my game\" or \"Jarvis, yes\".")
            else:
                self.keep_box.setChecked(False)
        else:
            self.listener.stop()
            self.talk_btn.setEnabled(self.listener.available()[0])
            self._set_status("Stopped listening.")

    def _on_speech(self, ev: dict) -> None:
        if self._closed:
            return
        keep = self.keep_box.isChecked()
        if "error" in ev:
            if keep:
                self.keep_box.setChecked(False)
            self._set_status(ev["error"])
            return
        if "ready" in ev:
            return
        if "stopped" in ev:
            if keep:  # the helper ended by itself (the microphone went away): try once more
                if not self.listener.start(once=False):
                    self.keep_box.setChecked(False)
            else:
                self.talk_btn.setEnabled(self.listener.available()[0])
            return
        if "unclear" in ev:
            if not keep:
                self._set_status("I didn't catch that. Press Talk and try again, or type it.")
            return
        heard = ev.get("heard", "")
        if time.monotonic() < self._deaf_until:
            return
        woke, rest = intents.strip_wake(heard)
        if not keep:
            self.send(rest or heard)
            return
        if woke and rest:
            self.send(rest)
        elif self.agent.waiting() and time.monotonic() - self._asked_at < ANSWER_S and intents.answer(heard) is False:
            # A bare "no" from anyone is safe; a yes, or a new command after "wait", has to start with "Jarvis".
            self.send("no" if intents.after_no(heard) else heard)

    # ---- view ---------------------------------------------------------------------------------------------
    def _add(self, who: str, text: str) -> None:
        colour = "#1f4e8c" if who == "Jarvis" else "#333"
        self.log.append(f"<p><b style='color:{colour}'>{html.escape(who)}:</b> {html.escape(text)}</p>")

    def _show_waiting(self) -> None:
        waiting = self.agent.waiting()
        self.waiting_label.setText(("Waiting for your yes: " + "; then ".join(waiting)) if waiting else "")
        self.yes_btn.setEnabled(bool(waiting))
        self.no_btn.setEnabled(bool(waiting))

    def _set_status(self, text: str) -> None:
        self.status.setText(html.escape(text))

    def shutdown(self) -> None:
        self._closed = True
        self.listener.stop()
        self.speaker.stop()
