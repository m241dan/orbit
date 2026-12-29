from datetime import UTC, datetime

from orbit.agent.application.background_reports import FindingsReporter, count_report
from orbit.agent.domain.background_findings import FindingFile, FindingsRead
from orbit.agent.domain.background_tests import BackgroundTest
from orbit.agent.domain.triggers import SetOutcome
from tests.agent_fakes import FakeBackgroundFindings

START = datetime(2026, 1, 1, tzinfo=UTC)
FUZZ_TEST = BackgroundTest("a", "fuzz")
A = FindingFile("a", "Null deref", "Null deref\nin parse\n")
READ = FindingsRead((A,), (), "whole")


async def test_findings_whose_task_was_queued_but_marking_failed_go_out_only_once() -> None:
    store = FakeBackgroundFindings()
    finished: list[SetOutcome] = []

    async def finish_set(outcome: SetOutcome) -> bool:
        finished.append(outcome)
        return True

    reporter = FindingsReporter(store, finish_set, lambda: 10)
    store.failing_key = "a"
    failed_marking_report = await count_report(reporter, FUZZ_TEST, READ, "C1", lambda: START)
    store.failing_key = None
    await count_report(reporter, FUZZ_TEST, READ, "C1", lambda: START)

    assert failed_marking_report.end == "failed"
    assert len(finished) == 1
