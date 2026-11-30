"""Tracing a task: the ``orbit.task`` span, from when the task is ready to run until its status
is final, with its wait for a coder's slot and its run as children (the telemetry plan's
decisions 15 to 17).

The task's span is the current one while it runs, so what runs it, from the agent's run to its
verification and landing, records on it through :func:`current_span`.
"""

import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field

from orbit.agent.application.coder_slots import CoderSeat
from orbit.agent.application.span_usage import usage_attributes
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.commits import task_title
from orbit.protocol import TaskState
from orbit.tracing import (
    AttributeKey,
    AttributeValue,
    NoTelemetry,
    Span,
    SpanEventName,
    SpanName,
    Telemetry,
    current_span,
    no_span,
    span_block,
)

TASK_SPAN = SpanName.TASK
WAIT_SPAN = SpanName.TASK_WAIT
RUN_SPAN = SpanName.TASK_RUN

FIX_ATTEMPTS = AttributeKey.FIX_ATTEMPTS
CHECK_RUNS = AttributeKey.CHECK_RUNS
VERIFY_RESULT = AttributeKey.VERIFY_RESULT
VERIFY_FAILED_STEP = AttributeKey.VERIFY_FAILED_STEP
MERGE_RESULT = AttributeKey.MERGE_RESULT
FINDINGS_FIXED = AttributeKey.FINDINGS_FIXED
FINDINGS_GIVEN_UP = AttributeKey.FINDINGS_GIVEN_UP
CHECKS_CONFIG_CHANGED = AttributeKey.CHECKS_CONFIG_CHANGED
CHECKS_RELOADED = AttributeKey.CHECKS_RELOADED
CHECKS_TASK_CHECKS = AttributeKey.CHECKS_TASK_CHECKS

VERIFY_STEP_EVENT = SpanEventName.VERIFY_STEP
GAVE_UP_EVENT = SpanEventName.TASK_GAVE_UP
MERGE_CONFLICT_EVENT = SpanEventName.MERGE_CONFLICT


class TaskFailed(Exception):
    """A task that ended in error, recorded on its span as the exception it ended for."""


def _no_session() -> str:
    return ""


def _no_runtime(role: str) -> str | None:
    return None


@dataclass(frozen=True)
class TaskTracing:
    """What traces a work lane's tasks: the ``telemetry`` recording them, the ids of the
    ``workspace`` and of the ``session`` open there now, and what tells the ``runtime`` a role
    runs on, none for a role the session doesn't have."""

    telemetry: Telemetry = field(default_factory=NoTelemetry)
    workspace: str = ""
    session: Callable[[], str] = _no_session
    runtime: Callable[[str], str | None] = _no_runtime

    @contextmanager
    def task(
        self, board: TaskBoard, task_id: str, model: str | None, links: Sequence[Span] = ()
    ) -> Iterator[Span]:
        """Task ``task_id`` of ``board``'s span, on ``model`` if known, current for the block
        and starting its own trace, linked to each of ``links``; on leaving it, it's given the
        task's usage, status and reason as the board has them, and ended."""
        attributes = self._identity(board.get(task_id), model)
        with no_span():  # So the span starts its own trace.
            span = self.telemetry.start(TASK_SPAN, attributes, links)
        with span_block(span):
            escaped = True
            try:
                yield span
                escaped = False
            finally:
                # An error escaping is recorded as itself as the span ends.
                _ended(span, board.find(task_id), failed=escaped)

    @contextmanager
    def run(self) -> Iterator[Span]:
        """Time the block as the current task's ``orbit.task.run``, whose span it yields, leaving
        the task's span current."""
        span = self.telemetry.start(RUN_SPAN)
        try:
            yield span
        finally:
            span.end()

    async def seat(self, coders: CoderSeat) -> bool:
        """Take a coder's slot at ``coders`` for the current task, as :meth:`CoderSeat.acquire`
        does, timing a wait in line as its ``orbit.task.wait``."""
        if coders.open:
            return await coders.acquire()
        task = current_span()
        attributes = {
            AttributeKey.WAIT_POSITION: coders.waiting + 1,
            AttributeKey.WAIT_SLOTS_BUSY: coders.busy,
        }
        started = time.monotonic()
        try:
            with self.telemetry.span(WAIT_SPAN, attributes):
                return await coders.acquire()
        finally:
            task.set_attributes({AttributeKey.TASK_WAIT_MS: (time.monotonic() - started) * 1000})

    def _identity(self, state: TaskState, model: str | None) -> dict[str, AttributeValue]:
        """The attributes ``state``'s span starts with, on ``model`` and its role's runtime if
        known."""
        attributes: dict[str, AttributeValue] = {
            AttributeKey.WORKSPACE_ID: self.workspace,
            AttributeKey.SESSION_ID: self.session(),
            AttributeKey.TASK_ID: state.id,
            AttributeKey.TASK_TITLE: task_title(state.task),
            AttributeKey.ROLE: state.task.role,
            AttributeKey.TRIGGER: state.origin,
            FIX_ATTEMPTS: 0,
            AttributeKey.TASK_WAIT_MS: 0.0,
            CHECK_RUNS: 0,
        }
        if (runtime := self.runtime(state.task.role)) is not None:
            attributes[AttributeKey.RUNTIME] = runtime
        if model is not None:
            attributes[AttributeKey.GEN_AI_REQUEST_MODEL] = model
        if state.fixes is not None:
            attributes[AttributeKey.TASK_FIXES] = state.fixes
        return attributes


def _ended(span: Span, state: TaskState | None, *, failed: bool) -> None:
    """Give ``span`` what its task, ``state`` on the board if it's still there, cost and how it
    ended, recording an error unless one escaping it already ``failed`` it."""
    if state is None:
        return
    span.set_attributes({**usage_attributes(state.usage), AttributeKey.TASK_STATUS: state.status})
    if state.reason:
        span.set_attributes({AttributeKey.TASK_REASON: state.reason})
    if state.status == "error" and not failed:
        span.error(state.reason, TaskFailed(state.reason))
