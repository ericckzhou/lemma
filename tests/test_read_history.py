from lemma.evidence import Verifier
from lemma.schemas import Evidence


def test_overlap_keeps_new_lines_and_valid_citations(repo, ws):
    old = "翻訳を読む。 " * 30
    fresh = "এই লাইনটি নতুন।"
    (repo / "source.txt").write_text(f"line one\n{old}\n{old}\n{fresh}\n", encoding="utf-8")
    first = ws.read("source.txt", limit=3)
    assert old in first
    history = {"source.txt": ws.seen["source.txt"].copy()}

    result = ws.read_with_history(history, "source.txt", offset=2, limit=3)

    assert "Lines 2 to 3 unchanged" in result
    assert f"4\t{fresh}" in result
    assert old not in result
    assert "INCOMPLETE" not in result
    assert (ws.repeated_reads, ws.overlapping_lines, ws.compacted_lines) == (1, 2, 2)
    assert ws.overlapping_ranges == 1
    verifier = Verifier(ws)
    for line in (2, 3, 4):
        assert verifier.check(Evidence(file="source.txt", line=line)).valid
    # Callers without an admitted-history snapshot retain the literal tool response.
    assert old in ws.read("source.txt", offset=2, limit=1)


def test_changed_file_is_not_elided_by_history(repo, ws):
    source = repo / "source.txt"
    shared = "unchanged line " * 12
    source.write_text(f"{shared}\nold\n", encoding="utf-8")
    ws.read("source.txt")
    history = {"source.txt": ws.seen["source.txt"].copy()}
    source.write_text(f"{shared}\nnew\n", encoding="utf-8")

    result = ws.read_with_history(history, "source.txt")

    assert f"1\t{shared}" in result
    assert "2\tnew" in result
    assert "earlier tool output" not in result
    assert (ws.repeated_reads, ws.overlapping_lines, ws.compacted_lines) == (1, 0, 0)
    assert Verifier(ws).check(Evidence(file="source.txt", line=2)).valid


def test_clipped_response_does_not_observe_an_unshown_line(repo, ws):
    source = repo / "source.txt"
    source.write_text("x" * 200 + "\n" + "y" * 300 + "\n" + "z" * 300 + "\n", encoding="utf-8")
    ws.read("source.txt", limit=1)
    history = {"source.txt": ws.seen["source.txt"].copy()}
    ws.max_chars = 500

    result = ws.read_with_history(history, "source.txt")

    assert "Line 1 unchanged" in result
    assert "2\t" in result
    assert "1 more lines not shown" in result
    assert len(result) <= ws.max_chars
    assert not Verifier(ws).check(Evidence(file="source.txt", line=3)).valid
