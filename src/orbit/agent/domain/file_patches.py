from dataclasses import dataclass
from typing import Literal

FileChange = Literal["added", "changed", "deleted"]


@dataclass(frozen=True)
class FilePatch:
    """What one commit did to one file: ``change``, from ``old_path`` to ``new_path``, the same
    path unless it was renamed, with the lines it ``removed`` and ``added``, each without its
    line end."""

    old_path: str
    new_path: str
    change: FileChange
    removed: tuple[str, ...] = ()
    added: tuple[str, ...] = ()
