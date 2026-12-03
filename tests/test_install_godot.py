"""scripts/install_godot.py: the pinned Godot that CI and the RSI run the real Godot tests with."""
import hashlib
import io
import zipfile

import pytest

from scripts import install_godot as ig


def _zip(members: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in members.items():
            z.writestr(name, data)
    return buf.getvalue()


def test_every_pinned_build_is_a_full_sha512():
    for archive, member, sha in ig.BUILDS.values():
        assert archive.startswith(f"Godot_v{ig.VERSION}_") and member.startswith(f"Godot_v{ig.VERSION}_")
        assert len(sha) == 128 and int(sha, 16) >= 0


def test_windows_ci_uses_the_console_build_so_godot_output_reaches_the_tests():
    assert ig.build_for("win32")[1].endswith("_win64_console.exe")
    assert ig.build_for("linux")[1].endswith("_linux.x86_64")
    with pytest.raises(SystemExit):
        ig.build_for("darwin")


def test_a_download_with_the_wrong_hash_writes_nothing(tmp_path):
    data = _zip({"godot": b"real"})
    with pytest.raises(ig.ChecksumError):
        ig.unpack(data, "0" * 128, "godot", tmp_path / "g")
    assert not (tmp_path / "g").exists()


def test_a_checked_download_unpacks_the_console_wrapper_beside_the_real_godot(tmp_path):
    # The Windows console program only starts the Godot_v..._win64.exe next to it; alone it exits with -1.
    data = _zip({"Godot_win64_console.exe": b"wrapper", "Godot_win64.exe": b"engine", "../../evil.exe": b"x"})
    exe = ig.unpack(data, hashlib.sha512(data).hexdigest(), "Godot_win64_console.exe", tmp_path / "g")
    assert exe == tmp_path / "g" / "Godot_win64_console.exe" and exe.read_bytes() == b"wrapper"
    assert sorted(p.name for p in (tmp_path / "g").iterdir()) == ["Godot_win64.exe", "Godot_win64_console.exe",
                                                                  "evil.exe"]
    assert not (tmp_path / "evil.exe").exists()


def test_a_missing_program_in_the_archive_is_an_error(tmp_path):
    data = _zip({"readme.txt": b"x"})
    with pytest.raises(ig.ChecksumError, match="isn't in"):
        ig.unpack(data, hashlib.sha512(data).hexdigest(), "godot.exe", tmp_path / "g")


def test_install_downloads_once_and_main_tells_github_where_godot_is(tmp_path, monkeypatch):
    archive, member, _ = ig.build_for()
    data = _zip({member: b"engine"})
    monkeypatch.setitem(ig.BUILDS, "win32" if ig.sys.platform.startswith("win") else "linux",
                        (archive, member, hashlib.sha512(data).hexdigest()))
    urls = []
    monkeypatch.setattr(ig.urllib.request, "urlopen",
                        lambda url, timeout: urls.append(url) or io.BytesIO(data))
    env = tmp_path / "github.env"
    assert ig.main(["--dest", str(tmp_path / "g"), "--github-env", str(env)]) == 0
    assert ig.main(["--dest", str(tmp_path / "g")]) == 0
    assert urls == [ig.BASE + archive]
    # Byte for byte: a stray "\r" (Windows text mode) would make GitHub's value a path that doesn't exist.
    assert env.read_bytes() == f"INSANEPRIME_GODOT={tmp_path / 'g' / member}\n".encode("utf-8")


def test_ci_refuses_to_run_without_godot_instead_of_skipping_its_tests(monkeypatch):
    from insaneprime.apps import locate
    from tests import conftest
    monkeypatch.setattr(locate, "find_app", lambda app: None)
    monkeypatch.setenv("INSANEPRIME_REQUIRE_GODOT", "1")
    with pytest.raises(pytest.UsageError, match="Godot"):
        conftest.pytest_configure(None)
    monkeypatch.setattr(locate, "find_app", lambda app: "/opt/godot")
    conftest.pytest_configure(None)
    monkeypatch.delenv("INSANEPRIME_REQUIRE_GODOT")
    monkeypatch.setattr(locate, "find_app", lambda app: None)
    conftest.pytest_configure(None)
