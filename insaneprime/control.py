"""Jarvis Book Writer controls InsanePrime through this: a small HTTP API on 127.0.0.1 only. InsanePrime writes its
port and a fresh random key to %LOCALAPPDATA%\\InsanePrime\\control.json (readable by this Windows user only) each
time it starts; Jarvis reads that file and sends the key with every call. Jarvis's own yes/no gate decides what may
be done before it calls; InsanePrime records every call it was sent in the game's activity log ("by Jarvis").

    GET  /v1/health                      who is running (no key needed, nothing private)
    POST /v1/call  {"call": ..., "args": {...}}   one of CALLS, with the key as a Bearer token"""
from __future__ import annotations

import hmac
import json
import logging
import os
import secrets
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Optional

from insaneprime import drafts, plan, playtest, work
from insaneprime.paths import home as default_home, installed_commit, private_file
from insaneprime.suggestions import SuggestionBox
from insaneprime.workspace import GameProject, InsanePrimeError, StudioHub, log_activity

log = logging.getLogger(__name__)
PORT = 8781
CONTROL_FILE = "control.json"
MAX_BODY = 1_000_000
READ, CHANGE, OUTSIDE = "read", "change", "outside"


class Controller:
    """Every action Jarvis may ask of InsanePrime. `show(folder)` brings the window up on a game (the window
    connects it through a Qt signal, so it is safe from the server's threads)."""

    def __init__(self, hub: StudioHub, link=None, show: Optional[Callable[[Optional[str]], None]] = None,
                 suggestions: Optional[SuggestionBox] = None):
        self.hub, self.link = hub, link
        self.box = suggestions or SuggestionBox(hub.home, commit=hub.installed_commit)
        self.show = show or (lambda folder: None)
        self.calls: dict[str, tuple[Callable, tuple[str, ...], str]] = {
            "status": (self.status, (), READ),
            "games": (lambda: {"games": self.hub.recent()}, (), READ),
            "game": (self.game, ("game",), READ),
            "plan": (lambda game="": plan.plan(self._g(game)), ("game",), READ),
            "changes": (lambda game="": {"changes": drafts.pending(self._g(game))}, ("game",), READ),
            "change": (self.change, ("game", "draft"), READ),
            "queue": (lambda game="": work.queue(self._g(game)), ("game",), READ),
            "playtests": (lambda game="", limit=5: {"reports": playtest.reports(self._g(game), int(limit))},
                          ("game", "limit"), READ),
            "run_output": (lambda game="", lines=40: self.hub.run_output(self._g(game), int(lines)), ("game", "lines"),
                           READ),
            "show": (self.show_game, ("game",), READ),
            "suggestions": (lambda: {"suggestions": self.box.items()}, (), READ),
            "suggest": (self.suggest, ("text",), CHANGE),
            "new_game": (self.new_game, ("name", "idea", "folder"), CHANGE),
            "tell": (self.tell, ("game", "kind", "text", "title", "priority"), CHANGE),
            "propose_change": (lambda file, content, summary="", game="":
                               drafts.propose(self._g(game), file, content, summary), ("game", "file", "content", "summary"),
                               CHANGE),
            "apply_change": (lambda draft, game="": drafts.apply(self._g(game), draft), ("game", "draft"), CHANGE),
            "reject_change": (lambda draft, game="": drafts.reject(self._g(game), draft), ("game", "draft"), CHANGE),
            "save_plan": (lambda game="": plan.save_plan(self._g(game)), ("game",), CHANGE),
            "open_godot": (lambda game="", scene="": self.hub.open_godot(self._g(game), scene), ("game", "scene"),
                           OUTSIDE),
            "open_app": (lambda app, game="": self.hub.open_app(self._g(game), app), ("game", "app"), OUTSIDE),
            "run_game": (lambda game="": self.hub.run_game(self._g(game)), ("game",), OUTSIDE),
            "check_game": (lambda game="": self.hub.check_game(self._g(game)), ("game",), OUTSIDE),
            "playtest": (lambda game="", seconds=10: playtest.play(self._g(game), self.hub.app_path("godot") or "",
                                                                    int(seconds)), ("game", "seconds"), OUTSIDE),
        }

    def _g(self, game: str = "") -> GameProject:
        return self.hub.find_project(game or "")

    def status(self) -> dict:
        current = self.hub.last_project
        return {"app": "insaneprime", "commit": installed_commit(), "games": self.hub.recent()[:10],
                "apps": self.hub.tools(), "current": current.summary() if current else None,
                "jarvis": self.link.status() if self.link is not None else {"connected": False}}

    def game(self, game: str = "") -> dict:
        p = self._g(game)
        return {**self.hub.status(p), "changes": drafts.pending(p), "tasks": drafts.tasks(p),
                "queue": work.queue(p), "playtest": playtest.latest(p)}

    def change(self, draft: str, game: str = "") -> dict:
        p = self._g(game)
        d = drafts.load(p, draft)
        return {"draft": d["id"], "file": d["file"], "summary": d["summary"], "status": d["status"],
                "diff": drafts.propose_preview(p.root / d["file"], d["content"], d["file"])}

    def show_game(self, game: str = "") -> dict:
        folder = str(self._g(game).root) if game else None
        self.show(folder)
        return {"ok": True, "shown": folder or "window"}

    def new_game(self, name: str, idea: str = "", folder: str = "") -> dict:
        p = self.hub.create(name, idea, folder)
        self.show(str(p.root))
        return {"ok": True, **p.summary()}

    def suggest(self, text: str) -> dict:
        """A suggestion for InsanePrime itself, sent to the self-improver on GitHub (kept and sent later if offline)."""
        item = self.box.add(text)
        synced = self.box.sync()
        mine = next((i for i in synced.get("items", []) if i["id"] == item["id"]), item)
        return {"ok": True, "suggestion": mine, "sent": mine["state"] != "unsent",
                "why": "" if synced.get("ok") else synced.get("why", "")}

    def tell(self, text: str, kind: str = "task", title: str = "", priority: str = "normal", game: str = "") -> dict:
        return work.enqueue(self._g(game), kind, text, title, priority)

    def call(self, name: str, args: Optional[dict] = None, by: str = "Jarvis") -> dict:
        if name not in self.calls:
            return {"ok": False, "error": f"InsanePrime has no {name!r}; it has {', '.join(sorted(self.calls))}"}
        fn, allowed, level = self.calls[name]
        args = dict(args or {})
        extra = sorted(set(args) - set(allowed))
        if extra:
            return {"ok": False, "error": f"{name} doesn't take {', '.join(extra)}"}
        try:
            out = fn(**args)
        except TypeError as exc:
            return {"ok": False, "error": f"{name}: {exc}"}
        except (InsanePrimeError, OSError) as exc:
            return {"ok": False, "error": str(exc)}
        if level != READ:
            try:
                p = self._g(args.get("game", "")) if name not in ("new_game", "suggest") else None
                if p is not None:
                    log_activity(p.root, f"jarvis_{name}", True, f"by {by}")
            except InsanePrimeError:
                pass
        return out if isinstance(out, dict) else {"ok": True, "result": out}


