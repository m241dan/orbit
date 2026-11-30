"""How long stamping the whole task board takes, with content logs on and off.

Run with ``uv run pytest benchmarks -n 0 --benchmark-only``: it stamps a ``TasksChanged`` holding
``SMALL`` and ``LARGE`` finished tasks through an outbox whose telemetry has a log pipeline, so
each stamp is recorded whole, and one without, as with ``content_logs = false``, so the timings
show what recording costs, and that with content logs off it isn't paid.
"""

from collections.abc import Iterator, Sequence

import pytest
from opentelemetry.sdk._logs import ReadableLogRecord
from opentelemetry.sdk._logs.export import LogRecordExporter, LogRecordExportResult
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pytest_benchmark.fixture import BenchmarkFixture

from orbit.agent.application.outbox import Outbox
from orbit.protocol import TasksChanged, TaskSpec, TaskState
from orbit.telemetry.otel import LogPipeline, OtelTelemetry, otel_telemetry

SMALL = 50
LARGE = 500
PROMPT = "Add the parser\n\n" + "Where, change, keep and done. " * 20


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
    outbox = Outbox(lambda: "a")
    outbox.workspace = "w1"
    outbox.telemetry = telemetry
    board = _board(size)
    envelope = benchmark(outbox.stamp, board)
    assert envelope.payload is board
