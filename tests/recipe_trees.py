from collections.abc import Collection, Mapping, Sequence

from orbit.agent.application.ports import Merge
from tests.agent_fakes import FakeTree
from tests.habitat_fakes import FakeCheckouts


class CommittingTree(FakeTree):
    """A :class:`FakeTree` holding ``files`` at its base whose commits hold the files the
    coder's checkout, ``checkouts``' copy at :attr:`path`, changed over the base, and whose merge
    moves the base to the head, as git's would; :meth:`move_base` lands files elsewhere."""

    def __init__(self, checkouts: FakeCheckouts, files: Mapping[str, str]) -> None:
        super().__init__()
        self.checkouts = checkouts
        self._hold(self.base, files)

    def _hold(self, commit: str, files: Mapping[str, str]) -> None:
        self.tracked[commit] = sorted(files)
        for path, text in files.items():
            self.files[commit, path] = text

    def _resolve(self, commit: str) -> str:
        return commit if commit in self.tracked else self.base

    def read_at(self, commit: str) -> dict[str, str]:
        held = self._resolve(commit)
        return {path: self.files[held, path] for path in self.tracked[held]}

    async def commit(self, message: str) -> bool:
        made = await super().commit(message)
        changes = self.checkouts.copy_changes.get(self.path, {})
        files = {**self.read_at(self.base), **changes}
        self._hold(await self.head(), {path: text for path, text in files.items() if text})
        return made

    async def changed_files(self, start: str, end: str) -> list[str]:
        self.asked_changed.append((start, end))
        before, after = self.read_at(start), self.read_at(end)
        return sorted(
            path for path in before.keys() | after.keys() if before.get(path) != after.get(path)
        )

    async def find_tracked(self, commit: str, paths: Collection[str]) -> frozenset[str]:
        return await super().find_tracked(self._resolve(commit), paths)

    async def read_files(self, commit: str, paths: Sequence[str]) -> dict[str, str]:
        return await super().read_files(self._resolve(commit), paths)

    async def integrate(self) -> Merge:
        merge = await super().integrate()
        if merge.result == "merged":
            self.base = await self.head()
        return merge

    def move_base(self, files: Mapping[str, str]) -> None:
        moved = f"{self.base}-moved"
        self._hold(moved, {**self.read_at(self.base), **files})
        self.base = moved
