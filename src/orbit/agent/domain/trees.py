from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class GitFailed:
    pass


@dataclass(frozen=True)
class NotTaken:
    pass


Tree = str | GitFailed | NotTaken

ChangedFiles = Sequence[str] | GitFailed | NotTaken

WrittenTree = str | GitFailed

ListedFiles = list[str] | GitFailed
