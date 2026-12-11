"""The MCP server: one tool, over stdio."""

import argparse
import os
import sys
import threading
from functools import partial
from pathlib import Path

import anyio
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from . import config, inference, loop
from .runlog import RunLog
from .schemas import Report
from .workspace import Workspace


def build(settings: config.Settings, llm: inference.Inference | None = None) -> FastMCP:
    model = llm or inference.make(settings.inference)
    most = settings.limits.max_questions
    mcp = FastMCP("lemma", instructions="Delegates small read-only questions about a local repository to a local model. "
                  "Check the cited lines before relying on an answer, above all one that says something does not exist.")
    one_at_a_time = anyio.Lock()  # a local server usually has one slot

    async def investigate(root: str, questions: list[str]) -> Report:
        ws, cancel = Workspace(root, settings), threading.Event()
        work = partial(loop.investigate, questions, ws, model, settings.limits, RunLog(settings.log_dir), cancel.is_set)
        async with one_at_a_time:
            try:
                return await anyio.to_thread.run_sync(work, abandon_on_cancel=True)
            finally:
                cancel.set()  # if the caller gave up, the thread stops at its next step

    mcp.add_tool(investigate, annotations=ToolAnnotations(title="Investigate a repository", readOnlyHint=True, openWorldHint=False),
                 description="Ask a local model to answer questions about a repository by reading it. root: absolute path of the "
                 "repository, inside a folder the owner approved. questions: specific, independently checkable; "
                 f"at most {most} per call.")
    return mcp


def main() -> None:
    p = argparse.ArgumentParser(prog="lemma-mcp")
    p.add_argument("--config", type=Path, default=Path(os.environ.get("LEMMA_CONFIG") or Path.home() / ".lemma" / "config.toml"))
    path = p.parse_args().config
    try:
        settings = config.load(path)
    except (OSError, ValueError) as exc:
        sys.exit(f"lemma-mcp: can't use {path}: {exc}")
    build(settings).run()


if __name__ == "__main__":
    main()
