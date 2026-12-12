"""Read-only access to one approved repository. Everything the model can touch goes through here."""

import hashlib
import os
import time
from collections.abc import Iterator
from fnmatch import fnmatch
from pathlib import Path, PurePosixPath

import regex

from .config import Settings

MAX_FILE_BYTES = 5_000_000
MAX_LINE = 500  # characters of one line shown to the model
MAX_MATCHES = 250
GREP_SECONDS = 10.0


class ToolError(Exception):
    """A problem the model is told about, so it can try something else."""


class Refused(ToolError):
    """The request reached outside the boundary."""


def _matches(name: str, patterns: list[str]) -> bool:
    return any(fnmatch(name.lower(), p.lower()) for p in patterns)


class Workspace:
    def __init__(self, root: str | Path, settings: Settings) -> None:
        self.denied, self.skipped, self.max_chars = settings.denied, settings.skipped, settings.limits.max_tool_chars
        # Lines this run has shown the model in full: file name -> line number -> (text, hash of the file then).
        # Evidence may cite only these (evidence.py). Lines cut or left out of a result are never recorded.
        self.seen: dict[str, dict[int, tuple[str, str]]] = {}
        # Checked before anything resolves it: just looking up a network path can send this account's sign-in to that server.
        if str(root).replace("\\", "/").startswith("//") or not Path(root).is_absolute():
            raise Refused("root must be an absolute path on this computer")
        self.root = Path(root).resolve()
        home = next((r for r in (a.resolve() for a in settings.approved_roots) if self.root.is_relative_to(r)), None)
        if home is None or any(_matches(p, self.denied) for p in self.root.relative_to(home).parts):
            raise Refused("root is not inside an approved folder")
        if not self.root.is_dir():
            raise ToolError("root is not a folder")

    def resolve(self, path: str) -> Path:
        """A model-supplied path as a real one inside the root, links followed. Raises Refused if it leads elsewhere."""
        path = str(path).replace("\\", "/")
        if path.startswith("/") or ":" in path:  # ":" covers drives and NTFS streams (".env::$DATA")
            raise Refused("use a path relative to the repository root")
        try:
            p = (self.root / path).resolve()
        except (OSError, ValueError) as exc:
            raise ToolError("not a usable path") from exc
        if not p.is_relative_to(self.root):
            raise Refused("path is outside the repository")
        if any(_matches(part, self.denied) for part in p.relative_to(self.root).parts):
            raise Refused("that file is off limits")
        return p

    def name(self, p: Path) -> str:
        return p.relative_to(self.root).as_posix()

    def text(self, p: Path) -> str:
        if not p.is_file():
            raise ToolError("no such file")
        if p.stat().st_size > MAX_FILE_BYTES:
            raise ToolError("file is too large")
        data = p.read_bytes()
        if b"\0" in data[:4096]:
            raise ToolError("not a text file")
        return data.decode("utf-8", "replace")

    @staticmethod
    def digest(text: str) -> str:
        return hashlib.sha256(text.encode()).hexdigest()

    def _saw(self, name: str, text: str, lines: list[tuple[int, str]]) -> None:
        digest = self.digest(text)
        for n, line in lines:
            if len(line) <= MAX_LINE:  # a line shown cut was not seen in full
                self.seen.setdefault(name, {})[n] = (line, digest)

    def files(self, base: Path) -> Iterator[Path]:
        for folder, dirs, names in os.walk(base, followlinks=False):
            dirs[:] = sorted(d for d in dirs if not _matches(d, self.denied + self.skipped))
            for n in sorted(names):
                try:
                    p = self.resolve(self.name(Path(folder) / n))  # again for each file: a link may point outside
                except ToolError:
                    continue
                if p.is_file():
                    yield p

    # ---- the tools. Anything left out of a result is said in the result: a silent cut reads as proof of absence.

    def _clip(self, lines: list[str], note: str = "") -> tuple[str, int]:
        """The result text, and how many of `lines` it holds."""
        size = 0
        for i, line in enumerate(lines):
            size += len(line) + 1
            if size > self.max_chars:
                return "\n".join(lines[:i]) + f"\n(INCOMPLETE: {len(lines) - i} more lines not shown. Narrow the request.)" + note, i
        return "\n".join(lines) + note, len(lines)

    def read(self, path: str, offset: int = 1, limit: int = 2000) -> str:
        p = self.resolve(path)
        text = self.text(p)
        lines = text.splitlines()
        start, count = max(int(offset), 1), max(int(limit), 1)
        shown = [f"{n}\t{x[:MAX_LINE]}{' (line cut)' if len(x) > MAX_LINE else ''}"
                 for n, x in enumerate(lines[start - 1:start - 1 + count], start)]
        if not shown:
            return f"(no lines here; the file has {len(lines)})"
        whole = len(shown) == len(lines)
        out, kept = self._clip(shown, "" if whole else f"\n(Lines {start} to {start + len(shown) - 1} of {len(lines)} requested.)")
        self._saw(self.name(p), text, [(n, lines[n - 1]) for n in range(start, start + kept)])
        return out

    def glob(self, pattern: str) -> str:
        pattern = str(pattern).replace("\\", "/")
        if pattern.startswith("/") or ":" in pattern or ".." in pattern:
            raise Refused("use a pattern relative to the repository root")
        names = [n for n in map(self.name, self.files(self.root)) if PurePosixPath(n).full_match(pattern, case_sensitive=False)]
        return self._clip(names)[0] if names else "No files found."

    def grep(self, pattern: str, path: str = ".", glob: str | None = None, ignore_case: bool = False) -> str:
        if len(pattern) > 500:
            raise ToolError("pattern is too long")
        try:
            rx = regex.compile(pattern, regex.IGNORECASE if ignore_case else 0)
        except regex.error as exc:
            raise ToolError(f"bad pattern: {exc}") from exc
        base = self.resolve(path)
        if not base.exists():
            raise ToolError("no such file or folder")
        found, hits, unread, end = [], [], 0, time.monotonic() + GREP_SECONDS

        def result(note: str) -> str:
            out, kept = self._clip(found, note)
            by_file: dict[str, tuple[str, list[tuple[int, str]]]] = {}
            for name, text, i, line in hits[:kept]:
                by_file.setdefault(name, (text, []))[1].append((i, line))
            for name, (text, lines) in by_file.items():
                self._saw(name, text, lines)
            return out

        for p in [base] if base.is_file() else self.files(base):
            n = self.name(p)
            if glob and not self._wanted(n, glob):
                continue
            try:
                text = self.text(p)
            except (ToolError, OSError):
                unread += 1
                continue
            lines = text.splitlines()
            for i, line in enumerate(lines, 1):
                left = end - time.monotonic()
                try:
                    if left <= 0:
                        raise TimeoutError
                    hit = rx.search(line, timeout=left)
                except TimeoutError:
                    raise ToolError("the search took too long; simplify the pattern or search fewer files") from None
                if hit:
                    found.append(f"{n}:{i}:{line[:MAX_LINE]}")
                    hits.append((n, text, i, line))
                    if len(found) >= MAX_MATCHES:
                        return result(f"\n(INCOMPLETE: stopped at {MAX_MATCHES} matches. Narrow the search.)")
        note = f"\n({unread} binary or very large files were not searched.)" if unread else ""
        if found:
            return result(note)
        return ("No matches found." if ignore_case else "No matches found (case-sensitive; set ignore_case to widen).") + note

    @staticmethod
    def _wanted(name: str, glob: str) -> bool:
        """`*.py` filters by file name anywhere; a pattern with a slash matches the whole path."""
        if "/" in glob:
            return PurePosixPath(name).full_match(glob, case_sensitive=False)
        return fnmatch(name.rsplit("/", 1)[-1].lower(), glob.lower())
