from collections.abc import Collection, Mapping, Sequence
from pathlib import Path

from orbit.agent.application.ports import Merge, SetAside, TreeFailed
from orbit.agent.domain.commits import Commit
from orbit.agent.external.git_tree import set_up_tree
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


class AsideTree(CommittingTree):
    """A :class:`CommittingTree` whose ``set_aside`` leaves the head holding the base's files, as
    setting aside the work beneath a task that changes no file of its own would."""

    async def set_aside(self, start: str, end: str) -> SetAside:
        aside = await super().set_aside(start, end)
        self._hold(await self.head(), self.read_at(self.base))
        return aside


class SubjectReusingTree(AsideTree):
    """An :class:`AsideTree` whose second commit reuses its first's subject, as an agent's commit
    copying a held piece's subject from ``git log`` would."""

    async def list_commits(self, start: str, end: str) -> list[Commit]:
        listed = await super().list_commits(start, end)
        return [
            Commit(commit.id, "Subject of c1") if commit.id == "c2" else commit for commit in listed
        ]


class SettingUpTree(CommittingTree):
    """A :class:`CommittingTree` whose ``prepare`` runs its setup through its tree's setup runner,
    as ``CheckoutCoderTree.prepare`` does, raising :class:`TreeFailed` when it fails."""

    async def prepare(self, keep: bool) -> str:
        path = await super().prepare(keep)
        if self.setup is not None and self.setup_runners is not None:
            failure = await self.setup_runners.tree(self.setup, path)
            if failure is not None:
                raise TreeFailed(f"Setting up the coder's tree failed: {failure}")
        return path


class StampedTree(CommittingTree):
    """A :class:`CommittingTree` whose ``prepare`` sets it up as ``CheckoutCoderTree.prepare``
    does, and ``set_up`` as ``CheckoutCoderTree.set_up`` does, with its tree's setup runners and
    a stamp kept in ``stamps``, so a setup whose command, watched files and image mark are
    unchanged doesn't run again."""

    def __init__(self, checkouts: FakeCheckouts, files: Mapping[str, str]) -> None:
        super().__init__(checkouts, files)
        self.stamps: list[str] = []

    async def prepare(self, keep: bool) -> str:
        path = await super().prepare(keep)
        await self.set_up()
        return path

    async def set_up(self) -> None:
        if self.setup_runners is not None:
            await set_up_tree(
                self.setup,
                Path(self.path),
                self._read_stamp,
                self.stamps.append,
                self.setup_runners,
            )

    def _read_stamp(self) -> str | None:
        return self.stamps[-1] if self.stamps else None
