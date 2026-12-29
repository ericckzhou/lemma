"""Verify observed quotes against one fresh authorized byte digest per cited file."""

from .schemas import CheckedEvidence, Evidence
from .workspace import ToolError, Workspace


class Verifier:
    def __init__(self, ws: Workspace) -> None:
        self.ws = ws
        self.folded = {name.lower() for name in ws.seen}
        self.names: dict[str, str] = {}
        self.files: dict[str, tuple[str | None, str | None]] = {}

    def check(self, e: Evidence) -> CheckedEvidence:
        quote, problem = self._check(e)
        bound = {}
        if problem is None:
            name = self.names[e.file]
            bound = {"source_path": name, "source_sha256": self.files[name][0]}
        return CheckedEvidence(file=e.file, line=e.line, quote=quote, valid=problem is None, problem=problem, **bound)

    def _check(self, e: Evidence) -> tuple[str, str | None]:
        try:
            if e.file not in self.names:
                self.names[e.file] = self.ws.observed_name(e.file, self.folded)
            name = self.names[e.file]
        except (ToolError, OSError) as exc:
            return "", str(exc)
        shown = self.ws.seen.get(name, {}).get(e.line)
        if shown is None:
            return "", f"line {e.line} was not shown to the model in full"
        if name not in self.files:
            try:
                current_name, digest = self.ws.read_digest(name)
                self.files[name] = (digest, None) if current_name == name else (None, "the cited file changed identity")
            except (ToolError, OSError) as exc:
                self.files[name] = (None, str(exc))
        now, problem = self.files[name]
        if problem is not None:
            return "", problem
        quote, digest = shown
        if digest != now:
            return "", "the file changed after the model read it"
        return quote, None


def check(e: Evidence, ws: Workspace) -> CheckedEvidence:
    return Verifier(ws).check(e)
