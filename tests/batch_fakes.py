import asyncio
from collections.abc import Callable

from orbit.agent.application.ports import ReadFailed, StorageFailed
from orbit.agent.domain.storage_halt import StorageErrorKind
from orbit.execution import ignore_change
from orbit.protocol.batches import BatchSpec, BatchSummary, RepoProgress, RepoState, StageSpec

STAGES = (
    StageSpec(title="Analyse", goal="Survey the repository.", done="A bundle describes it."),
    StageSpec(title="Find bugs", goal="Find its bugs.", done="Each bug has a failing test."),
)


def spec(name: str = "bug-sweep", *repos: str) -> BatchSpec:
    return BatchSpec(name=name, repos=repos or ("/code/one", "/code/two"), stages=STAGES)


def progress(
    repo: str, state: RepoState = "queued", reason: str = "", stage: int = 0, phase: int = 0
) -> RepoProgress:
    return RepoProgress(
        repo=repo, workspace_id=None, stage=stage, state=state, reason=reason, phase=phase
    )


def summary(name: str = "bug-sweep", *repos: RepoProgress) -> BatchSummary:
    entries = tuple(entry.repo for entry in repos)
    return BatchSummary(name=name, spec=spec(name, *entries), state="running", repos=repos)


class FakeBatchStore:
    """Batches kept in memory, by name, in the order first saved, counting how often they're
    ``listed``. Saves and deletes fail while ``save_fails`` says why, only those of the batches
    ``fails_for`` picks if it's set, and listing fails while ``list_fails``."""

    def __init__(self, *batches: BatchSummary, list_fails: bool = False) -> None:
        self.kept = {batch.name: batch for batch in batches}
        self.listed = 0
        self.save_fails: str | None = None
        self.fails_for: Callable[[BatchSummary], bool] | None = None
        self.list_fails = list_fails

    async def save_batch(self, batch: BatchSummary) -> None:
        picked = self.fails_for is None or self.fails_for(batch)
        if self.save_fails is not None and picked:
            raise StorageFailed(
                self.save_fails, "orbit.db", self.save_fails, StorageErrorKind.UNKNOWN
            )
        self.kept[batch.name] = batch

    async def list_batches(self) -> list[BatchSummary]:
        self.listed += 1
        if self.list_fails:
            raise ReadFailed("Couldn't list the batches in orbit.db: disk I/O error")
        return list(self.kept.values())

    async def delete_batch(self, name: str) -> None:
        if self.save_fails is not None:
            raise StorageFailed(
                self.save_fails, "orbit.db", self.save_fails, StorageErrorKind.UNKNOWN
            )
        self.kept.pop(name, None)


class GatedBatchStore(FakeBatchStore):
    """A :class:`FakeBatchStore` whose saves, once ``saving`` is set, wait for ``gate``,
    counting the ``saves`` begun."""

    def __init__(self) -> None:
        super().__init__()
        self.gate = asyncio.Event()
        self.saving = asyncio.Event()
        self.saves = 0

    async def save_batch(self, batch: BatchSummary) -> None:
        self.saves += 1
        self.saving.set()
        await self.gate.wait()
        await super().save_batch(batch)


class HeldFailureStore(FakeBatchStore):
    """A :class:`FakeBatchStore` whose next save ``held`` picks, once it's set, waits for ``gate``
    with ``holding`` set, then calls ``on_release`` and fails; each save kept is noted in ``saved``
    by its first repository's state."""

    def __init__(self) -> None:
        super().__init__()
        self.held: Callable[[BatchSummary], bool] | None = None
        self.gate = asyncio.Event()
        self.holding = asyncio.Event()
        self.on_release: Callable[[], None] = ignore_change
        self.saved: list[RepoState] = []

    async def save_batch(self, batch: BatchSummary) -> None:
        if self.held is not None and self.held(batch):
            self.held = None
            self.holding.set()
            await self.gate.wait()
            self.on_release()
            raise StorageFailed(
                "disk I/O error", "orbit.db", "disk I/O error", StorageErrorKind.UNKNOWN
            )
        await super().save_batch(batch)
        self.saved.append(batch.repos[0].state)
