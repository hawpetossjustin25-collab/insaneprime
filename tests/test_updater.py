"""Automatic updates: download, SHA-256, tests on this computer, staging, the launcher's swap, self-check and roll
back, and that games, settings and keys are never touched."""
from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path

import pytest

from insaneprime import launcher, updater, updates
from test_insaneprime_work import FakeGitHub

NEW = "b" * 40
OLD = "a" * 40


def package(files=None, top="InsanePrime-bbbbbbbbbbbb") -> bytes:
    files = files or {"insaneprime/__main__.py": "print('new')\n", "insaneprime/launcher.py": "# new launcher\n",
                      "requirements.txt": "PyQt6\n", "requirements-dev.txt": "-r requirements.txt\npytest\n"}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in files.items():
            z.writestr(f"{top}/{name}" if top else name, text)
    return buf.getvalue()


class Release(FakeGitHub):
    def __init__(self, pkg: bytes, sha=None, **kw):
        sha = sha or hashlib.sha256(pkg).hexdigest()
        super().__init__(commit=NEW, sha=sha, **kw)
        tag = updates.TAG_PREFIX + NEW[:12]
        self.pkg_url = f"https://github.com/{updates.REPO}/releases/download/{tag}/pkg.zip"
        self.pkg = pkg

    def __call__(self, url):
        if url == self.pkg_url:
            self.urls.append(url)
            return 200, self.pkg, url.replace("https://github.com/", "https://objects.githubusercontent.com/")
        return super().__call__(url)


class Install:
    """A fake %LOCALAPPDATA%\\InsanePrimeStudio with a working app, plus games and settings elsewhere."""
    def __init__(self, tmp: Path):
        self.root = tmp / "InsanePrimeStudio"
        self.app = self.root / "app"
        (self.app / "insaneprime").mkdir(parents=True)
        (self.app / "insaneprime" / "__main__.py").write_text("print('old')\n")
        (self.app / "requirements.txt").write_text("PyQt6\n")
        (self.app / "requirements-dev.txt").write_text("-r requirements.txt\npytest\n")
        (self.app / "version.json").write_text(json.dumps({"commit": OLD}))
        (self.root / "launcher.pyw").write_text("# old launcher\n")
        self.home = tmp / "home"
        self.home.mkdir()
        (self.home / "insaneprime.json").write_text('{"keep": true}')
        self.games = tmp / "games" / "My Game"
        self.games.mkdir(parents=True)
        (self.games / "game.txt").write_text("mine")
        self.runs = []

    def runner(self, code=0, out="150 passed in 9s"):
        def run(cmd, cwd, timeout):
            self.runs.append((cmd, Path(cwd)))
            assert (Path(cwd) / "insaneprime" / "__main__.py").read_text() == "print('new')\n"  # tests run on the new copy
            return (0, "ok") if "pip" in cmd else (code, out)
        return run

    def updater(self, gh, **kw):
        return updater.Updater(self.root, self.home, OLD, get=gh, python="py", **kw)

    def untouched(self):
        assert (self.home / "insaneprime.json").read_text() == '{"keep": true}'
        assert (self.games / "game.txt").read_text() == "mine"


def test_a_new_preview_is_downloaded_checked_tested_and_staged_without_touching_the_running_app(tmp_path):
    i = Install(tmp_path)
    gh = Release(package())
    state = i.updater(gh, runner=i.runner()).step()
    assert state["state"] == "staged" and state["commit"] == NEW and state["tests"] == "150 passed in 9s"
    assert (i.app / "insaneprime" / "__main__.py").read_text() == "print('old')\n"
    nxt = i.root / "app.next"
    assert json.loads((nxt / "version.json").read_text())["commit"] == NEW
    assert [c[0][1:3] for c in i.runs] == [["-m", "pytest"]]  # same requirements: no pip run
    assert not (i.root / "app.next.tmp").exists() and not (i.root / updater.LOCK).exists()
    assert launcher.read_state(i.root)["state"] == "staged"
    # the next round sees it's already staged and downloads nothing
    n = len(gh.urls)
    assert i.updater(gh, runner=i.runner()).step()["state"] == "staged"
    assert not any(u.endswith("pkg.zip") for u in gh.urls[n:])
    i.untouched()


def test_a_package_whose_sha256_doesnt_match_is_thrown_away(tmp_path):
    i = Install(tmp_path)
    state = i.updater(Release(package(), sha="d" * 64), runner=i.runner()).step()
    assert state["state"] == "failed" and "SHA-256" in state["error"] and NEW in state["bad"]
    assert not (i.root / "app.next").exists() and i.runs == []
    i.untouched()


