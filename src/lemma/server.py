"""The MCP server: one tool, over stdio."""

import argparse
import os
import re
import subprocess
import sys
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from functools import partial
from importlib.metadata import version
from pathlib import Path

import anyio
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from . import config, inference, loop
from .deadline import Deadline, Stopped
from .runlog import RunLog
from .schemas import Report
from .workspace import Workspace


def _git(source: Path, *args: str) -> str | None:
    # stdin is the MCP transport: the child must not inherit it.
    try:
        return subprocess.run(["git", "--no-optional-locks", "-C", str(source), *args], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, check=True, timeout=2).stdout
    except (OSError, subprocess.SubprocessError):
        return None


def loaded_revision(source: Path = Path(__file__).resolve().parents[2]) -> tuple[str | None, bool | None]:
    """The checkout containing the loaded module, if this is an editable install, and whether it has local changes.

    Either part is None when Git cannot tell: unknown, never assumed clean. Only the fact of a change is kept,
    never which files changed or how."""
    if not (source / ".git").exists():
        return None, None
    sha = (_git(source, "rev-parse", "--verify", "HEAD") or "").strip()
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", sha):
        return None, None
    status = _git(source, "status", "--porcelain")
    return sha, None if status is None else bool(status.strip())


@dataclass(eq=False)
class _Job:
    deadline: Deadline
    report: Report
    done: anyio.Event = field(default_factory=anyio.Event)
    scope: anyio.CancelScope | None = None
    result: Report | None = None
    error: Exception | None = None

    def cancel(self) -> None:
        self.deadline.cancel()
        if self.scope is not None:
            self.scope.cancel()


class _Runtime:
    def __init__(self, settings: config.Settings, model: inference.Inference, tasks: anyio.abc.TaskGroup,
                 git_sha: str | None, git_dirty: bool | None) -> None:
        self.settings, self.model, self.tasks = settings, model, tasks
        self.git_sha, self.git_dirty = git_sha, git_dirty
        self.admission = anyio.Lock()
        self.pending: set[_Job] = set()

    async def investigate(self, root: str, questions: list[str], deadline: Deadline,
                          out_of_scope: list[str] | None = None) -> Report:
        report = loop.new_report(self.model.model)
        report.stats.lemma_git_sha, report.stats.lemma_git_dirty = self.git_sha, self.git_dirty
        job = _Job(deadline, report)
        self.pending.add(job)
        self.tasks.start_soon(self._run, job, root, questions, out_of_scope or [])
        try:
            with anyio.move_on_after(max(0.0, deadline.remaining())):
                await job.done.wait()
        finally:
            if not job.done.is_set():
                job.cancel()
        if deadline.remaining() <= 0:
            return loop.stopped_report(job.report, len(questions), deadline, Stopped("limit_time"))
        if job.error is not None:
            raise job.error
        if job.result is not None:
            return job.result
        return loop.stopped_report(job.report, len(questions), deadline, Stopped("cancelled"))

    async def _run(self, job: _Job, root: str, questions: list[str], out_of_scope: list[str]) -> None:
        log = RunLog(self.settings.log_dir)
        admitted = None
        entered_loop = False
        try:
            with anyio.CancelScope() as job.scope:
                job.deadline.check()
                # The worker owns admission and resource cleanup, independently of the request task.
                async with self.admission:
                    admitted = time.monotonic()
                    job.deadline.check()
                    ws = await anyio.to_thread.run_sync(partial(Workspace, root, self.settings,
                                                                 check=job.deadline.check))
                    try:
                        job.deadline.check()
                        entered_loop = True
                        result = await loop.investigate(questions, ws, self.model, self.settings.limits,
                                                        log, deadline=job.deadline,
                                                        report=job.report, admitted=admitted,
                                                        out_of_scope=out_of_scope)
                    finally:
                        with anyio.CancelScope(shield=True):
                            await anyio.to_thread.run_sync(ws.close)
                    job.deadline.check()
                    job.result = result
        except Stopped as stop:
            job.result = loop.stopped_report(job.report, len(questions), job.deadline, stop)
        except Exception as error:
            job.error = error
        finally:
            try:
                if not entered_loop:
                    ended = time.monotonic()
                    outcome = (job.result.outcome if job.result is not None else "inference_error" if job.error
                               else "limit_time" if job.deadline.remaining() <= 0 else "cancelled")
                    with anyio.CancelScope(shield=True):
                        await anyio.to_thread.run_sync(log, {
                            "event": "end", "run_id": job.report.run_id, "outcome": outcome,
                            "lemma_git_sha": self.git_sha, "lemma_git_dirty": self.git_dirty,
                            "queue_seconds": (admitted if admitted is not None else ended) - job.deadline.started,
                            "active_seconds": ended - admitted if admitted is not None else 0,
                            "effort": self.model.reasoning_effort or "omitted", "effort_source": self.model.effort_source,
                        })
            finally:
                self.pending.discard(job)
                job.done.set()


