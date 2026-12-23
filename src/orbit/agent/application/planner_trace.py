from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from orbit.agent.application.span_usage import usage_attributes
from orbit.protocol import TurnEndReason, Usage
from orbit.tracing import (
    AttributeKey,
    AttributeValue,
    Span,
    SpanName,
    Telemetry,
    drop_unknown,
    no_span,
    span_block,
    use_span,
)


@dataclass(frozen=True)
class PlannerTracing:
    telemetry: Telemetry
    workspace: str
    session: Callable[[], str]

    @contextmanager
    def turn(
        self, parent: Span, model: str | None, links: tuple[Span, ...] = (), *, root: bool = False
    ) -> Iterator[Span]:
        with no_span() if root else use_span(parent):
            span = self.telemetry.start(SpanName.PLANNER_TURN, self._identity(model), links)
        with span_block(span):
            yield span

    @contextmanager
    def consultation(
        self, cause: Span, asker: str, consultant: str, wait_ms: int
    ) -> Iterator[Span]:
        attributes: dict[str, AttributeValue] = {
            **self._identity(None),
            AttributeKey.CONSULTATION_ASKER: asker,
            AttributeKey.CONSULTATION_CONSULTANT: consultant,
            AttributeKey.CONSULTATION_WAIT_MS: wait_ms,
        }
        with no_span():
            span = self.telemetry.start(SpanName.CONSULTATION, attributes, (cause,))
        with span_block(span):
            yield span

    def _identity(self, model: str | None) -> dict[str, AttributeValue]:
        return {
            AttributeKey.WORKSPACE_ID: self.workspace,
            AttributeKey.SESSION_ID: self.session(),
            **drop_unknown({AttributeKey.GEN_AI_REQUEST_MODEL: model}),
        }


def turn_ended(span: Span, reason: TurnEndReason, usage: Usage, drafts: int) -> None:
    span.set_attributes(
        {
            **usage_attributes(usage),
            AttributeKey.PLANNER_DRAFTS: drafts,
            AttributeKey.PLANNER_END_REASON: reason,
        }
    )
