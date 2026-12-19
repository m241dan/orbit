"""A fake coder tree that keeps a history: each commit records the files it changed and its
parent, so a test can tell which changes reached the base, and which were set aside."""

from collections.abc import Sequence

from orbit.agent.application.ports import Merge, Replay, Restore, SetAside
from orbit.agent.domain.commits import Commit
from tests.agent_fakes import FakeTree

ROOT = "base"
"""The commit the history starts from, the base's at first."""


class HistoryTree(FakeTree):
    """A coder tree whose commits change, in turn, the files each of ``changes`` names, its base
    moving to its head as its work merges, fast-forward. Setting commits aside keeps the tip
    under :attr:`kept`, by ref, and replays those after them as :attr:`replay` says; commits
    brought back from aside are made again on its tip, unless they're scripted to conflict, or,
    brought back for a fix, to come back as changes not committed or not at all. Every commit
    tracks the files :attr:`lasting` names, with their text, beside those changed up to it,
    unless :attr:`tracked` or :attr:`files` say otherwise."""

    def __init__(self, *changes: tuple[str, ...]) -> None:
        super().__init__()
        self.scripted = list(changes)
        self.tip = ROOT
        self.parents: dict[str, str] = {}
        self.touched: dict[str, tuple[str, ...]] = {}
        self.messages_of: dict[str, str] = {}
        self.kept: dict[str, str] = {}
        self.replay: Replay = "replayed"
        self.lasting: dict[str, str] = {}  # Path -> its text at every commit.
        self._made = 0

    async def commit(self, message: str) -> bool:
        self.commits.append(message)
        self.tip = self._make(self.tip, self.scripted.pop(0) if self.scripted else (), message)
        return True

    def _make(self, parent: str, changes: tuple[str, ...], message: str) -> str:
        """A new commit on ``parent`` changing ``changes``, with ``message``."""
        self._made += 1
        commit = f"c{self._made}"
        self.parents[commit] = parent
        self.touched[commit] = changes
        self.messages_of[commit] = message
        return commit

    async def head(self) -> str:
        return self.tip

    async def messages(self, commits: Sequence[str]) -> list[str]:
        return [self.messages_of[commit] for commit in commits]

    def ancestry(self, commit: str) -> list[str]:
        """The commits up to ``commit``, oldest first, the root left out."""
        return [] if commit == ROOT else [*self.ancestry(self.parents[commit]), commit]

    def _between(self, start: str, end: str) -> list[str]:
        """The commits up to ``end`` that aren't up to ``start``, oldest first."""
        before = set(self.ancestry(start))
        return [commit for commit in self.ancestry(end) if commit not in before]

    def contents(self, commit: str) -> set[str]:
        """The files changed by the commits up to ``commit``."""
        return {path for each in self.ancestry(commit) for path in self.touched[each]}

    async def tracked_files(self, commit: str) -> list[str]:
        tracked = await super().tracked_files(commit)
        return (
            tracked
            if commit in self.tracked
            else sorted(self.lasting.keys() | self.contents(commit))
        )

    async def read_files(self, commit: str, paths: Sequence[str]) -> dict[str, str]:
        lasting = {path for path in paths if (commit, path) not in self.files} & self.lasting.keys()
        found = await super().read_files(commit, [path for path in paths if path not in lasting])
        return {**found, **{path: self.lasting[path].strip() for path in lasting}}

    async def changed_files(self, start: str, end: str) -> list[str]:
        self.asked_changed.append((start, end))
        return sorted({path for each in self._between(start, end) for path in self.touched[each]})

    async def list_commits(self, start: str, end: str) -> list[Commit]:
        return [
            Commit(each, self.messages_of[each].splitlines()[0])
            for each in self._between(start, end)
        ]

    async def integrate(self) -> Merge:
        merge = self.merges.pop(0) if self.merges else Merge("merged")
        if merge.result == "merged":
            assert self.base in (ROOT, *self.ancestry(self.tip))  # Fast-forward only.
            self.base = self.tip
        return merge

    async def set_aside(self, start: str, end: str) -> SetAside:
        self.set_asides.append((start, end))
        ref = f"refs/orbit/set-aside/{self.tip}"
        self.kept[ref] = self.tip
        after = self._between(end, self.tip)
        self.tip = start if self.replay == "dropped" else self._replay(start, after)
        return SetAside(ref, self.replay)

    async def replay_aside(self, start: str, end: str) -> Replay:
        replay = await super().replay_aside(start, end)
        if replay == "replayed":
            self.tip = self._replay(self.tip, self._between(start, end))
        return replay

    async def restore_aside(self, start: str, end: str) -> Restore:
        restore = await super().restore_aside(start, end)
        if restore == "replayed":
            self.tip = self._replay(self.tip, self._between(start, end))
        return restore

    def _replay(self, onto: str, commits: Sequence[str]) -> str:
        """The tip of ``commits`` made again, in order, on ``onto``."""
        if not commits:
            return onto
        first, *rest = commits
        return self._replay(self._make(onto, self.touched[first], self.messages_of[first]), rest)
