import os
import subprocess
import sys
import time
from pathlib import PurePosixPath
from types import SimpleNamespace

import pytest

from lemma import evidence, workspace
from lemma._filesystem import UnsafePath
from lemma.config import Settings
from lemma.schemas import Evidence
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
    with Workspace(repo.parent, settings) as parent:
        assert parent.root == repo.parent


def test_requested_root_refuses_parent_segments_and_external_links(repo, settings, tmp_path):
    link = repo / "link"
    outside = tmp_path / "outside"
    outside.mkdir()
    if sys.platform == "win32":
        subprocess.run(["cmd", "/c", "mklink", "/J", link, outside], check=True)
    else:
        link.symlink_to(outside, target_is_directory=True)
    for root in (repo / "src" / "..", link):
        with pytest.raises(Refused):
            Workspace(root, settings)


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


@pytest.mark.parametrize("nested", ["", "vendored/"])
def test_git_metadata_is_never_searched_and_is_not_an_omission(repo, settings, nested):
    (repo / ".env").unlink()
    (repo / "node_modules" / "lib.js").unlink()
    (repo / "node_modules").rmdir()
    (repo / nested / ".git").mkdir(parents=True)
    (repo / nested / ".git" / "config").write_text("TIMEOUT = 1\n", encoding="utf-8")
    with Workspace(repo, settings) as ws:
        assert ws.glob("**/*").splitlines() == ["README.md", "src/app.py"]
        assert ".git" not in ws.grep("TIMEOUT") and ws.search_warnings() == []
        for out in (ws.glob(f"{nested}.git/*"), ws.grep("TIMEOUT", glob="**/.git/config")):  # asked for by name
            assert "INCOMPLETE: 1 policy exclusions." in out and "TIMEOUT = 1" not in out
        with pytest.raises(Refused):
            ws.read(f"{nested}.git/config")
        (repo / ".env").write_text("SECRET=hunter2\n", encoding="utf-8")
        assert "INCOMPLETE: 1 policy exclusions." in ws.glob("**/*.py")  # any other denied name still counts


def test_searches_leave_out_secrets_and_dependencies(ws):
    assert "hunter2" not in ws.grep("SECRET")
    assert ws.glob("**/*").splitlines() == ["README.md", "src/app.py", "(INCOMPLETE: 2 policy exclusions.)"]
    assert "node_modules" not in ws.grep("TIMEOUT")
    assert "TIMEOUT" in ws.read("node_modules/lib.js")


def test_read_numbers_lines_and_says_when_partial(ws):
    assert ws.read("src/app.py").splitlines()[2] == "3\tTIMEOUT = 45"
    assert ws.read("src/app.py").splitlines()[-2:] == ["7\t    return TIMEOUT", "(The file has 7 lines.)"]
    assert ws.read("README.md", offset=1, limit=1) == "1\t# Demo\n(Lines 1 to 1 of 3 requested.)"
    assert "of 7 requested" in ws.read("src/app.py", offset=3, limit=2)
    assert ws.read("src\\app.py", offset="99") == "(no lines here; the file has 7)"


def test_grep(ws):
    assert ws.grep("def t", glob="*.py").splitlines()[0] == "src/app.py:6:def timeout():"
    assert ws.grep("def t", path="src/app.py").startswith("src/app.py:6")
    assert ws.grep("TIMEOUT", glob="*.md").startswith("No matches found in the searched scope")
    assert "Backs off" in ws.grep("backs off", ignore_case=True)
    assert "src/app.py" in ws.grep("TIMEOUT", glob="src/**/*.py")
    with pytest.raises(ToolError):
        ws.grep("(")
    with pytest.raises(ToolError):
        ws.grep("x", path="nowhere")


@pytest.mark.parametrize("path", ["nowhere", "src/nowhere"])
def test_grep_on_a_missing_path_gives_reads_reason(ws, repo, path):
    with pytest.raises(ToolError) as read_error:
        ws.read(path)
    with pytest.raises(ToolError) as grep_error:
        ws.grep("x", path=path)
    message = str(grep_error.value)
    assert message == f"{read_error.value} (INCOMPLETE: 1 access or traversal failures.)"
    assert str(repo) not in message and repo.name not in message
    assert ws.search_warnings() == ["Grep: INCOMPLETE: 1 access or traversal failures."]
    for refused in (".env", "../outside.txt"):
        with pytest.raises(Refused):
            ws.grep("SECRET", path=refused)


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
    assert "tool-local timeouts" in ws.grep(r"(a|a)*b(?<=c)|(?:(a|aa)+)+$", path="evil.txt")
    assert time.monotonic() - start < 5

