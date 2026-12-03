"""Speech in and out for the Talk to Jarvis tab. Listening uses Windows' own speech recognition (System.Speech,
offline, free) through listen.ps1, started with an argument list and no window; its JSON lines come back on a
reader thread. Speaking uses Qt's text-to-speech (Windows' voices). Without Windows or a recognizer, `available()`
says why and the tab still works by typing."""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Callable, Optional

log = logging.getLogger(__name__)
HELPER = Path(__file__).resolve().parent / "listen.ps1"
MIN_CONFIDENCE = 0.35


def powershell() -> Optional[str]:
    root = os.environ.get("SystemRoot") or r"C:\Windows"
    built_in = Path(root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if sys.platform.startswith("win") and built_in.is_file():
        return str(built_in)
    return shutil.which("powershell") or shutil.which("pwsh")


class SpeechListener:
    """`start(once)` listens for one phrase (Talk) or until `stop()` (Keep listening). Events, on the reader
    thread: on_event({"ready"} | {"heard", "confidence"} | {"unclear"} | {"error"} | {"stopped"})."""

    def __init__(self, on_event: Callable[[dict], None], exe: Optional[str] = None, script: Path = HELPER,
                 popen: Callable = subprocess.Popen, platform: str = sys.platform, culture: str = "en-US"):
        self.on_event = on_event
        self.exe = exe if exe is not None else powershell()
        self.script, self._popen, self.platform, self.culture = Path(script), popen, platform, culture
        self._proc = None
        self._lock = threading.Lock()

    def available(self) -> tuple[bool, str]:
        if not self.platform.startswith("win"):
            return False, "Talking needs Windows speech recognition; type to Jarvis instead."
        if not self.exe:
            return False, "Windows PowerShell wasn't found, so InsanePrime can't listen; type to Jarvis instead."
        if not self.script.is_file():
            return False, f"{self.script.name} is missing from InsanePrime; reinstall it."
        return True, ""

    @property
    def listening(self) -> bool:
        p = self._proc
        return p is not None and p.poll() is None

    def args(self, once: bool) -> list[str]:
        a = [self.exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(self.script),
             "-Culture", self.culture]
        return a + (["-Once"] if once else [])

    def start(self, once: bool = True) -> bool:
        ok, why = self.available()
        if not ok:
            self.on_event({"error": why})
            return False
        with self._lock:
            if self.listening:
                return True
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            try:
                proc = self._popen(self.args(once), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                                   creationflags=flags)
            except OSError as exc:
                self.on_event({"error": f"couldn't start listening: {exc}"})
                return False
            self._proc = proc
        threading.Thread(target=self._read, args=(proc,), name="insaneprime-listen", daemon=True).start()
        return True

    def _read(self, proc) -> None:
        try:
            for line in proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except ValueError:
                    log.debug("listen.ps1: %s", line[:200])
                    continue
                if not isinstance(ev, dict):
                    continue
                if "heard" in ev:
                    text = str(ev.get("heard") or "").strip()
                    conf = float(ev.get("confidence") or 0)
                    ev = {"heard": text, "confidence": conf} if text and conf >= MIN_CONFIDENCE else {"unclear": True}
                self.on_event(ev)
        except (OSError, ValueError) as exc:
            self.on_event({"error": f"listening stopped: {exc}"})
        finally:
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            with self._lock:
                if self._proc is proc:
                    self._proc = None
            self.on_event({"stopped": True})

    def stop(self) -> None:
        with self._lock:
            proc, self._proc = self._proc, None
        if proc is None or proc.poll() is not None:
            return
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()


class Speaker:
    """Jarvis's spoken replies through Qt text-to-speech; silent (and says so) when no voice engine is there."""

    def __init__(self, engine=None):
        self.engine = engine
        self.why = ""
        if engine is None:
            try:
                from PyQt6.QtTextToSpeech import QTextToSpeech
                self.engine = QTextToSpeech()
                if not self.engine.availableVoices():
                    self.engine, self.why = None, "no text-to-speech voice is installed"
            except Exception as exc:  # the Qt module or its plugin is missing: replies stay written only
                self.engine, self.why = None, f"text-to-speech isn't available ({exc.__class__.__name__})"

    @property
    def ready(self) -> bool:
        return self.engine is not None

    def say(self, text: str) -> bool:
        if not self.engine or not (text or "").strip():
            return False
        self.engine.stop()
        self.engine.say(text)
        return True

    def stop(self) -> None:
        if self.engine:
            self.engine.stop()
