import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import assert_never

from orbit.agent.application.agent_trace import traced_steps
from orbit.agent.application.ports import RoundStart, RunStep
from orbit.agent.domain.background_tests import (
    Asked,
    BackgroundTest,
    CancelledBy,
    RoundCancelled,
    RoundEnded,
    RoundOutcome,
    RoundRaised,
)
from orbit.tracing import (
    AttributeKey,
    Attributes,
    AttributeValue,
    Span,
    SpanHandle,
    SpanName,
    Telemetry,
    current_span,
    cut_span_text,
    no_span,
)


@dataclass(frozen=True)
class SetTracing:
    telemetry: Telemetry
    workspace: str

    @contextmanager
    def run(self, name: str) -> Iterator[Span]:
        """The span of a run of the set ``name``, current for the block and starting its own trace;
        a block cancelled is a run cancelled, and an error escaping it is recorded on it."""
        attributes: dict[str, AttributeValue] = {
            AttributeKey.WORKSPACE_ID: self.workspace,
            AttributeKey.VERIFY_SET: name,
        }
        with no_span(), self.telemetry.span(SpanName.CHECK_SET, attributes) as span:
            try:
                yield span
            except asyncio.CancelledError:
                span.set_attributes({AttributeKey.VERIFY_RESULT: "cancelled"})
                raise

    def trace_steps(self, run_step: RunStep) -> RunStep:
        return traced_steps(self.telemetry, current_span(), run_step)


@dataclass(frozen=True, eq=False)
class RoundTrace:
    """The span of one background round of ``test``, asked for at ``requested_at``."""

    span: SpanHandle
    test: BackgroundTest
    requested_at: datetime


def _measure_round(trace: RoundTrace, start: RoundStart | None, ended_at: datetime) -> Attributes:
    if start is None:
        return {}
    return {
        AttributeKey.BACKGROUND_WAIT_SECONDS: (start.at - trace.requested_at).total_seconds(),
        AttributeKey.BACKGROUND_RUN_SECONDS: (ended_at - start.at).total_seconds(),
    }


def _find_outcome_attributes(outcome: RoundOutcome) -> Attributes:
    match outcome:
        case RoundEnded(ending=ending):
            return {AttributeKey.BACKGROUND_ENDING: ending}
        case RoundCancelled(by=by):
            return {
                AttributeKey.BACKGROUND_ENDING: "cancelled",
                AttributeKey.BACKGROUND_CANCELLED_BY: by,
            }
        case RoundRaised():
            return {AttributeKey.BACKGROUND_ENDING: "raised"}
        case unexpected:
            assert_never(unexpected)


class RoundTraces:
    """The ``orbit.check_set`` spans of background rounds on ``telemetry``, each a root from its
    round's request until the end of its findings report, and ended once."""

    def __init__(self, telemetry: Telemetry) -> None:
        self._telemetry = telemetry
        self._open: frozenset[RoundTrace] = frozenset()

    def start(self, test: BackgroundTest, asked: Asked, requested_at: datetime) -> RoundTrace:
        attributes: dict[str, AttributeValue] = {
            AttributeKey.WORKSPACE_ID: test.workspace_id,
            AttributeKey.VERIFY_SET: test.set_name,
            AttributeKey.VERIFY_BACKGROUND: True,
            AttributeKey.BACKGROUND_ASKED: asked == "asked",
        }
        with no_span():
            span = self._telemetry.start(SpanName.CHECK_SET, attributes)
        trace = RoundTrace(span, test, requested_at)
        self._open = self._open | {trace}
        return trace

    def record_outcome(
        self, trace: RoundTrace, outcome: RoundOutcome, start: RoundStart | None, at: datetime
    ) -> None:
        """Record how the round of ``trace`` that started at ``start``, if it did, ended at
        ``at``, a broken one's reason as the span's error."""
        trace.span.set_attributes(
            {**_measure_round(trace, start, at), **_find_outcome_attributes(outcome)}
        )
        if isinstance(outcome, RoundEnded) and outcome.ending == "broken":
            trace.span.error(cut_span_text(outcome.reason))

    def record_raise(self, trace: RoundTrace, error: Exception) -> None:
        trace.span.error(cut_span_text(str(error)), error)

    def end_unrun(self, trace: RoundTrace, by: CancelledBy, at: datetime) -> None:
        """End the span of ``trace``, whose round was cancelled by ``by`` before it ran, unless it
        has ended."""
        if trace in self._open:
            self.record_outcome(trace, RoundCancelled(by), None, at)
            self.end(trace, 0)

    def end(self, trace: RoundTrace, new_findings: int) -> None:
        """End the span of ``trace`` with the count of ``new_findings`` its report raised, unless
        it has ended."""
        if trace not in self._open:
            return
        self._open = self._open - {trace}
        trace.span.set_attributes({AttributeKey.BACKGROUND_NEW_FINDINGS: new_findings})
        trace.span.end()

    def end_workspace(self, workspace_id: str) -> None:
        """End the open spans of the rounds of the workspace ``workspace_id``, none counted."""
        for trace in self._open:
            if trace.test.workspace_id == workspace_id:
                self.end(trace, 0)

    def end_every(self) -> None:
        for trace in self._open:
            self.end(trace, 0)
