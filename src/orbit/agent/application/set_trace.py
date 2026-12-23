import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from orbit.agent.application.agent_trace import traced_steps
from orbit.agent.application.ports import RunStep
from orbit.tracing import (
    AttributeKey,
    AttributeValue,
    Span,
    SpanName,
    Telemetry,
    current_span,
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

    def steps(self, run_step: RunStep) -> RunStep:
        return traced_steps(self.telemetry, current_span(), run_step)
