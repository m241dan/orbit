import asyncio
from collections.abc import Awaitable, Callable, Collection, Mapping
from dataclasses import dataclass, field
from typing import Literal

from orbit.agent.application.keeper import Clock
from orbit.agent.application.ports import BackgroundFindingStore, StoreFailed
from orbit.agent.domain.background_findings import (
    FindingsRead,
    choose_report,
    word_findings_report,
)
from orbit.agent.domain.background_tests import BackgroundTest
from orbit.agent.domain.triggers import SetOutcome
from orbit.tracing import current_span

ReportEnd = Literal["quiet", "reported", "held", "failed"]


@dataclass(frozen=True)
class ReportDone:
    """How a report ended, and how many new findings it raised through a trigger that queued a
    task for them."""

    end: ReportEnd
    new_findings: int = 0


class UnmarkedFindings:
    """The keys of each test a trigger queued a task for that the store didn't mark, as when
    marking them failed or was cancelled, to mark before the test's next report."""

    def __init__(self) -> None:
        self._keys: Mapping[BackgroundTest, frozenset[str]] = {}

    def find(self, test: BackgroundTest) -> frozenset[str]:
        return self._keys.get(test, frozenset())

    def hold(self, test: BackgroundTest, keys: Collection[str]) -> None:
        self._keys = {**self._keys, test: self.find(test) | frozenset(keys)}

    def drop(self, test: BackgroundTest) -> None:
        self._keys = {each: keys for each, keys in self._keys.items() if each != test}


@dataclass(frozen=True)
class FindingsReporter:
    """How one workspace's background sets report their findings: through ``finish_set``, which
    raises ``set_finished`` and says whether a trigger queued a task, with at most
    ``find_lens_findings()`` of them at once, remembering those reported in ``store``, and those
    it couldn't mark there in ``unmarked`` until it can."""

    store: BackgroundFindingStore
    finish_set: Callable[[SetOutcome], Awaitable[bool]]
    find_lens_findings: Callable[[], int]
    unmarked: UnmarkedFindings = field(default_factory=UnmarkedFindings)


async def report_findings(
    reporter: FindingsReporter, test: BackgroundTest, read: FindingsRead, commit: str, clock: Clock
) -> ReportEnd:
    """Report as :func:`count_report` does, saying only how the report ended."""
    done = await count_report(reporter, test, read, commit, clock)
    return done.end


async def count_report(
    reporter: FindingsReporter, test: BackgroundTest, read: FindingsRead, commit: str, clock: Clock
) -> ReportDone:
    """Forget the reported keys of ``test`` that ``read`` no longer holds and report its new
    findings at ``commit``, marking them reported only once a trigger queued a task for them, and
    first marking those queued before that it couldn't mark, never raising them again: ``held``
    when none did, ``quiet`` when there was nothing new, and ``failed``, with the error
    on the current span, when the store failed, counting those it raised before that."""
    try:
        return await _report(reporter, test, read, commit, clock)
    except StoreFailed as error:
        _note_failed(test, error)
        return ReportDone("failed")


def _note_failed(test: BackgroundTest, error: StoreFailed) -> None:
    current_span().error(f"Couldn't report the findings of {test.set_name}: {error}", error)


async def _report(
    reporter: FindingsReporter, test: BackgroundTest, read: FindingsRead, commit: str, clock: Clock
) -> ReportDone:
    store = reporter.store
    await _mark_unmarked(reporter, test, clock)
    reported = await store.list_reported_findings(test.workspace_id, test.set_name)
    report = choose_report(test.set_name, read, reported, reporter.find_lens_findings())
    if report.gone:
        await store.forget_findings(test.workspace_id, test.set_name, report.gone)
    if not report.new:
        return ReportDone("quiet")
    outcome = SetOutcome(
        test.set_name, commit, report=word_findings_report(test.set_name, report.new)
    )
    if not await reporter.finish_set(outcome):
        return ReportDone("held")
    try:
        await _mark_queued(reporter, test, [each.key for each in report.new], clock)
    except StoreFailed as error:
        _note_failed(test, error)
        return ReportDone("failed", len(report.new))
    return ReportDone("reported", len(report.new))


async def _mark_unmarked(reporter: FindingsReporter, test: BackgroundTest, clock: Clock) -> None:
    keys = reporter.unmarked.find(test)
    if not keys:
        return
    await reporter.store.mark_findings_reported(test.workspace_id, test.set_name, keys, clock())
    reporter.unmarked.drop(test)


async def _mark_queued(
    reporter: FindingsReporter, test: BackgroundTest, keys: Collection[str], clock: Clock
) -> None:
    try:
        await reporter.store.mark_findings_reported(test.workspace_id, test.set_name, keys, clock())
    except StoreFailed, asyncio.CancelledError:
        reporter.unmarked.hold(test, keys)
        raise
