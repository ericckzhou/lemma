"""One JSON Lines file per run: questions, replies and tool arguments, but not the output of the tools."""

import json
import logging
import time
from pathlib import Path

log = logging.getLogger("lemma")


class RunLog:
    def __init__(self, folder: Path) -> None:
        self.folder, self.path = folder, None

    def __call__(self, event: dict) -> None:
        """Never raises: a full disk shouldn't cost the caller a finished answer."""
        try:
            if self.path is None:
                self.folder.mkdir(parents=True, exist_ok=True)
                self.path = self.folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{event['run_id'][:8]}.jsonl"
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **event}, ensure_ascii=False) + "\n")
        except OSError:
            log.warning("could not write the run log", exc_info=True)
