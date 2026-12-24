import asyncio

from orbit.agent.application.failures import ReportedOnce
from orbit.agent.application.kept_value import KeptValue
from orbit.agent.application.ports import Publish, SessionStore
from orbit.agent.application.storage_halt import Halting
from orbit.agent.domain.reviews import ReviewPlanner, SuperReviewCount
from orbit.agent.domain.storage_halt import FailedWrite
from orbit.protocol import INTERNAL


class ReviewCount:
    """A failing load is reported, and a failing save halts the session. Nothing is saved while
    it's halted, nor until a load has worked, so a count never read can't replace the one saved."""

    def __init__(self, store: SessionStore, halt: Halting, publish: Publish) -> None:
        self._store = store
        self._loads = ReportedOnce(publish, INTERNAL)
        self.kept: KeptValue[SuperReviewCount] = KeptValue(
            FailedWrite.REVIEW_COUNT, store.save_review_count, halt
        )
        self._loading = asyncio.Lock()

    async def count_on(self, planner: ReviewPlanner) -> None:
        """Have ``planner`` count on from the count saved, unless that's been read already, can't
        be read, or ``planner`` counted on itself while it was, so it isn't rolled back."""
        async with self._loading:
            if self.kept.saved is None:
                await self._count_on(planner)

    async def recount_on(self, planner: ReviewPlanner) -> None:
        """Have ``planner`` count on from the count saved, read afresh, unless it can't be read or
        ``planner`` counted on itself while it was."""
        async with self._loading:
            self.forget()
            await self._count_on(planner)

    async def _count_on(self, planner: ReviewPlanner) -> None:
        before = planner.super_count
        count = await self.load()
        if count is not None and planner.super_count == before:
            planner.super_count = count

    async def load(self) -> SuperReviewCount | None:
        """The count saved; none when it can't be read, the first such failure since a load worked
        reported."""
        count = await self._loads.value(self._store.load_review_count())
        if count is not None:
            self.kept.mark_saved(count)
        return count

    def forget(self) -> None:
        """Forget the count read; nothing is saved until a load works again."""
        self.kept.forget()

    async def save(self, count: SuperReviewCount) -> None:
        await self.kept.save(count)
