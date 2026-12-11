"""No test contacts a model server: replies are scripted."""

import json

import pytest

from lemma.config import Settings
from lemma.inference import Completion, Message, ToolCall
from lemma.workspace import Workspace


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "approved" / "repo"
    (root / "src").mkdir(parents=True)
    (root / "src" / "app.py").write_text("import os\n\nTIMEOUT = 45\n\n\ndef timeout():\n    return TIMEOUT\n", encoding="utf-8")
    (root / "README.md").write_text("# Demo\n\nBacks off for a minute.\n", encoding="utf-8")
    (root / ".env").write_text("SECRET=hunter2\n", encoding="utf-8")
    (root / "node_modules").mkdir()
    (root / "node_modules" / "lib.js").write_text("TIMEOUT\n", encoding="utf-8")
    (tmp_path / "outside.txt").write_text("SECRET outside\n", encoding="utf-8")
    return root


@pytest.fixture
def settings(repo, tmp_path):
    return Settings.model_validate({"inference": {"model": "fake"}, "approved_roots": [str(repo.parent)], "log_dir": str(tmp_path / "logs")})


@pytest.fixture
def ws(repo, settings):
    return Workspace(repo, settings)


class FakeModel:
    """Gives scripted replies: text, a list of (tool, arguments), a Completion, or an exception to raise."""

    model = "fake"

    def __init__(self, *replies):
        self.replies, self.seen = list(replies), []

    def complete(self, messages, tools, max_tokens, timeout):
        self.seen.append(list(messages))
        r = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(r, Exception):
            raise r
        if isinstance(r, Completion):
            return r
        if isinstance(r, str):
            return Completion(Message("assistant", r), input_tokens=100, output_tokens=10)
        calls = [ToolCall(f"c{i}", n, a if isinstance(a, str) else json.dumps(a)) for i, (n, a) in enumerate(r)]
        return Completion(Message("assistant", "", calls), input_tokens=100, output_tokens=10)


def answer(*findings):
    return json.dumps({"findings": list(findings)})


def finding(question=1, status="answered", file="src/app.py", line=3, quote="TIMEOUT = 45", **extra):
    return {"question": question, "status": status, "answer": "45 seconds", "evidence": [{"file": file, "line": line, "quote": quote}], **extra}
