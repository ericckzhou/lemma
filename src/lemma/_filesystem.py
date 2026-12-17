"""Read-only filesystem primitives shared by the workspace policy and platform backends."""

import os
import sys
from dataclasses import dataclass


class UnsafePath(OSError):
    """The filesystem cannot safely authorize this object."""


@dataclass(frozen=True)
class Entry:
    name: str
    directory: bool | None
    excluded: bool = False


def open_root(anchor: str):
    try:
        if os.name == "nt":
            from ._fs_windows import open_root as platform_open
        elif sys.platform == "linux":
            from ._fs_linux import open_root as platform_open
        else:
            raise UnsafePath("safe filesystem access is unavailable on this platform")
    except (AttributeError, ImportError, OSError) as exc:
        raise UnsafePath("safe filesystem access is unavailable on this platform") from exc
    return platform_open(anchor)
