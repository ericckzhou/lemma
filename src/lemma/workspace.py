"""Read-only access to one approved repository. Everything the model can touch goes through here."""

import hashlib
import os
import re
import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack, closing, contextmanager, nullcontext
from dataclasses import dataclass
from fnmatch import fnmatch
from itertools import groupby
from pathlib import Path, PurePosixPath

import regex

from . import _filesystem
from .config import DEFAULT_DENIED, Settings

MAX_FILE_BYTES = 5_000_000
MAX_LINE = 500  # characters of one line shown to the model
MAX_MATCHES = 250
GREP_SECONDS = 10.0
_READ_CHUNK = 65536
SeenLines = dict[str, dict[int, tuple[str, str]]]


class ToolError(Exception):
    """A problem the model is told about, so it can try something else."""


class Refused(ToolError):
    """The request reached outside the boundary."""


class _SearchTimeout(Exception):
    pass


@dataclass
class _Coverage:
    policy: int = 0
    failed: int = 0
    unread: int = 0
    hidden: int = 0
    clipped_lines: int = 0
    caps: int = 0
    timed_out: int = 0

    def summary(self) -> str:
        reasons = [f"{count} {label}" for count, label in (
            (self.policy, "policy exclusions"),
            (self.failed, "access or traversal failures"),
            (self.unread, "binary, oversized, or unreadable files"),
            (self.hidden, "results omitted by the character limit"),
            (self.clipped_lines, "matching lines shortened"),
            (self.caps, "match or character limits reached"),
            (self.timed_out, "tool-local timeouts"),
        ) if count]
        return "INCOMPLETE: " + "; ".join(reasons) + "." if reasons else ""

    def add(self, other: "_Coverage") -> None:
        for key, count in vars(other).items():
            setattr(self, key, getattr(self, key) + count)


def _names_git(pattern: str) -> int:
    """1 when a pattern asks for Git metadata itself: leaving that out is an omission worth reporting."""
    return int(".git" in pattern.replace("\\", "/").split("/"))


def _matches(name: str, patterns: list[str]) -> bool:
    return any(fnmatch(name.lower(), p.lower()) for p in patterns)