def build(settings: config.Settings, llm: inference.Inference | None = None, *,
          git_sha: str | None = None, git_dirty: bool | None = None) -> FastMCP:
    @asynccontextmanager
    async def lifespan(app: FastMCP):
        owned = inference.make(settings.inference) if llm is None else None
        model = llm if llm is not None else owned
        assert model is not None
        try:
            async with anyio.create_task_group() as tasks:
                runtime = _Runtime(settings, model, tasks, git_sha, git_dirty)
                try:
                    yield runtime
                finally:
                    for job in runtime.pending:
                        job.cancel()
                    tasks.cancel_scope.cancel()
        finally:
            if owned is not None:
                with anyio.CancelScope(shield=True):
                    await owned.aclose()

    most = settings.limits.max_questions
    mcp = FastMCP("lemma", instructions="Delegates small read-only questions about a local repository to a local model. "
                  "Check the cited lines before relying on an answer, above all one that says something does not exist.",
                  lifespan=lifespan)

    async def investigate(root: str, questions: list[str], out_of_scope: list[str] | None = None) -> Report:
        deadline = Deadline(settings.limits.max_seconds)
        if not 1 <= len(questions) <= most:
            raise ValueError(f"send between 1 and {most} question(s) per task")
        runtime = mcp.get_context().request_context.lifespan_context
        return await runtime.investigate(root, questions, deadline, out_of_scope)

    mcp.add_tool(investigate, annotations=ToolAnnotations(title="Investigate a repository", readOnlyHint=True, openWorldHint=False),
                 description= 
                 "Delegate bounded, read-only repository investigations "
                 "to a local model that returns structured findings "
                 "with verified source citations. "
                 "Use for unfamiliar code, cross-file relationships, "
                 "callers, existing implementations, related tests, "
                 "and validation workflows before performing broad "
                 "repository searches yourself. "
                 "Prefer direct tools for simple known-file reads, "
                 "edits, and command execution. "
                 "root: absolute repository path inside an approved folder. "
                 "questions: specific, independently checkable; "
                 f"at most {most} per call. "
                 "out_of_scope: optional; what the questions deliberately leave out, one item per entry. Anything else "
                 "left unchecked makes the result incomplete.")

    return mcp


def main() -> None:
    p = argparse.ArgumentParser(prog="lemma-mcp")
    p.add_argument("--config", type=Path, default=Path(os.environ.get("LEMMA_CONFIG") or Path.home() / ".lemma" / "config.toml"))
    p.add_argument("--version", action="store_true", help="show the loaded package version and checkout revision")
    args = p.parse_args()
    git_sha, git_dirty = loaded_revision()
    if args.version:
        state = {True: "dirty", False: "clean", None: "changes unknown"}[git_dirty]
        print(f"lemma-mcp {version('lemma-mcp')} (git {git_sha}, {state})" if git_sha
              else f"lemma-mcp {version('lemma-mcp')} (git unavailable)")
        return
    try:
        settings = config.load(args.config)
    except (OSError, ValueError):
        sys.exit("lemma-mcp: configuration is unreadable or invalid")
    build(settings, git_sha=git_sha, git_dirty=git_dirty).run()


if __name__ == "__main__":
    main()
