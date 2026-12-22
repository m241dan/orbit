"""How long stamping the whole task board takes, with content logs on and off.

Run with ``uv run pytest benchmarks -n 0 --benchmark-only``: it stamps a ``TasksChanged`` holding
``SMALL`` and ``LARGE`` finished tasks through an outbox whose telemetry has a log pipeline, so
each stamp is recorded whole, and one without, as with ``content_logs = false``, so the timings
show what recording costs, and that with content logs off it isn't paid.
"""

import asyncio
from collections.abc import Iterator, Sequence
from typing import Any, cast

import pytest
from opentelemetry.sdk._logs import ReadableLogRecord
from opentelemetry.sdk._logs.export import LogRecordExporter, LogRecordExportResult
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pytest_benchmark.fixture import BenchmarkFixture

from orbit.agent.application.log_writer import Overflow
from orbit.agent.application.outbox import Outbox
from orbit.agent.domain.storage import StorageSettings
from orbit.protocol import EventEnvelope, TasksChanged, TaskSpec, TaskState
from orbit.telemetry.otel import LogPipeline, OtelTelemetry, otel_telemetry

SMALL = 50
LARGE = 500
PROMPT = "Add the parser\n\n" + "Where, change, keep and done. " * 20


class _NoLog:
    """An event log holding nothing, as stamping reads only where its numbering starts."""

    def max_seq(self) -> int:
        return 0

    async def append(self, session_id: str, envelopes: Sequence[Any]) -> None:
        """Keep nothing of what the writer hands over once a round ends."""


def _outbox() -> Outbox:
    """An outbox that stamps and keeps nothing: its log takes what the writer hands it and drops
    it."""
    storage = StorageSettings(tool_output_kb=0, session_log_mb=0)
    overflow = Overflow(cast(Any, None), lambda error: None)
    return Outbox(lambda: "a", cast(Any, _NoLog()), storage, overflow)


class _Dropped(LogRecordExporter):
    """An exporter that drops every record it's given, so nothing piles up between rounds."""

    def export(self, batch: Sequence[ReadableLogRecord]) -> LogRecordExportResult:
        return LogRecordExportResult.SUCCESS

    def shutdown(self) -> None:
        """Nothing to stop."""

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        """Nothing to flush."""
        return True


def _board(size: int) -> TasksChanged:
    """A board of ``size`` finished tasks."""
    return TasksChanged(
        tasks=tuple(
            TaskState(id=str(n), task=TaskSpec(prompt=PROMPT), status="completed")
            for n in range(size)
        )
    )


@pytest.fixture(params=["on", "off"], ids=["content logs on", "content logs off"])
def telemetry(request: pytest.FixtureRequest) -> Iterator[OtelTelemetry]:
    """Telemetry with a log pipeline dropping what it exports, or with none."""
    logs = LogPipeline(_Dropped()) if request.param == "on" else None
    started = otel_telemetry(
        InMemorySpanExporter(), InMemoryMetricReader(), Resource.create({}), logs=logs
    )
    yield started
    started.close()


@pytest.mark.parametrize("size", [SMALL, LARGE], ids=["50 tasks", "500 tasks"])
def test_stamping_a_board_of_finished_tasks(
    benchmark: BenchmarkFixture, telemetry: OtelTelemetry, size: int
) -> None:
    outbox = _outbox()
    outbox.workspace = "w1"
    outbox.telemetry = telemetry
    board = _board(size)

    async def stamp() -> EventEnvelope:
        """Times the stamps in a running loop, which the outbox's log writer is woken in."""
        stamped: EventEnvelope = benchmark(outbox.stamp, board)
        return stamped

    assert asyncio.run(stamp()).payload is board
