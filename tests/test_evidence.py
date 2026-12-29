"""A reference counts only for a line the model was shown in full in this run, in a file unchanged since; Lemma copies
the text."""

import anyio
import pytest
from conftest import FakeModel, answer, finding

from lemma import evidence
from lemma.config import Limits, Settings
from lemma.loop import investigate
from lemma.schemas import Evidence
from lemma.workspace import Refused, Workspace

APP = "src/app.py"  # import os / "" / TIMEOUT = 45 / "" / "" / def timeout(): / return TIMEOUT


def cite(ws, line, file=APP):
    return evidence.check(Evidence(file=file, line=line), ws)


def test_a_read_line_is_quoted_exactly(ws):
    ws.read(APP)
    assert (cite(ws, 7).valid, cite(ws, 7).quote) == (True, "    return TIMEOUT")  # indentation kept
    assert cite(ws, 2).valid and cite(ws, 2).quote == ""  # a blank line that was shown is observed


def test_nothing_read_means_nothing_citable(ws):
    ws.glob("**/*.py")  # a file name is not its content
    e = cite(ws, 3)
    assert not e.valid and "not shown" in e.problem and e.quote == ""


def test_only_the_lines_a_partial_read_showed(ws):
    ws.read(APP, offset=1, limit=3)
    assert cite(ws, 3).valid
    assert "line 4" in cite(ws, 4).problem
    ws.read(APP, offset=4, limit=4)
    assert cite(ws, 6).quote == "def timeout():"  # a second read adds to what was seen


def test_lines_left_out_of_a_cut_read_are_not_seen(repo, ws):
    (repo / "big.txt").write_text("".join(f"line {i:05}\n" for i in range(1, 3001)))
    out = ws.read("big.txt")
    assert "INCOMPLETE" in out
    last = int(out.split("\n(INCOMPLETE")[0].splitlines()[-1].split("\t")[0])
    assert cite(ws, last, file="big.txt").valid
    assert "not shown" in cite(ws, last + 1, file="big.txt").problem


@pytest.mark.parametrize("partial", [False, True])
def test_read_footer_counts_at_unicode_character_boundary(repo, ws, partial):
    file = "unicode.txt"
    footer = "(Lines 1 to 1 of 2 requested.)" if partial else "(The file has 1 line.)"
    line = "é" * (500 - len(footer) - len("1\t\n"))
    args = {"limit": 1} if partial else {}

    (repo / file).write_text(line + "é\n" + ("second\n" if partial else ""), encoding="utf-8")
    ws.max_chars = 500
    result = ws.read(file, **args)
    assert len(result) <= 500 and "1 more lines not shown" in result
    assert result.endswith(footer) and not cite(ws, 1, file=file).valid

    (repo / file).write_text(line + "\n" + ("second\n" if partial else ""), encoding="utf-8")
    assert ws.read(file, **args) == f"1\t{line}\n{footer}"
    assert cite(ws, 1, file=file).quote == line


def test_a_line_shown_cut_is_not_seen(repo, ws):
    (repo / "long.py").write_text("short\n" + "x" * 600 + "\n")
    assert "(line cut)" in ws.read("long.py")
    assert cite(ws, 1, file="long.py").valid
    assert "not shown" in cite(ws, 2, file="long.py").problem
    grep = ws.grep("xxx", path="long.py")
    assert "(line cut)" in grep and "matching lines shortened" in grep
    assert not cite(ws, 2, file="long.py").valid


def test_grep_shows_only_its_matching_lines(ws):
    ws.grep("TIMEOUT", path=APP)  # lines 3 and 7
    assert cite(ws, 3).quote == "TIMEOUT = 45" and cite(ws, 7).valid
    assert "line 6" in cite(ws, 6).problem  # a line next to a match was never shown


def test_matches_left_out_of_a_cut_grep_are_not_seen(repo, ws):
    (repo / "many.txt").write_text("hit\n" * 4000)
    out = ws.grep("hit", path="many.txt")
    assert "INCOMPLETE" in out
    shown = int(out.split("\n(INCOMPLETE")[0].splitlines()[-1].split(":")[1])
    assert cite(ws, shown, file="many.txt").valid
    assert not cite(ws, shown + 1, file="many.txt").valid


