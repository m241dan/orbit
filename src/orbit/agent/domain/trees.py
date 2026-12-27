from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class GitFailed:
    pass


@dataclass(frozen=True)
class NotTaken:
    pass


Tree = str | GitFailed | NotTaken

PathsChanged = Sequence[str] | GitFailed | NotTaken

WrittenTree = str | GitFailed

ListedPaths = list[str] | GitFailed


@dataclass(frozen=True)
class TreePair:
    """The trees a task's work went from, ``before``, and to, ``after``; either may be missing."""

    before: Tree
    after: Tree


@dataclass(frozen=True)
class ComparedTrees:
    """Two trees changes are compared between: from ``before`` to ``after``."""

    before: str
    after: str
