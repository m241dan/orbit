from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Literal, Protocol

from orbit.agent.application.background_reports import (
    FindingsReporter,
    ReportEnd,
    count_report,
)
from orbit.agent.application.keeper import Clock
from orbit.agent.application.ports import FindingsUnread
from orbit.agent.application.set_trace import RoundTrace, RoundTraces
from orbit.agent.domain.background_findings import FindingsRead, find_skipped_notice
from orbit.agent.domain.background_tests import BackgroundTest, drop_workspace_tests
from orbit.execution.keyed_jobs import KeyedJobs
from orbit.tracing import AttributeKey, SpanName, Telemetry, current_span, no_span


class FindingsWorkspace(Protocol):
    """A served workspace as background findings reads see it."""

    async def read_findings(self, set_name: str) -> FindingsRead:
        """Read the findings folder of the background set ``set_name``. Raises
        :class:`FindingsUnread` when it can't be listed."""
        ...

    @property
    def findings_reporter(self) -> FindingsReporter: ...

    def note(self, message: str) -> None: ...


@dataclass(frozen=True)
class ReadRequest:
    """A read of a test's findings in ``workspace``, reported against ``commit``, ending the round
    span ``trace`` if any."""

    workspace: FindingsWorkspace
    commit: str
    trace: RoundTrace | None


_ReadWhy = Literal["round", "retry"]

_ReadsState = Literal["open", "closed"]


class FindingsReads:
    """Reads each background test's findings after its rounds and reports the new ones, one read
    at a time per test, each in an ``orbit.background.findings`` span of its own on
    ``telemetry``, ending the round's span in ``traces`` with the count it raised. A read asked
    for while one runs waits, a newer round's replacing it; a report no trigger took is held
    until :meth:`retry_held`. A test of a workspace ``is_dropping`` names reads nothing."""

    def __init__(
        self,
        traces: RoundTraces,
        telemetry: Telemetry,
        clock: Clock,
        is_dropping: Callable[[str], bool],
    ) -> None:
        self._traces = traces
        self._telemetry = telemetry
        self._clock = clock
        self._is_dropping = is_dropping
        self._reads: KeyedJobs[BackgroundTest, None] = KeyedJobs(self._end_read)
        self._read_again: dict[BackgroundTest, ReadRequest] = {}
        self._held: dict[BackgroundTest, str] = {}
        self._findings: dict[BackgroundTest, FindingsRead] = {}
        self._skipped_noted: dict[BackgroundTest, tuple[str, ...]] = {}
        self._state: _ReadsState = "open"

    def read_after_round(self, test: BackgroundTest, read: ReadRequest) -> None:
        """Read the findings of ``test`` after its round, now or once its read going ends."""
        self._start_read(test, read, "round")

    def retry_held(self, workspace_id: str, workspace: FindingsWorkspace) -> None:
        """Read again the findings of the tests of ``workspace`` whose reports were held, unless
        a round's read already waits."""
        for test, commit in tuple(self._held.items()):
            if test.workspace_id == workspace_id:
                self._start_read(test, ReadRequest(workspace, commit, None), "retry")

    def find_findings(self, test: BackgroundTest) -> FindingsRead | None:
        """The latest findings read for ``test``, none before its first read."""
        return self._findings.get(test)

    def drop(self, workspace_id: str) -> None:
        """Cancel the reads of the workspace ``workspace_id``, ending the spans of those waiting,
        and forget its tests."""
        for test in tuple(self._reads.running_keys):
            if test.workspace_id == workspace_id:
                self._reads.cancel(test)
        for test, read in self._read_again.items():
            if test.workspace_id == workspace_id:
                self._end_trace(read, 0)
        self._read_again = drop_workspace_tests(self._read_again, workspace_id)
        self._held = drop_workspace_tests(self._held, workspace_id)
        self._findings = drop_workspace_tests(self._findings, workspace_id)
        self._skipped_noted = drop_workspace_tests(self._skipped_noted, workspace_id)

    async def close(self) -> None:
        """Cancel every read going and start no more, ending the spans of those waiting."""
        self._state = "closed"
        try:
            await self._reads.close()
        finally:
            for read in self._read_again.values():
                self._end_trace(read, 0)
            self._read_again = {}

    def _start_read(self, test: BackgroundTest, read: ReadRequest, why: _ReadWhy) -> None:
        if self._state == "closed" or self._is_dropping(test.workspace_id):
            self._end_trace(read, 0)
            return
        if not self._reads.start(test, partial(self._read_findings, test, read)):
            self._queue_read(test, read, why)

    def _queue_read(self, test: BackgroundTest, read: ReadRequest, why: _ReadWhy) -> None:
        replaced = self._read_again.get(test)
        if why == "retry" and replaced is not None:
            return
        if replaced is not None:
            self._end_trace(replaced, 0)
        self._read_again[test] = read

    def _end_trace(self, read: ReadRequest, new_findings: int) -> None:
        if read.trace is not None:
            self._traces.end(read.trace, new_findings)

    def _end_read(self, test: BackgroundTest, _result: None) -> None:
        again = self._read_again.pop(test, None)
        if again is not None:
            self._start_read(test, again, "round")

    async def _read_findings(self, test: BackgroundTest, read: ReadRequest) -> None:
        attributes = {
            AttributeKey.WORKSPACE_ID: test.workspace_id,
            AttributeKey.VERIFY_SET: test.set_name,
        }
        try:
            with no_span(), self._telemetry.span(SpanName.BACKGROUND_FINDINGS, attributes):
                new_findings = await self._read_and_report(test, read.workspace, read.commit)
        except BaseException:
            self._end_trace(read, 0)
            raise
        self._end_trace(read, new_findings)

    async def _read_and_report(
        self, test: BackgroundTest, workspace: FindingsWorkspace, commit: str
    ) -> int:
        try:
            read = await workspace.read_findings(test.set_name)
        except FindingsUnread as error:
            current_span().error(f"Couldn't read the findings of {test.set_name}: {error}", error)
            return 0
        self._findings[test] = read
        last_noted = self._skipped_noted.get(test, ())
        notice = find_skipped_notice(test.set_name, read.skipped, last_noted)
        self._skipped_noted[test] = read.skipped
        if notice is not None:
            workspace.note(notice)
        done = await count_report(workspace.findings_reporter, test, read, commit, self._clock)
        self._note_report_end(test, commit, done.end)
        return done.new_findings

    def _note_report_end(self, test: BackgroundTest, commit: str, end: ReportEnd) -> None:
        if end == "held":
            self._held[test] = commit
        else:
            self._held.pop(test, None)
