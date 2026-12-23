import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass

from orbit.agent.application.coder_slots import CoderSeat
from orbit.agent.application.span_usage import usage_attributes
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.commits import task_title
from orbit.protocol import TaskState
from orbit.tracing import (
    AttributeKey,
    AttributeValue,
    Span,
    SpanName,
    Telemetry,
    current_span,
    drop_unknown,
    no_span,
    span_block,
)


class TaskFailed(Exception):
    pass


@dataclass(frozen=True)
class TaskTracing:
    telemetry: Telemetry
    workspace: str
    session: Callable[[], str]
    runtime: Callable[[str], str | None]

    @contextmanager
    def task(
        self, board: TaskBoard, task_id: str, model: str | None, links: Sequence[Span] = ()
    ) -> Iterator[Span]:
        """Task ``task_id``'s span, current for the block and starting its own trace; on leaving the
        block it's given the task's usage, status and reason as ``board`` has them, and ended."""
        attributes = self._identity(board.get(task_id), model)
        with no_span():
            span = self.telemetry.start(SpanName.TASK, attributes, links)
        with span_block(span):
            escaped = True
            try:
                yield span
                escaped = False
            finally:
                _ended(span, board.find(task_id), failed=escaped)

    @contextmanager
    def run(self) -> Iterator[Span]:
        span = self.telemetry.start(SpanName.TASK_RUN)
        try:
            yield span
        finally:
            span.end()

    async def seat(self, coders: CoderSeat) -> bool:
        if coders.open:
            return await coders.acquire()
        task = current_span()
        attributes = {
            AttributeKey.WAIT_POSITION: coders.waiting + 1,
            AttributeKey.WAIT_SLOTS_BUSY: coders.busy,
        }
        started = time.monotonic()
        try:
            with self.telemetry.span(SpanName.TASK_WAIT, attributes):
                return await coders.acquire()
        finally:
            task.set_attributes({AttributeKey.TASK_WAIT_MS: (time.monotonic() - started) * 1000})

    def _identity(self, state: TaskState, model: str | None) -> dict[str, AttributeValue]:
        return {
            AttributeKey.WORKSPACE_ID: self.workspace,
            AttributeKey.SESSION_ID: self.session(),
            AttributeKey.TASK_ID: state.id,
            AttributeKey.TASK_TITLE: task_title(state.task),
            AttributeKey.ROLE: state.task.role,
            AttributeKey.TRIGGER: state.origin,
            AttributeKey.FIX_ATTEMPTS: 0,
            AttributeKey.TASK_WAIT_MS: 0.0,
            AttributeKey.CHECK_RUNS: 0,
            **drop_unknown(
                {
                    AttributeKey.RUNTIME: self.runtime(state.task.role),
                    AttributeKey.GEN_AI_REQUEST_MODEL: model,
                    AttributeKey.TASK_FIXES: state.fixes,
                }
            ),
        }


def _ended(span: Span, state: TaskState | None, *, failed: bool) -> None:
    if state is None:
        return
    span.set_attributes({**usage_attributes(state.usage), AttributeKey.TASK_STATUS: state.status})
    if state.reason:
        span.set_attributes({AttributeKey.TASK_REASON: state.reason})
    if state.status == "error" and not failed:
        span.error(state.reason, TaskFailed(state.reason))
