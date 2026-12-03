import json
import logging
import socket
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Optional, Dict, Any

log = logging.getLogger(__name__)

class GameRun:
    """Manages a running Godot game process and its TCP bridge."""
    def __init__(self, godot_exe: str, project_dir: Path):
        self.godot_exe = godot_exe
        self.project_dir = project_dir
        self.token = uuid.uuid4().hex
        self.process: Optional[subprocess.Popen] = None
        self.port: Optional[int] = None
        self._server: Optional[socket.socket] = None
        self._conn: Optional[socket.socket] = None
        self._lock = threading.Lock()
        self._seq = 0
        self._pending: Dict[int, tuple[threading.Event, Optional[Dict[str, Any]]]] = {}
        self._closed = False
        self._reader_thread: Optional[threading.Thread] = None

    def start(self, windowed: bool = True, resolution: tuple = (1280, 720), headless: bool = False):
        self.stop()
        self._closed = False
        
        self._server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server.bind(('127.0.0.1', 0))
        self._server.listen(1)
        self.port = self._server.getsockname()[1]
        
        args = [
            self.godot_exe,
            "--path", str(self.project_dir),
            "--rendering-method", "gl_compatibility",
        ]
        if headless:
            args.append("--headless")
        elif windowed:
            # As per instruction: Godot 4 uses --viewport-width and --viewport-height
            args.extend([
                "--windowed",
                "--viewport-width", str(resolution[0]),
                "--viewport-height", str(resolution[1])
            ])
        
        args.extend([
            "--",
            "--insaneprime-port", str(self.port),
            "--insaneprime-token", self.token
        ])
        
        log.info("Starting game: %s", args)
        self.process = subprocess.Popen(args, cwd=str(self.project_dir))
        
        self._reader_thread = threading.Thread(target=self._listen, name="gamewindow-bridge", daemon=True)
        self._reader_thread.start()

    def _listen(self):
        self._server.settimeout(20)
        try:
            conn, addr = self._server.accept()
            
            # Verify token
            buffer = b""
            verified = False
            deadline = time.time() + 10
            while time.time() < deadline:
                try:
                    data = conn.recv(1024)
                    if not data: break
                    buffer += data
                    if b"\n" in buffer:
                        line, buffer = buffer.split(b"\n", 1)
                        msg = json.loads(line.decode('utf-8'))
                        if msg.get("token") == self.token:
                            verified = True
                            break
                except (socket.error, ValueError):
                    break
            
            if not verified:
                conn.close()
                return

            with self._lock:
                if self._closed:
                    conn.close()
                    return
                self._conn = conn
            
            while not self._closed:
                try:
                    data = conn.recv(4096)
                    if not data:
                        break
                    buffer += data
                    while b"\n" in buffer:
                        line, buffer = buffer.split(b"\n", 1)
                        try:
                            resp = json.loads(line.decode('utf-8'))
                            seq_id = resp.get("id")
                            if seq_id is not None:
                                with self._lock:
                                    if seq_id in self._pending:
                                        event, _ = self._pending[seq_id]
                                        self._pending[seq_id] = (event, resp)
                                        event.set()
                        except (ValueError, UnicodeDecodeError):
                            continue
                except socket.error:
                    break
        except (socket.timeout, socket.error):
            pass
        finally:
            self.stop()

    def command(self, cmd: str, args: Optional[Dict[str, Any]] = None, timeout: float = 5.0) -> Optional[Dict[str, Any]]:
        with self._lock:
            if not self._conn or self._closed:
                return None
            self._seq += 1
            seq_id = self._seq
            event = threading.Event()
            self._pending[seq_id] = (event, None)
            msg = json.dumps({"id": seq_id, "command": cmd, "args": args or {}}) + "\n"
            try:
                self._conn.sendall(msg.encode('utf-8'))
            except socket.error:
                self._pending.pop(seq_id, None)
                return None
        
        if event.wait(timeout):
            with self._lock:
                _, resp = self._pending.pop(seq_id, (None, None))
                return resp
        else:
            with self._lock:
                self._pending.pop(seq_id, None)
            return None

    def stop(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            if self._conn:
                try:
                    self._conn.shutdown(socket.SHUT_RDWR)
                    self._conn.close()
                except OSError:
                    pass
                self._conn = None
            if self._server:
                try:
                    self._server.close()
                except OSError:
                    pass
                self._server = None
            for event, _ in self._pending.values():
                event.set()
            self._pending.clear()
        
        if self.process:
            try:
                self.process.terminate()
                self.process.wait(timeout=2)
            except (subprocess.TimeoutExpired, OSError):
                try:
                    self.process.kill()
                except OSError:
                    pass
            self.process = None

    def is_running(self) -> bool:
        return self.process is not None and self.process.poll() is None