from collections.abc import Mapping, Sequence

from orbit.agent.application.ports import Merge, Replay, Restore, SetAside
from orbit.agent.domain.commits import Commit
from tests.agent_fakes import FakeTree

ROOT = "base"


class HistoryTree(FakeTree):
    """A coder tree whose commits change, in turn, the files each of ``changes`` names, its base
    moving to its head as its work merges. Setting commits aside keeps the tip under :attr:`kept`
    and replays those after them as :attr:`replay` says, and commits brought back are made again on
    its tip unless they're scripted otherwise. Work written but not committed makes a tree of its
    own on the tip, leaving the tip where it is. A file read at a commit that changed it holds its
    text in :attr:`texts`, if named there; one named in :attr:`dropping` as the next commit is made
    is deleted by it."""

    def __init__(self, *changes: tuple[str, ...]) -> None:
        super().__init__()
        self.scripted = list(changes)
        self.tip = ROOT
        self.parents: dict[str, str] = {}
        self.touched: dict[str, tuple[str, ...]] = {}
        self.messages_of: dict[str, str] = {}
        self.kept: dict[str, str] = {}
        self.replay: Replay = "replayed"
        self.lasting: dict[str, str] = {}
        self.texts: dict[str, str] = {}
        self.dropping: set[str] = set()
        self.deleted: dict[str, frozenset[str]] = {}
        self._made = 0

    async def commit(self, message: str) -> bool:
        self.commits.append(message)
        self.tip = self._make(self.tip, self.scripted.pop(0) if self.scripted else (), message)
        return True

    def _make(self, parent: str, changes: tuple[str, ...], message: str) -> str:
        self._made += 1
        commit = f"c{self._made}"
        self.parents[commit] = parent
        self.touched[commit] = changes
        self.messages_of[commit] = message
        self.deleted[commit] = frozenset(self.dropping & set(changes))
        self.dropping -= set(changes)
        return commit

    def commit_as_agent(self, changes: tuple[str, ...]) -> None:
        """Commit ``changes`` on the tip as an agent would itself, not through Orbit."""
        self.tip = self._make(self.tip, changes, "Commit of the agent's own.")

    def take_put(self, files: Mapping[str, str | None]) -> None:
        """Have the next commit hold a put's ``files``, deleting each whose text is ``None``."""
        self.texts.update({path: text for path, text in files.items() if text is not None})
        self.dropping |= {path for path, text in files.items() if text is None}
        self.scripted[0] = (*self.scripted[0], *files)

    def _find_deleted(self, commit: str) -> set[str]:
        return {path for each in self.ancestry(commit) for path in self.deleted.get(each, ())}

    def write_work(self, changes: tuple[str, ...]) -> str:
        return self._make(self.tip, changes, "Uncommitted work.") if changes else self.tip

    def find_toucher(self, commit: str, path: str) -> str:
        return [each for each in self.ancestry(commit) if path in self.touched[each]][-1]

    async def head(self) -> str:
        return self.tip

    async def messages(self, commits: Sequence[str]) -> list[str]:
        return [self.messages_of[commit] for commit in commits]

    def ancestry(self, commit: str) -> list[str]:
        return [] if commit == ROOT else [*self.ancestry(self.parents[commit]), commit]

    def _between(self, start: str, end: str) -> list[str]:
        before = set(self.ancestry(start))
        return [commit for commit in self.ancestry(end) if commit not in before]

    def contents(self, commit: str) -> set[str]:
        return {path for each in self.ancestry(commit) for path in self.touched[each]}

    async def tracked_files(self, commit: str) -> list[str]:
        tracked = await super().tracked_files(commit)
        return (
            tracked
            if commit in self.tracked
            else sorted((self.lasting.keys() | self.contents(commit)) - self._find_deleted(commit))
        )

    def _read(self, commit: str, paths: Sequence[str], method: str) -> dict[str, str]:
        unscripted = {path for path in paths if (commit, path) not in self.files}
        written = unscripted & self.texts.keys() & self.contents(commit)
        lasting = (unscripted - written) & self.lasting.keys()
        found = super()._read(commit, [p for p in paths if p not in written | lasting], method)
        return {**found, **self._read_unscripted(written, lasting)}

    def _read_unscripted(self, written: set[str], lasting: set[str]) -> dict[str, str]:
        texts = {path: self.texts[path] for path in written}
        kept = {path: self.lasting[path] for path in lasting}
        return {**kept, **texts}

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
            assert self.base in (ROOT, *self.ancestry(self.tip))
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
        if not commits:
            return onto
        first, *rest = commits
        return self._replay(self._make(onto, self.touched[first], self.messages_of[first]), rest)