class _Server(ThreadingHTTPServer):
    """On Windows SO_REUSEADDR lets a second program bind the same port and take calls: ask for the port alone."""
    allow_reuse_address = not sys.platform.startswith("win")

    def server_bind(self) -> None:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class ControlServer:
    def __init__(self, controller: Controller, home: Optional[Path] = None, port: int = PORT):
        self.controller = controller
        self.home = Path(home) if home else default_home()
        self.requested_port = port
        self.token = secrets.token_urlsafe(32)
        self.port: Optional[int] = None
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    @property
    def file(self) -> Path:
        return self.home / CONTROL_FILE

    def start(self) -> int:
        handler = _handler(self)
        try:
            self._server = _Server(("127.0.0.1", self.requested_port), handler)
        except OSError:  # the usual port is taken: any free one, and control.json says which
            self._server = _Server(("127.0.0.1", 0), handler)
        self._server.daemon_threads = True
        self.port = self._server.server_address[1]
        private_file(self.file, json.dumps({"port": self.port, "token": self.token, "pid": os.getpid()}))
        self._thread = threading.Thread(target=self._server.serve_forever, name="insaneprime-control", daemon=True)
        self._thread.start()
        return self.port

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        try:
            if json.loads(self.file.read_text(encoding="utf-8")).get("token") == self.token:
                self.file.unlink()
        except (OSError, ValueError):
            pass


def _handler(server: ControlServer):
    class Handler(BaseHTTPRequestHandler):
        timeout = 15  # a connection that never finishes its request doesn't keep a thread forever
        def log_message(self, fmt, *args):  # no request lines on the console
            pass

        def _json(self, code: int, data: dict) -> None:
            body = json.dumps(data, default=str).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path.split("?")[0] == "/v1/health":
                return self._json(200, {"app": "insaneprime", "ok": True, "pid": os.getpid()})
            return self._json(404, {"ok": False, "error": "not found"})

        def do_POST(self):
            if self.path.split("?")[0] != "/v1/call":
                return self._json(404, {"ok": False, "error": "not found"})
            if self.headers.get("Origin"):  # web pages may not drive InsanePrime
                return self._json(403, {"ok": False, "error": "browsers may not call InsanePrime"})
            auth = self.headers.get("Authorization", "")
            if not (auth.startswith("Bearer ") and hmac.compare_digest(auth[7:].strip(), server.token)):
                return self._json(401, {"ok": False, "error": "wrong or missing key"})
            try:
                size = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                size = -1
            if not 0 < size <= MAX_BODY:
                return self._json(400, {"ok": False, "error": "send a JSON body up to 1 MB"})
            try:
                body = json.loads(self.rfile.read(size).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                return self._json(400, {"ok": False, "error": "the body isn't JSON"})
            if not isinstance(body, dict) or not isinstance(body.get("call"), str) or \
                    not isinstance(body.get("args", {}), dict):
                return self._json(400, {"ok": False, "error": 'send {"call": name, "args": {...}}'})
            try:
                out = server.controller.call(body["call"], body.get("args") or {})
            except Exception as exc:  # never kill the server thread; Jarvis sees what went wrong
                log.exception("insaneprime control %s failed", body["call"])
                out = {"ok": False, "error": f"{body['call']} failed: {exc}"}
            return self._json(200, out)
    return Handler
