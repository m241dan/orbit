from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal

from orbit.agent.application.keeper import Clock
from orbit.agent.application.ports import BackgroundFindingStore, StoreFailed
from orbit.agent.domain.background_findings import (
    FindingsRead,
    choose_report,
    word_findings_heading,
    word_findings_report,
)
from orbit.agent.domain.background_tests import BackgroundTest
from orbit.agent.domain.triggers import SetOutcome
from orbit.agent.domain.verification import MAX_OUTPUT_CHARACTERS
from orbit.tracing import current_span

ReportEnd = Literal["quiet", "reported", "held", "failed"]


@dataclass(frozen=True)
class FindingsReporter:
    """How one workspace's background sets report their findings: through ``finish_set``, which
    raises ``set_finished`` and says whether a trigger queued a task, with at most
    ``find_lens_findings()`` of them at once, remembering those reported in ``store``."""

    store: BackgroundFindingStore
    finish_set: Callable[[SetOutcome], Awaitable[bool]]
    find_lens_findings: Callable[[], int]


async def report_findings(
    reporter: FindingsReporter, test: BackgroundTest, read: FindingsRead, commit: str, clock: Clock
) -> ReportEnd:
    """Forget the reported keys of ``test`` that ``read`` no longer holds and report its new
    findings at ``commit``, marking them reported only once a trigger queued a task for them:
    ``held`` when none did, ``quiet`` when there was nothing new, and ``failed``, with the error
    on the current span, when the store failed."""
    try:
        return await _report(reporter, test, read, commit, clock)
    except StoreFailed as error:
        current_span().error(f"Couldn't report the findings of {test.set_name}: {error}", error)
        return "failed"


async def _report(
    reporter: FindingsReporter, test: BackgroundTest, read: FindingsRead, commit: str, clock: Clock
) -> ReportEnd:
    store = reporter.store
    reported = await store.list_reported_findings(test.workspace_id, test.set_name)
    limit = reporter.find_lens_findings()
    room = MAX_OUTPUT_CHARACTERS - len(word_findings_heading(test.set_name, limit))
    report = choose_report(read, reported, limit, room)
    if report.gone:
        await store.forget_findings(test.workspace_id, test.set_name, report.gone)
    if not report.new:
        return "quiet"
    outcome = SetOutcome(
        test.set_name, commit, report=word_findings_report(test.set_name, report.new)
    )
    if not await reporter.finish_set(outcome):
        return "held"
    keys = [each.key for each in report.new]
    await store.mark_findings_reported(test.workspace_id, test.set_name, keys, clock())
    return "reported"