def test_failing_tests_on_this_computer_keep_the_old_version_and_that_commit_isnt_retried(tmp_path):
    i = Install(tmp_path)
    gh = Release(package())
    state = i.updater(gh, runner=i.runner(code=1, out="1 failed, 149 passed")).step()
    assert state["state"] == "failed" and "1 failed, 149 passed" in state["error"]
    assert not (i.root / "app.next").exists() and not (i.root / "app.next.tmp").exists()
    again = i.updater(gh, runner=i.runner()).step()
    assert "failed here before" in again["note"] and len(i.runs) == 1


def test_changed_requirements_are_installed_before_the_tests(tmp_path):
    i = Install(tmp_path)
    files = {"insaneprime/__main__.py": "print('new')\n", "requirements.txt": "PyQt6\nnumpy\n",
             "requirements-dev.txt": "-r requirements.txt\npytest\n"}
    i.updater(Release(package(files)), runner=i.runner()).step()
    assert [c[0][1:4] for c in i.runs] == [["-m", "pip", "install"], ["-m", "pytest", "-q"]]


def test_the_same_requirements_with_windows_line_endings_need_no_pip_run(tmp_path):
    i = Install(tmp_path)
    (i.app / "requirements.txt").write_bytes(b"PyQt6\r\n\r\n# the window\r\n")
    (i.app / "requirements-dev.txt").write_bytes(b"-r requirements.txt\r\npytest\r\n")
    state = i.updater(Release(package()), runner=i.runner()).step()
    assert state["state"] == "staged" and [c[0][1:3] for c in i.runs] == [["-m", "pytest"]]


def test_a_requirements_file_missing_from_the_installed_copy_is_installed(tmp_path):
    i = Install(tmp_path)
    (i.app / "requirements-dev.txt").unlink()
    i.updater(Release(package()), runner=i.runner()).step()
    assert [c[0][1:4] for c in i.runs][0] == ["-m", "pip", "install"]


@pytest.mark.parametrize("files, top, why", [
    ({"../evil.py": "x"}, "", "unsafe path"),
    ({"/abs.py": "x"}, "", "unsafe path"),
    ({"a/x.py": "x", "b/y.py": "y"}, "", "one top folder"),
    ({"readme.md": "x"}, "InsanePrime-x", "no insaneprime program"),
])
def test_unsafe_or_wrong_packages_are_refused(tmp_path, files, top, why):
    i = Install(tmp_path)
    state = i.updater(Release(package(files, top=top)), runner=i.runner()).step()
    assert state["state"] == "failed" and why in state["error"]
    assert not (tmp_path / "evil.py").exists() and not (i.root / "app.next").exists()


def test_offline_or_nothing_new_changes_nothing(tmp_path):
    i = Install(tmp_path)
    off = i.updater(lambda url: (_ for _ in ()).throw(OSError("offline")), runner=i.runner()).step()
    assert off["checked"]["ok"] is False and not (i.root / "app.next").exists()
    same = i.updater(Release(package(), compare="identical"), runner=i.runner()).step()
    assert same["checked"]["update_available"] is False and i.runs == []


def test_one_update_round_at_a_time_and_never_while_the_installer_runs(tmp_path):
    i = Install(tmp_path)
    (i.root / updater.LOCK).write_text("123")
    assert i.updater(Release(package()), runner=i.runner()).step()["state"] == "busy"
    (i.root / updater.LOCK).unlink()
    (i.root / "installing.lock").write_text("now")
    assert i.updater(Release(package()), runner=i.runner()).step()["state"] == "busy"
    assert launcher.prepare(i.root) == "installer running"


def _staged(tmp_path):
    i = Install(tmp_path)
    assert i.updater(Release(package()), runner=i.runner()).step()["state"] == "staged"
    return i


def test_the_launcher_puts_the_update_in_place_and_a_good_start_keeps_it(tmp_path):
    i = _staged(tmp_path)
    assert launcher.prepare(i.root, check=lambda app: 0) == "activated"
    assert (i.app / "insaneprime" / "__main__.py").read_text() == "print('new')\n"
    assert (i.root / "app.old" / "insaneprime" / "__main__.py").read_text() == "print('old')\n"
    assert launcher.read_state(i.root)["state"] == "trial"
    assert launcher.confirm(i.root, i.app)
    assert launcher.read_state(i.root)["state"] == "ok" and not (i.root / "app.old").exists()
    assert (i.root / "launcher.pyw").read_text() == "# new launcher\n"
    assert not launcher.confirm(i.root, i.app)  # only a trial is confirmed
    i.untouched()


def test_a_failed_self_check_rolls_back_at_once(tmp_path):
    i = _staged(tmp_path)
    assert launcher.prepare(i.root, check=lambda app: 1) == "rolled back"
    assert (i.app / "insaneprime" / "__main__.py").read_text() == "print('old')\n"
    s = launcher.read_state(i.root)
    assert s["state"] == "rolled_back" and NEW in s["bad"] and "self-check" in s["error"]
    # and the updater won't fetch that commit again
    again = i.updater(Release(package()), runner=i.runner()).step()
    assert "failed here before" in again["note"]
    i.untouched()