def test_configured_denials_extend_built_ins(repo, settings):
    (repo / "extra.txt").write_text("configured exclusion")
    settings.denied = ["extra.txt"]
    with Workspace(repo, settings) as ws:
        for name in (".env", "extra.txt"):
            with pytest.raises(Refused):
                ws.read(name)
        assert "extra.txt" not in ws.glob("**/*")
        assert "configured exclusion" not in ws.grep("configured exclusion")


def test_nested_approval_and_safe_path_normalization(repo, settings, monkeypatch):
    actual_open = workspace._filesystem.open_root
    anchors = []

    def record(anchor, **kwargs):
        anchors.append(anchor)
        return actual_open(anchor, **kwargs)

    monkeypatch.setattr(workspace._filesystem, "open_root", record)
    settings.approved_roots.append(repo)
    with Workspace(repo, settings) as ws:
        assert "TIMEOUT = 45" in ws.read(r"src\..\src\.\app.py")
        assert anchors == [str(repo)]
        with pytest.raises(Refused):
            ws.read(".git/../src/app.py")


def test_invalid_approval_never_opens_any_path(repo, settings, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("filesystem was opened before approval")

    monkeypatch.setattr(workspace._filesystem, "open_root", unexpected)
    settings.approved_roots = [repo / ".git"]
    with pytest.raises(Refused):
        Workspace(repo / ".git", settings)
    settings.approved_roots = [repo]
    with pytest.raises(Refused):
        Workspace(r"\\server\share", settings)
    with pytest.raises(Refused):
        Workspace(repo.parent, settings)


def test_safe_primitive_failure_is_a_refusal(repo, settings, monkeypatch):
    def unavailable(*args, **kwargs):
        raise UnsafePath("safe filesystem access is unavailable")

    monkeypatch.setattr(workspace._filesystem, "open_root", unavailable)
    with pytest.raises(Refused, match="unavailable"):
        Workspace(repo, settings)


def test_hard_links_never_supply_content_names_or_evidence(ws, repo, tmp_path, monkeypatch):
    os.link(repo / ".env", repo / "alias.txt")
    (repo / "looked-safe.txt").write_text("authorized\n")
    ws.read("looked-safe.txt")
    (repo / "looked-safe.txt").unlink()
    os.link(tmp_path / "outside.txt", repo / "looked-safe.txt")

    def unexpected(*args, **kwargs):
        pytest.fail("a hard link reached the byte reader")

    monkeypatch.setattr(type(ws._root), "read", unexpected)
    for name in ("alias.txt", "looked-safe.txt"):
        with pytest.raises(Refused):
            ws.read(name)
        with pytest.raises(Refused):
            ws.grep("SECRET", path=name)
        assert name not in ws.glob("*.txt")
        result = evidence.check(Evidence(file=name, line=1), ws)
        assert not result.valid and not result.quote


def test_actual_bytes_are_bounded_if_file_grows(ws, repo, monkeypatch):
    path = repo / "growing.txt"
    path.write_bytes(b"short\n")
    monkeypatch.setattr(workspace, "MAX_FILE_BYTES", 64)
    cls = type(ws._root)
    original_read = cls.read
    requests = []

    def grow_then_read(node, size):
        requests.append(size)
        if len(requests) == 1:
            assert node.size == 6
            with path.open("ab") as f:
                f.write(b"x" * 256)
        return original_read(node, size)

    monkeypatch.setattr(cls, "read", grow_then_read)
    with pytest.raises(ToolError, match="too large"):
        ws.read("growing.txt")
    assert requests == [65]
    assert "growing.txt" not in ws.seen


@pytest.mark.skipif(sys.platform != "win32", reason="Windows local drive and native handle semantics")
@pytest.mark.parametrize("target", [r"\Device\Mup\server\share", r"\??\C:\somewhere", None])
def test_windows_refuses_remote_or_substituted_drive_without_opening(ws, repo, settings, monkeypatch, target):
    from lemma import _fs_windows

    def device_mapping(_drive, output, _length):
        if target is None:
            return 0
        output.value = target
        return len(target) + 1

    def unexpected(*args):
        pytest.fail("a refused drive reached NtCreateFile")

    monkeypatch.setattr(_fs_windows, "_dos_device", device_mapping)
    monkeypatch.setattr(_fs_windows, "_nt_open", unexpected)
    with pytest.raises(Refused, match="fixed local NTFS"):
        Workspace(repo, settings)


def test_posix_approval_parsing_preserves_native_backslashes(ws, monkeypatch):
    monkeypatch.setattr(workspace, "os", SimpleNamespace(name="posix"))
    monkeypatch.setattr(workspace, "Path", PurePosixPath)
    literal = PurePosixPath(r"/work/sample\repo")
    nested = PurePosixPath("/work/sample/repo")
    assert ws._absolute(literal) == literal
    assert not ws._absolute(nested).is_relative_to(ws._absolute(literal))


@pytest.mark.skipif(sys.platform != "linux", reason="native POSIX paths")
def test_linux_literal_root_does_not_authorize_nested_spelling(repo, settings):
    literal = repo / r"parent\project"
    nested = repo / "parent" / "project"
    literal.mkdir()
    nested.mkdir(parents=True)
    (literal / "fixture.txt").write_text("approved")
    settings.approved_roots = [literal]
    with Workspace(literal, settings) as isolated:
        assert "approved" in isolated.read("fixture.txt")
    with pytest.raises(Refused, match="approved"):
        Workspace(nested, settings)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows device names")
@pytest.mark.parametrize("name", ["CON.txt", "NUL ", "COM1.log", "src/app.py.", "src/app.py "])
def test_windows_reserves_ambiguous_components(ws, name):
    with pytest.raises(Refused):
        ws.read(name)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows short names")
def test_windows_short_alias_cannot_bypass_denial(ws, repo):
    import ctypes
    from ctypes import wintypes

    name = "credentials.json"
    path = repo / name
    path.write_text("private fixture")
    short = ctypes.WinDLL("kernel32", use_last_error=True).GetShortPathNameW
    short.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
    short.restype = wintypes.DWORD
    out = ctypes.create_unicode_buffer(4096)
    result = short(str(path), out, len(out))
    assert 0 < result < len(out)
    alias = out.value.rsplit("\\", 1)[-1]
    if alias.lower() == name:
        pytest.skip("this volume did not assign a short name")
    with pytest.raises(Refused):
        ws.read(alias)
    assert alias not in ws.glob("*.json")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows junctions")
def test_windows_refuses_in_tree_junction_and_reparsed_approved_anchor(ws, repo, settings):
    import _winapi

    link = repo / "in-tree"
    _winapi.CreateJunction(str(repo / "src"), str(link))
    with pytest.raises(Refused):
        ws.read("in-tree/app.py")
    assert "in-tree" not in ws.glob("**/*")
    settings.approved_roots = [link]
    with pytest.raises(Refused):
        Workspace(link, settings)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows junctions")
@pytest.mark.parametrize("tool", ["glob", "grep"])
def test_windows_rechecks_a_directory_swapped_after_enumeration(ws, repo, tmp_path, monkeypatch, tool):
    import _winapi

    external = tmp_path / "elsewhere"
    external.mkdir()
    (external / "private.txt").write_text("RACE_FIXTURE")
    candidate = repo / "candidate"
    candidate.mkdir()
    cls = type(ws._root)
    original_entries = cls.entries
    attempted = []

    def swap_after_listing(node):
        attempted.append(node.name)
        yield from original_entries(node)
        if node is ws._root:
            candidate.rename(repo / "prior")
            _winapi.CreateJunction(str(external), str(candidate))

    monkeypatch.setattr(cls, "entries", swap_after_listing)
    response = ws.glob("**/*") if tool == "glob" else ws.grep("RACE_FIXTURE")
    assert "private.txt" not in response and "RACE_FIXTURE" not in response
    assert "candidate" not in attempted
    assert candidate.is_junction()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows delete-sharing protection")
def test_windows_pins_repository_directory_chain_and_open_file(ws, repo, tmp_path, monkeypatch):
    target = repo / "src" / "app.py"
    replacements = [repo, repo / "src", target]
    cls = type(ws._root)
    original_read = cls.read
    original_child = cls.child
    checked = []
    checked_before_file_open = []

    def try_move_parent(node, name, **kwargs):
        if name == "app.py":
            with pytest.raises(PermissionError):
                (repo / "src").rename(tmp_path / "moved")
            checked_before_file_open.append(name)
        return original_child(node, name, **kwargs)

    def try_replace(node, size):
        if not checked:
            for original in replacements:
                with pytest.raises(PermissionError):
                    original.rename(tmp_path / "moved")
                checked.append(original)
        return original_read(node, size)

    monkeypatch.setattr(cls, "read", try_replace)
    monkeypatch.setattr(cls, "child", try_move_parent)
    assert "TIMEOUT = 45" in ws.read("src/app.py")
    assert checked_before_file_open == ["app.py"]
    assert checked == replacements
    ws.close()
    repo.rename(tmp_path / "moved")
    assert (tmp_path / "moved" / "src" / "app.py").is_file()


@pytest.mark.skipif(sys.platform != "linux", reason="POSIX special files")
def test_linux_never_opens_special_file_for_data(ws, repo):
    os.mkfifo(repo / "pipe")
    with pytest.raises(Refused):
        ws.read("pipe")
    assert "pipe" not in ws.glob("*")


def test_search_reports_failed_traversal_without_disclosing_names(ws, repo, monkeypatch):
    failed = repo / "private-folder"
    failed.mkdir()
    (failed / "concealed.txt").write_text("unavailable", encoding="utf-8")
    original = type(ws._root).entries

    def entries(node):
        if node.name == failed.name:
            raise PermissionError("provider diagnostic with private path")
        yield from original(node)

    monkeypatch.setattr(type(ws._root), "entries", entries)
    for result in (ws.glob("*.missing"), ws.grep("not present")):
        assert "INCOMPLETE" in result and "1 access or traversal failures" in result
        assert "private" not in result and "concealed" not in result
    assert [warning.split(":")[0] for warning in ws.search_warnings()] == ["Glob", "Grep"]


def test_search_clipping_reserves_marker_and_ledger_matches_rendered_hits(ws, repo):
    (repo / "large.txt").write_text(("match " + "x" * 160 + "\n") * 10)
    ws.max_chars = 500
    result = ws.grep("match", path="large.txt")
    assert len(result) <= ws.max_chars and "INCOMPLETE" in result
    matches = [line for line in result.splitlines() if line.startswith("large.txt:")]
    assert matches
    assert set(ws.seen["large.txt"]) == set(range(1, len(matches) + 1))
    assert "results omitted" in ws.search_warnings()[0]


def test_search_character_cap_preserves_coverage_with_no_visible_hits(ws, repo, monkeypatch):
    (repo / "large.txt").write_text("match " + "x" * 490 + "\n")
    ws.max_chars = 500
    grep = ws.grep("match", path="large.txt")
    assert grep.startswith("(INCOMPLETE:") and len(grep) <= 500
    assert "large.txt" not in ws.seen

    path = "folder/" * 80 + "large.txt"
    monkeypatch.setattr(ws, "files", lambda base, coverage, check: iter([path]))
    glob = ws.glob("**/*.txt")
    assert glob.startswith("(INCOMPLETE:") and len(glob) <= 500
    assert path not in glob
    assert ws.search_warnings() == [
        f"{tool}: INCOMPLETE: 1 results omitted by the character limit; 1 match or character limits reached."
        for tool in ("Glob", "Grep")
    ]


def test_grep_timeout_preserves_matches_already_found(ws, repo, monkeypatch):
    (repo / "pair.txt").write_text("first\nsecond\n")
    original = workspace.regex.compile

    class Search:
        def search(self, line, *, timeout):
            if line == "second":
                raise TimeoutError
            return True

    monkeypatch.setattr(workspace.regex, "compile", lambda pattern, *args: Search() if pattern == "first" else original(pattern, *args))
    response = ws.grep("first", path="pair.txt")
    assert response.startswith("pair.txt:1:first")
    assert "tool-local timeouts" in response and "second" not in response
    assert set(ws.seen["pair.txt"]) == {1}
