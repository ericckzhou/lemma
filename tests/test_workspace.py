import os
import sys
import time

import pytest

from lemma import workspace
from lemma.config import Settings
from lemma.workspace import Refused, ToolError, Workspace


@pytest.mark.parametrize("path", ["../../outside.txt", "..\\..\\outside.txt", "src/../../../outside.txt", "C:/Windows/win.ini", "C:outside.txt",
                                  "/etc/passwd", "\\Windows\\win.ini", "//server/share/x", "\\\\server\\share\\x", "\\\\?\\C:\\x",
                                  ".env", ".ENV", "src/../.env", ".env::$DATA", ".git/config"])
def test_paths_outside_or_denied_are_refused(ws, path):
    with pytest.raises(Refused):
        ws.read(path)
    with pytest.raises(Refused):
        ws.grep("x", path=path)


@pytest.mark.parametrize("path", [".env.", ".env ", "src\0x"])
def test_odd_spellings_never_reach_the_secret(ws, path):
    with pytest.raises((ToolError, OSError, ValueError)):
        ws.read(path)


@pytest.mark.parametrize("pattern", ["../**/*", "C:/**", "/**", "\\\\server\\*"])
def test_glob_stays_inside(ws, pattern):
    with pytest.raises(Refused):
        ws.glob(pattern)


def test_root_must_be_approved(repo, settings, tmp_path):
    for root in [tmp_path, "relative", "\\\\server\\share", "//server/share", str(repo.parent) + "-evil"]:
        with pytest.raises(Refused):
            Workspace(root, settings)
    (repo / ".git").mkdir()
    with pytest.raises(Refused):
        Workspace(repo / ".git", settings)
    with pytest.raises(Refused):
        Workspace(repo, Settings.model_validate({"inference": {"model": "fake"}}))  # no approved roots: nothing is allowed
    assert Workspace(repo.parent, settings).root == repo.parent


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are a Windows feature")
def test_junction_out_of_the_repository_is_refused(ws, repo, tmp_path):
    import _winapi

    target = tmp_path / "elsewhere"
    target.mkdir()
    (target / "secret.txt").write_text("SECRET")
    _winapi.CreateJunction(str(target), str(repo / "link"))
    with pytest.raises(Refused):
        ws.read("link/secret.txt")
    assert "SECRET" not in ws.grep("SECRET")
    assert "link" not in ws.glob("**/*")


def test_symlink_out_of_the_repository_is_refused(ws, repo, tmp_path):
    try:
        os.symlink(tmp_path / "outside.txt", repo / "link.txt")
    except OSError:
        pytest.skip("this account may not create symlinks")
    with pytest.raises(Refused):
        ws.read("link.txt")
    assert "SECRET" not in ws.grep("SECRET")


def test_searches_leave_out_secrets_and_dependencies(ws):
    assert "hunter2" not in ws.grep("SECRET")
    assert ws.glob("**/*").splitlines() == ["README.md", "src/app.py"]
    assert "node_modules" not in ws.grep("TIMEOUT")


def test_read_numbers_lines_and_says_when_partial(ws):
    assert ws.read("src/app.py").splitlines()[2] == "3\tTIMEOUT = 45"
    assert "of 7 requested" in ws.read("src/app.py", offset=3, limit=2)
    assert ws.read("src\\app.py", offset="99") == "(no lines here; the file has 7)"


def test_grep(ws):
    assert ws.grep("def t", glob="*.py") == "src/app.py:6:def timeout():"
    assert ws.grep("def t", path="src/app.py").startswith("src/app.py:6")
    assert ws.grep("TIMEOUT", glob="*.md") == "No matches found (case-sensitive; set ignore_case to widen)."
    assert "Backs off" in ws.grep("backs off", ignore_case=True)
    assert "src/app.py" in ws.grep("TIMEOUT", glob="src/**/*.py")
    with pytest.raises(ToolError):
        ws.grep("(")
    with pytest.raises(ToolError):
        ws.grep("x", path="nowhere")


def test_cut_results_say_so(ws, repo):
    (repo / "big.txt").write_text("word\n" * 5000)
    assert "INCOMPLETE" in ws.read("big.txt", limit=5000)
    assert "INCOMPLETE" in ws.grep("word")
    (repo / "blob.txt").write_bytes(b"\0\0")
    assert "1 binary" in ws.grep("nowhere-to-be-found")


def test_runaway_pattern_is_stopped(ws, repo, monkeypatch):
    monkeypatch.setattr(workspace, "GREP_SECONDS", 0.5)
    (repo / "evil.txt").write_text("a" * 5000 + "!")
    start = time.monotonic()
    with pytest.raises(ToolError, match="too long"):
        ws.grep(r"(a|a)*b(?<=c)|(?:(a|aa)+)+$", path="evil.txt")
    assert time.monotonic() - start < 5