def test_a_file_changed_after_reading_is_stale_until_read_again(ws, repo):
    ws.read(APP)
    (repo / APP).write_text("import os\n\nTIMEOUT = 30\n", encoding="utf-8")
    assert "changed" in cite(ws, 3).problem and cite(ws, 3).quote == ""
    ws.read(APP)
    assert cite(ws, 3).quote == "TIMEOUT = 30"


def test_a_deleted_file_is_not_evidence(ws, repo):
    ws.read(APP)
    (repo / APP).unlink()
    assert not cite(ws, 3).valid


@pytest.mark.parametrize("line", [0, -2, 8, 99])
def test_lines_outside_the_file_were_never_shown(ws, line):
    ws.read(APP)
    assert "not shown" in cite(ws, line).problem


@pytest.mark.parametrize("file", ["src/nope.py", ".env", "../../outside.txt", "C:/Windows/win.ini", "src/../../../outside.txt"])
def test_paths_outside_or_secret_or_missing(ws, file):
    ws.read(APP)
    e = cite(ws, 1, file=file)
    assert not e.valid and e.quote == ""


def test_spellings_of_one_path_share_what_was_seen(ws):
    ws.read("src\\app.py")
    assert cite(ws, 3, file="./src/app.py").valid


def test_each_run_starts_with_nothing_seen(repo, settings):
    def run(*replies):
        with Workspace(repo, settings) as ws:
            return anyio.run(investigate, ["q"], ws, FakeModel(*replies), Limits())

    assert run([("Read", {"path": APP})], answer(finding())).references_valid
    assert not run(answer(finding())).references_valid  # a fresh run cannot cite the earlier run's reading


def test_a_refused_read_shows_nothing(ws):
    with pytest.raises(Refused):
        ws.read(".env")
    assert ws.seen == {}


def test_settings_limits_unchanged():
    assert Limits().max_tool_calls == 25 and Limits().max_tool_chars == 12_000
    assert Settings.model_validate({"inference": {"model": "m"}}).approved_roots == []


def test_unseen_citations_never_read_contents_and_aliases_share_one_digest(ws, monkeypatch):
    ws.read(APP)
    ws.read("README.md")
    original = ws.read_digest
    reads = []

    def counted(path):
        reads.append(path)
        return original(path)

    monkeypatch.setattr(ws, "read_digest", counted)
    verifier = evidence.Verifier(ws)
    assert not verifier.check(Evidence(file="src/app.py", line=999)).valid
    assert not verifier.check(Evidence(file="never-read.txt", line=1)).valid
    assert not reads
    refs = [(APP, 3), ("./src\\app.py", 7), ("README.md", 1), ("src/../src/app.py", 3)]
    checked = [verifier.check(Evidence(file=name, line=line)) for name, line in refs]
    assert all(c.valid for c in checked)
    assert [c.file for c in checked] == [name for name, _ in refs]
    assert [c.source_path for c in checked] == [APP, APP, "README.md", APP]
    assert [c.source_sha256 for c in checked] == [original(p)[1] for p in (APP, APP, "README.md", APP)]
    assert reads == [APP, "README.md"]


def test_raw_bytes_and_mixed_observed_versions(ws, repo):
    path = repo / "lossy.txt"
    path.write_bytes(b"\xff\nold\n")
    ws.read("lossy.txt")
    path.write_bytes(b"\xfe\nold\n")  # both invalid bytes render as the same replacement character
    assert not cite(ws, 1, "lossy.txt").valid
    ws.read("lossy.txt", offset=2, limit=1)
    verifier = evidence.Verifier(ws)
    assert verifier.check(Evidence(file="lossy.txt", line=2)).valid
    stale = verifier.check(Evidence(file="lossy.txt", line=1))
    assert not stale.valid and stale.source_path is None and stale.source_sha256 is None
