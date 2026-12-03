import json
import socket
import subprocess
import threading
import time
import sys
from pathlib import Path
import pytest
from insaneprime.gamewindow import GameRun
from insaneprime.workspace import StudioHub
from tests.test_insaneprime import needs_godot, GODOT

def test_gamerun_cli_args(tmp_path):
    run = GameRun("godot.exe", tmp_path)
    
    import insaneprime.gamewindow
    original_popen = insaneprime.gamewindow.subprocess.Popen
    captured_args = []
    def mock_popen(args, **kwargs):
        captured_args.append(args)
        return original_popen([sys.executable, "-c", "pass"])

    insaneprime.gamewindow.subprocess.Popen = mock_popen
    try:
        run.start(windowed=True, resolution=(1024, 768))
        run.stop()
    finally:
        insaneprime.gamewindow.subprocess.Popen = original_popen
    
    args = captured_args[0]
    assert "godot.exe" in args
    assert "--windowed" in args
    assert "--viewport-width" in args
    assert "1024" in args
    assert "--viewport-height" in args
    assert "768" in args
    assert "--rendering-method" in args
    assert "gl_compatibility" in args
    assert "--insaneprime-port" in args
    assert "--insaneprime-token" in args

def test_gamerun_communication(tmp_path):
    fake_godot = tmp_path / "fake_godot.py"
    fake_godot.write_text("""
import sys
import socket
import json
import time

args = sys.argv
port = 0
token = ""
for i in range(len(args)):
    if args[i] == "--insaneprime-port":
        port = int(args[i+1])
    if args[i] == "--insaneprime-token":
        token = args[i+1]

if port > 0:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.connect(('127.0.0.1', port))
    s.sendall((json.dumps({"token": token}) + "\\n").encode())
    
    buffer = b""
    while True:
        try:
            data = s.recv(1024)
            if not data: break
            buffer += data
            while b"\\n" in buffer:
                line, buffer = buffer.split(b"\\n", 1)
                cmd = json.loads(line.decode())
                resp = {"ok": True, "id": cmd.get("id"), "echo": cmd["command"]}
                s.sendall((json.dumps(resp) + "\\n").encode())
        except:
            break
    s.close()
""", encoding="utf-8")

    run = GameRun(sys.executable, tmp_path)
    
    import insaneprime.gamewindow
    original_popen = insaneprime.gamewindow.subprocess.Popen
    def mock_popen(args, **kwargs):
        new_args = [args[0], str(fake_godot)] + args[1:]
        return original_popen(new_args, **kwargs)
    
    insaneprime.gamewindow.subprocess.Popen = mock_popen
    try:
        run.start()
        deadline = time.time() + 10
        while time.time() < deadline and not run._conn:
            time.sleep(0.1)
        
        assert run._conn is not None
        assert run.is_running()
        
        results = []
        def call_cmd(name):
            results.append(run.command(name))
            
        t1 = threading.Thread(target=call_cmd, args=("cmd1",))
        t2 = threading.Thread(target=call_cmd, args=("cmd2",))
        t1.start()
        t2.start()
        t1.join()
        t2.join()
        
        assert len(results) == 2
        echoes = [r["echo"] for r in results if r]
        assert "cmd1" in echoes
        assert "cmd2" in echoes
    finally:
        insaneprime.gamewindow.subprocess.Popen = original_popen
        run.stop()

@needs_godot
def test_bridge_integration(tmp_path):
    hub = StudioHub(tmp_path / "jarvis", default_parent=tmp_path / "games")
    p = hub.create("BridgeTest")
    
    run = GameRun(GODOT, p.game_dir)
    run.start(headless=True)
    
    try:
        deadline = time.time() + 20
        while time.time() < deadline and not run._conn:
            time.sleep(0.1)
        
        if not run._conn:
            pytest.fail("Godot bridge didn't connect")
            
        resp = run.command("where")
        assert resp and resp["ok"]
        assert "pos" in resp
        assert "scene" in resp
        
        resp = run.command("pause")
        assert resp and resp["ok"]
        
        resp = run.command("resume")
        assert resp and resp["ok"]
    finally:
        run.stop()