def test_an_update_that_never_confirms_a_good_start_is_rolled_back(tmp_path):
    i = _staged(tmp_path)
    assert launcher.prepare(i.root, check=lambda app: 0) == "activated"
    assert [launcher.prepare(i.root) for _ in range(launcher.TRIAL_STARTS)] == ["trial"] * launcher.TRIAL_STARTS
    assert i.updater(Release(package()), runner=i.runner()).step()["state"] == "trial"  # no new round mid-trial
    assert launcher.prepare(i.root) == "rolled back"
    assert (i.app / "insaneprime" / "__main__.py").read_text() == "print('old')\n"
    assert launcher.prepare(i.root) == "nothing"


def test_a_busy_app_folder_waits_for_the_next_start(tmp_path, monkeypatch):
    i = _staged(tmp_path)
    real = launcher.os.replace

    def busy(a, b):
        if Path(a) == i.app:
            raise PermissionError("in use")
        return real(a, b)
    monkeypatch.setattr(launcher.os, "replace", busy)
    assert launcher.prepare(i.root, check=lambda app: 0) == "busy"
    assert launcher.read_state(i.root)["state"] == "staged" and (i.root / "app.next").is_dir()


def test_the_state_file_powershell_writes_with_a_bom_is_read(tmp_path):
    (tmp_path / launcher.STATE).write_bytes(b"\xef\xbb\xbf" + json.dumps({"state": "ok"}).encode())
    assert launcher.read_state(tmp_path) == {"state": "ok"}


def test_only_an_installed_copy_updates_itself(tmp_path):
    i = Install(tmp_path)
    assert updater.install_root(i.app) == i.root
    assert updater.install_root(Path(__file__).resolve().parents[1]) is None  # a git checkout never swaps itself


def test_the_installer_sets_up_the_launcher_and_the_icon_starts_it():
    ps = (Path(__file__).resolve().parents[1] / "scripts" / "install_windows.ps1").read_text(encoding="utf-8")
    assert "Copy-Item -Force (Join-Path $app 'insaneprime\\launcher.py') (Join-Path $root 'launcher.pyw')" in ps
    assert "update-state.json" in ps and "$s.Arguments = '\"' + (Join-Path $root 'launcher.pyw') + '\"'" in ps
    assert "$s.WorkingDirectory = $root" in ps and "$s.WorkingDirectory = $app" not in ps  # app must stay renamable


def test_the_real_self_check_builds_the_window(qapp):
    from insaneprime import app
    assert app.main(["--self-check"]) == 0