class Workspace:
    def __init__(self, root: str | Path, settings: Settings, *, check: Callable[[], float] = lambda: float("inf")) -> None:
        self._check = check
        check()
        self.denied = list(dict.fromkeys((*DEFAULT_DENIED, *settings.denied)))
        self.skipped, self.max_chars = settings.skipped, settings.limits.max_tool_chars
        self.search_omissions = self.search_caps = 0
        self.search_coverage: dict[str, _Coverage] = {}
        self.files_read = self.bytes_read = 0
        self.repeated_reads = self.overlapping_ranges = self.overlapping_lines = self.compacted_lines = 0
        self._read_names: set[str] = set()
        # Lines this run showed in full, with the digest of the text they came from.
        self.seen: SeenLines = {}
        self.root = self._absolute(root)
        approved = []
        for path in settings.approved_roots:
            check()
            approved.append(self._absolute(path))
        anchor = max((p for p in approved if self.root.is_relative_to(p)), key=lambda p: len(p.parts), default=None)
        if anchor is None:
            raise Refused("root is not inside an approved folder")
        suffix = self.root.relative_to(anchor).parts
        with ExitStack() as chain:
            with self._filesystem_errors():
                check()
                home = chain.enter_context(_filesystem.open_root(str(anchor)))
                check()
                if not home.directory:
                    raise ToolError("approved root is not a folder")
                if os.name == "nt":
                    for part in home.path.split("\\")[3:]:  # components after the native volume name
                        self._authorize_name(part)
                self._root, _ = self._descend(chain, home, suffix, directory=True)
                if not self._root.directory:
                    raise ToolError("root is not a folder")
            self._chain = chain.pop_all()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self) -> None:
        self._chain.close()

    def _authorize_name(self, name: str, *, native_root: bool = False) -> None:
        if (not name or any(ch in name for ch in ("\0", "/", ":"))
                or ("\\" in name and (os.name == "nt" or not native_root))
                or name in (".", "..") or _matches(name, self.denied)):
            raise Refused("that path is off limits")
        if os.name == "nt" and (name.endswith((".", " ")) or os.path.isreserved(name)
                               or any(0xD800 <= ord(ch) <= 0xDFFF for ch in name)):
            raise Refused("that Windows path is off limits")

    def _absolute(self, value: str | Path) -> Path:
        raw = str(value)
        if os.name == "nt":
            raw = raw.replace("\\", "/")
        # This is deliberately lexical. Resolving a network path can send this account's sign-in.
        if raw.startswith("//") or (os.name == "nt" and not re.match(r"^[A-Za-z]:/", raw)):
            raise Refused("root must be an absolute path on this computer")
        path = Path(raw)
        if not path.is_absolute():
            raise Refused("root must be an absolute path on this computer")
        for part in path.parts[1:]:
            self._authorize_name(part, native_root=True)
        return path

    def _relative(self, path: str) -> tuple[str, ...]:
        path = str(path).replace("\\", "/")
        if path.startswith("/") or ":" in path:
            raise Refused("use a path relative to the repository root")
        parts: list[str] = []
        for part in path.split("/"):
            if part in ("", "."):
                continue
            if part == "..":
                if not parts:
                    raise Refused("path is outside the repository")
                parts.pop()
            else:
                self._authorize_name(part)
                parts.append(part)
        return tuple(parts)

    @staticmethod
    @contextmanager
    def _filesystem_errors():
        try:
            yield
        except _filesystem.UnsafePath as exc:
            raise Refused(str(exc)) from exc
        except OSError as exc:
            raise ToolError("no such file or folder, or access was refused") from exc

    def _descend(self, chain: ExitStack, parent, parts: tuple[str, ...], *,
                 data: bool = False, directory: bool = False):
        actual: list[str] = []
        self._check()
        for i, part in enumerate(parts):
            if not parent.directory:
                raise ToolError("no such file or folder")
            self._authorize_name(part)
            last = i == len(parts) - 1
            parent = chain.enter_context(parent.child(part, data=data and last, directory=directory or not last))
            self._check()
            self._authorize_name(parent.name)
            actual.append(parent.name)
        return parent, "/".join(actual)

    @contextmanager
    def _open(self, parts: tuple[str, ...], *, data: bool = False, directory: bool = False):
        with ExitStack() as chain, self._filesystem_errors():
            yield self._descend(chain, self._root, parts, data=data, directory=directory)

    def _read_bytes(self, path: str) -> tuple[str, bytearray]:
        with self._open(self._relative(path), data=True) as (file, name):
            if file.directory:
                raise ToolError("no such file")
            if file.size > MAX_FILE_BYTES:
                raise ToolError("file is too large")
            payload = bytearray()
            self.files_read += 1
            # Bound the bytes actually read even if the file grows after the handle's size check.
            while True:
                self._check()
                chunk = file.read(min(_READ_CHUNK, MAX_FILE_BYTES + 1 - len(payload)))
                self._check()
                if not chunk:
                    break
                self.bytes_read += len(chunk)
                payload.extend(chunk)
                if len(payload) > MAX_FILE_BYTES:
                    raise ToolError("file is too large")
            if b"\0" in payload[:4096]:
                raise ToolError("not a text file")
            return name, payload

    def read_digest(self, path: str) -> tuple[str, str]:
        name, raw = self._read_bytes(path)
        return name, hashlib.sha256(raw).hexdigest()

    def _saw(self, name: str, digest: str, lines: list[tuple[int, str]]) -> None:
        for n, line in lines:
            if len(line) <= MAX_LINE:  # a line shown cut was not seen in full
                self.seen.setdefault(name, {})[n] = (line, digest)

    def observed_name(self, path: str, folded: set[str]) -> str:
        parts = self._relative(path)
        name = "/".join(parts)
        if os.name == "nt" and name not in self.seen and name.lower() in folded:
            # Resolve alternate case through authorized metadata. Case-sensitive NTFS
            # directories can contain distinct files whose names fold to the same key.
            with self._open(parts) as (_, actual):
                return actual
        return name

    def files(self, base: tuple[str, ...], coverage: _Coverage, check: Callable[[], object]) -> Iterator[str]:
        pending = [base]
        while pending:
            check()
            folder = pending.pop()
            try:
                with self._open(folder, directory=True) as (directory, _):
                    entries = []
                    with closing(directory.entries()) as source:
                        for entry in source:
                            check()
                            entries.append(entry)
                    entries.sort(key=lambda entry: entry.name)
            except Refused:
                coverage.policy += 1
                continue
            except ToolError:
                coverage.failed += 1
                continue
            subdirs = []
            for entry in entries:
                check()
                if entry.name == ".git":  # Git metadata is never source: a fixed exclusion the tools state, not an omission
                    continue
                path = (*folder, entry.name)
                if entry.excluded:
                    coverage.policy += 1
                    continue
                try:
                    self._authorize_name(entry.name)
                    directory = entry.directory
                    if directory is not True:
                        with self._open(path) as (file, name):
                            if directory is False and file.directory:
                                coverage.failed += 1
                                continue
                            directory = file.directory
                    if directory:
                        if _matches(entry.name, self.skipped):
                            coverage.policy += 1
                        else:
                            subdirs.append(path)
                        continue
                except Refused:
                    coverage.policy += 1
                    continue
                except ToolError:
                    coverage.failed += 1
                    continue
                yield name
            pending.extend(reversed(subdirs))

    def _record_search(self, tool: str, coverage: _Coverage) -> None:
        self.search_coverage.setdefault(tool, _Coverage()).add(coverage)
        self.search_omissions += coverage.policy + coverage.failed + coverage.unread + coverage.hidden
        self.search_caps += coverage.caps + coverage.timed_out

    def search_warnings(self) -> list[str]:
        return [f"{tool}: {coverage.summary()}" for tool, coverage in sorted(self.search_coverage.items())
                if coverage.summary()]

    def _search_result(self, tool: str, lines: list[str], empty: str, coverage: _Coverage) -> tuple[str, int]:
        marker = coverage.summary()
        kept = self._fit_lines(lines, self.max_chars - (len(marker) + 3 if marker else 0))
        if kept < len(lines):
            coverage.caps += 1
            # Reserve space for the largest possible marker before deciding which lines are visible.
            coverage.hidden = len(lines)
            kept = self._fit_lines(lines, self.max_chars - len(coverage.summary()) - 3)
            coverage.hidden = len(lines) - kept
        self._record_search(tool, coverage)
        body = "\n".join(lines[:kept]) if lines else empty
        marker = coverage.summary()
        if marker:
            if body and len(body) + len(marker) + 3 <= self.max_chars:
                return f"{body}\n({marker})", kept
            body = f"({marker})"
        return (body if len(body) <= self.max_chars else "(INCOMPLETE)"[:self.max_chars]), kept

    # ---- the tools. Anything left out of a result is said in the result: a silent cut reads as proof of absence.

    def _fit_lines(self, lines: list[str], room: int) -> int:
        size = 0
        for i, line in enumerate(lines):
            self._check()
            size += len(line) + bool(i)
            if size > room:
                return i
        return len(lines)

    def _clip(self, lines: list[str], note: str, counts: list[int]) -> tuple[str, int]:
        kept = self._fit_lines(lines, self.max_chars - len(note) - 1)
        if kept == len(lines):
            return "\n".join([*lines, note]), kept
        # Reserve the widest omission count, then report the actual count.
        notice = f"(INCOMPLETE: {sum(counts)} more lines not shown. Narrow the request.)"
        kept = self._fit_lines(lines, self.max_chars - len(notice) - len(note) - 2)
        notice = f"(INCOMPLETE: {sum(counts[kept:])} more lines not shown. Narrow the request.)"
        result = "\n".join([*lines[:kept], notice, note])
        if len(result) > self.max_chars:
            return "(INCOMPLETE)"[:self.max_chars], 0
        return result, kept

    def read(self, path: str, offset: int = 1, limit: int = 2000) -> str:
        return self.read_with_history({}, path, offset, limit)

    def read_with_history(self, prior_evidence: SeenLines, /, path: str, offset: int = 1, limit: int = 2000) -> str:
        """Read current bytes. Refer to identical lines only if the caller confirms they remain in the prompt."""
        name, raw = self._read_bytes(path)
        self.repeated_reads += name in self._read_names
        self._read_names.add(name)
        lines = raw.decode("utf-8", "replace").splitlines()
        start, count = max(int(offset), 1), max(int(limit), 1)
        requested = lines[start - 1:start - 1 + count]
        if not requested:
            return f"(no lines here; the file has {len(lines)})"
        digest = hashlib.sha256(raw).hexdigest()
        previous = prior_evidence.get(name, {})

        def already_shown(entry: tuple[int, str]) -> bool:
            self._check()
            n, line = entry
            return previous.get(n) == (line, digest)

        shown, counts, compacted = [], [], []
        for overlap, group in groupby(enumerate(requested, start), already_shown):
            entries = list(group)
            rendered = [f"{n}\t{x[:MAX_LINE]}{' (line cut)' if len(x) > MAX_LINE else ''}" for n, x in entries]
            if overlap:
                self.overlapping_ranges += 1
                self.overlapping_lines += len(entries)
                first, last = entries[0][0], entries[-1][0]
                span = f"Line {first}" if first == last else f"Lines {first} to {last}"
                reference = f"({span} unchanged; see earlier tool output for this file.)"
                if len(reference) < sum(map(len, rendered)) + len(rendered) - 1:
                    shown.append(reference)
                    counts.append(len(entries))
                    compacted.append(len(entries))
                    continue
            shown.extend(rendered)
            counts.extend([1] * len(entries))
            compacted.extend([0] * len(entries))
        whole = len(requested) == len(lines)
        size = f"The file has {len(lines)} line{'s' if len(lines) != 1 else ''}."
        note = f"({size})" if whole else f"(Lines {start} to {start + len(requested) - 1} of {len(lines)} requested.)"
        out, kept = self._clip(shown, note, counts)
        self.compacted_lines += sum(compacted[:kept])
        self._saw(name, digest, list(enumerate(requested[:sum(counts[:kept])], start)))
        return out

    def glob(self, pattern: str) -> str:
        pattern = str(pattern).replace("\\", "/")
        if pattern.startswith("/") or ":" in pattern or ".." in pattern:
            raise Refused("use a pattern relative to the repository root")
        coverage = _Coverage(policy=_names_git(pattern))
        names = [n for n in self.files((), coverage, self._check)
                 if PurePosixPath(n).full_match(pattern, case_sensitive=False)]
        return self._search_result("Glob", names, "No files found in the searched scope.", coverage)[0]

    def grep(self, pattern: str, path: str = ".", glob: str | None = None, ignore_case: bool = False) -> str:
        if len(pattern) > 500:
            raise ToolError("pattern is too long")
        try:
            rx = regex.compile(pattern, regex.IGNORECASE if ignore_case else 0)
        except regex.error as exc:
            raise ToolError(f"bad pattern: {exc}") from exc
        coverage = _Coverage(policy=_names_git(glob or ""))
        end = time.monotonic() + GREP_SECONDS

        def search_time() -> float:
            left = min(end - time.monotonic(), self._check())
            if left <= 0:
                raise _SearchTimeout
            return left

        base = self._relative(path)
        try:
            with self._open(base) as (node, name):
                candidates = self.files(base, coverage, search_time) if node.directory else iter((name,))
        except Refused:
            raise
        except ToolError as exc:
            coverage.failed += 1
            self._record_search("Grep", coverage)
            raise ToolError(f"{exc} ({coverage.summary()})") from exc  # the same reason Read gives, never a path

        found: list[str] = []
        hits: list[tuple[str, str, int, str]] = []
        try:
            with closing(candidates) if hasattr(candidates, "close") else nullcontext(candidates):
                for n in candidates:
                    search_time()
                    if glob and not self._wanted(n, glob):
                        continue
                    try:
                        n, raw = self._read_bytes(n)
                    except Refused:
                        coverage.policy += 1
                        continue
                    except (ToolError, OSError):
                        coverage.unread += 1
                        continue
                    digest = None
                    for i, line in enumerate(raw.decode("utf-8", "replace").splitlines(), 1):
                        try:
                            hit = rx.search(line, timeout=search_time())
                        except TimeoutError:
                            self._check()
                            raise _SearchTimeout from None
                        if hit:
                            cut = len(line) > MAX_LINE
                            coverage.clipped_lines += cut
                            found.append(f"{n}:{i}:{line[:MAX_LINE]}" + (" (line cut)" if cut else ""))
                            if digest is None:
                                digest = hashlib.sha256(raw).hexdigest()
                            hits.append((n, digest, i, line))
                            if len(found) >= MAX_MATCHES:
                                coverage.caps += 1
                                break
                    if coverage.caps:
                        break
        except _SearchTimeout:
            coverage.timed_out += 1
        empty = ("No matches found in the searched scope." if ignore_case
                 else "No matches found in the searched scope (case-sensitive; set ignore_case to widen).")
        out, kept = self._search_result("Grep", found, empty, coverage)
        for n, digest, i, line in hits[:kept]:
            self._saw(n, digest, [(i, line)])
        return out


    @staticmethod
    def _wanted(name: str, glob: str) -> bool:
        """`*.py` filters by file name anywhere; a pattern with a slash matches the whole path."""
        if "/" in glob:
            return PurePosixPath(name).full_match(glob, case_sensitive=False)
        return fnmatch(name.rsplit("/", 1)[-1].lower(), glob.lower())