def test_the_program_only_runs_update_rounds_when_installed_and_switched_on(qapp, tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QApplication
    from insaneprime import app
    from insaneprime.workspace import StudioHub
    i = Install(tmp_path)
    hub = StudioHub(i.home)
    win = app.MainWindow(hub)
    try:
        assert not app.AutoUpdates(hub, win, app_dir=Path(__file__).resolve().parents[1]).start()
        auto = app.AutoUpdates(hub, win, app_dir=i.app)
        assert auto.root == i.root and auto.start() and auto.timer.interval() == app.AutoUpdates.EVERY_MS
        auto.timer.stop()
        got = []
        monkeypatch.setattr(updater.Updater, "step", lambda self: {"state": "staged", "commit": NEW, "version": "1.2"})
        auto.finished.disconnect()
        auto.finished.connect(got.append)
        assert auto.round()
        for _ in range(200):
            QApplication.processEvents()
            if got:
                break
            import time
            time.sleep(0.01)
        assert got == [{"state": "staged", "commit": NEW, "version": "1.2"}]
        win.studio.show_auto_update(got[0])
        assert "goes in the next time InsanePrime starts" in win.studio.update_view.text()
    finally:
        win.shutdown()


def test_an_update_stopped_between_the_two_renames_puts_the_working_copy_back(tmp_path):
    i = _staged(tmp_path)
    launcher.os.replace(i.app, i.root / "app.old")  # power cut right after app -> app.old
    assert launcher.prepare(i.root, check=lambda app: 0) == "activated"
    assert (i.app / "insaneprime" / "__main__.py").read_text() == "print('new')\n"
    assert (i.root / "app.old" / "insaneprime" / "__main__.py").read_text() == "print('old')\n"


def test_a_newer_preview_failing_keeps_the_tested_one_that_is_waiting(tmp_path):
    i = _staged(tmp_path)
    newer = "e" * 40
    gh = Release(package(), sha="d" * 64)
    gh.routes = {k.replace(NEW[:12], newer[:12]): v.replace(NEW, newer).replace(NEW[:12], newer[:12])
                 for k, v in gh.routes.items()}
    gh.pkg_url = gh.pkg_url.replace(NEW[:12], newer[:12])
    state = i.updater(gh, runner=i.runner()).step()
    assert state["state"] == "staged" and state["commit"] == NEW and newer in state["bad"]
    assert "SHA-256" in state["newer_failed"]["error"] and (i.root / "app.next").is_dir()
    assert launcher.prepare(i.root, check=lambda app: 0) == "activated"


def test_turning_automatic_updates_off_is_kept_and_stops_the_rounds(qapp, tmp_path):
    from insaneprime import app
    from insaneprime.workspace import StudioHub
    i = Install(tmp_path)
    hub = StudioHub(i.home)
    assert hub.settings()["auto_update"] is True
    win = app.MainWindow(hub)
    try:
        assert win.studio.auto_update_box.isChecked()
        win.studio.auto_update_box.setChecked(False)
        assert StudioHub(i.home).settings()["auto_update"] is False
        auto = app.AutoUpdates(hub, win, app_dir=i.app)
        assert not auto.start() and not auto.round()
        hub.set_projects_folder(str(tmp_path))  # other settings changes keep it off
        assert hub.settings()["auto_update"] is False
    finally:
        win.shutdown()


def test_an_interrupted_staging_still_blames_the_commit_that_was_really_put_in_place(tmp_path):
    i = _staged(tmp_path)
    newer = "e" * 40
    (i.root / "app.next" / "version.json").write_text(json.dumps({"commit": newer}))  # cut off before the state save
    assert launcher.prepare(i.root, check=lambda app: 1) == "rolled back"
    s = launcher.read_state(i.root)
    assert s["bad"] == [newer] and NEW not in s["bad"]


def test_a_roll_back_cut_off_between_its_renames_still_rejects_the_trial_version(tmp_path):
    i = _staged(tmp_path)
    assert launcher.prepare(i.root, check=lambda app: 0) == "activated"
    launcher.os.replace(i.app, i.root / "app.bad")  # power cut right after app -> app.bad
    assert launcher.prepare(i.root) == "rolled back"
    assert (i.app / "insaneprime" / "__main__.py").read_text() == "print('old')\n"
    s = launcher.read_state(i.root)
    assert s["state"] == "rolled_back" and NEW in s["bad"] and not (i.root / "app.bad").exists()
    assert not launcher.confirm(i.root, i.app)


def test_switching_automatic_updates_off_throws_away_the_waiting_update(qapp, tmp_path):
    from insaneprime import app
    from insaneprime.workspace import StudioHub
    i = _staged(tmp_path)
    hub = StudioHub(i.home)
    win = app.MainWindow(hub)
    try:
        auto = app.AutoUpdates(hub, win, app_dir=i.app)
        assert auto.start()
        win.studio.auto_update_box.setChecked(False)
        assert not auto.timer.isActive() and not (i.root / "app.next").exists()
        assert launcher.read_state(i.root)["state"] == "discarded"
        assert launcher.prepare(i.root, check=lambda app: 0) == "nothing"
        assert (i.app / "insaneprime" / "__main__.py").read_text() == "print('old')\n"
        win.studio.auto_update_box.setChecked(True)
        assert auto.timer.isActive()
        auto.timer.stop()
    finally:
        win.shutdown()


def test_a_trial_is_still_confirmed_when_automatic_updates_are_off(qapp, tmp_path, monkeypatch):
    import time
    from PyQt6.QtWidgets import QApplication
    from insaneprime import app
    from insaneprime.workspace import StudioHub
    i = _staged(tmp_path)
    assert launcher.prepare(i.root, check=lambda app: 0) == "activated"
    hub = StudioHub(i.home)
    hub.set_auto_update(False)
    monkeypatch.setattr(app.AutoUpdates, "CONFIRM_MS", 0)
    win = app.MainWindow(hub)
    try:
        auto = app.AutoUpdates(hub, win, app_dir=i.app)
        assert not auto.start() and not auto.timer.isActive()
        for _ in range(100):
            QApplication.processEvents()
            if launcher.read_state(i.root)["state"] == "ok":
                break
            time.sleep(0.01)
        assert launcher.read_state(i.root)["state"] == "ok"
    finally:
        win.shutdown()


def test_the_checkbox_and_a_finishing_round_can_throw_the_update_away_at_the_same_time(tmp_path):
    import threading
    i = _staged(tmp_path)
    go, results, errors = threading.Barrier(8), [], []

    def discard():
        go.wait()
        try:
            results.append(launcher.discard_staged(i.root))
        except Exception as exc:  # noqa: BLE001 - the test is that nothing raises
            errors.append(exc)
    threads = [threading.Thread(target=discard) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors and results.count(True) == 1
    assert launcher.read_state(i.root)["state"] == "discarded" and not list(i.root.glob("*.tmp"))
