import asyncio
from collections.abc import Iterator, Sequence
from typing import Any, cast, override

import pytest
from opentelemetry.sdk._logs import ReadableLogRecord
from opentelemetry.sdk._logs.export import LogRecordExporter, LogRecordExportResult
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pytest_benchmark.fixture import BenchmarkFixture

from orbit.agent.application.log_writer import Overflow
from orbit.agent.application.outbox import Outbox
from orbit.agent.application.ports import SeqMark
from orbit.agent.domain.storage import StorageSettings
from orbit.execution import ignore_change
from orbit.protocol import EventEnvelope, TaskListChanged, TaskSpec, TaskState
from orbit.telemetry.otel import LogPipeline, OtelTelemetry, otel_telemetry

SMALL = 50
LARGE = 500
PROMPT = "Add the parser\n\n" + "Where, change, keep and done. " * 20


class _NoLog(SeqMark):
    @override
    def max_seq(self) -> int:
        return 0

    @override
    async def reserve(self, seq: int) -> None: ...

    async def append(self, session_id: str, envelopes: Sequence[Any]) -> None: ...


def _make_outbox() -> Outbox:
    storage = StorageSettings(tool_output_kb=0, session_log_mb=0)
    overflow = Overflow(cast(Any, None), ignore_change)
    return Outbox(lambda: "a", cast(Any, _NoLog()), storage, overflow)


class _Dropped(LogRecordExporter):
    def export(self, batch: Sequence[ReadableLogRecord]) -> LogRecordExportResult:
        return LogRecordExportResult.SUCCESS

    @override
    def shutdown(self) -> None: ...

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return True


def _list_change(size: int) -> TaskListChanged:
    return TaskListChanged(
        changed=(TaskState(id="0", task=TaskSpec(prompt=PROMPT), status="completed"),),
        order=tuple(str(n) for n in range(size)),
    )


@pytest.fixture(params=["on", "off"], ids=["content logs on", "content logs off"])
def telemetry(request: pytest.FixtureRequest) -> Iterator[OtelTelemetry]:
    logs = LogPipeline(_Dropped()) if request.param == "on" else None
    started = otel_telemetry(
        InMemorySpanExporter(), InMemoryMetricReader(), Resource.create({}), logs=logs
    )
    yield started
    started.close()


@pytest.mark.parametrize("size", [SMALL, LARGE], ids=["50 tasks", "500 tasks"])
def test_stamping_a_list_change_on_a_board_of_tasks(
    benchmark: BenchmarkFixture, telemetry: OtelTelemetry, size: int
) -> None:
    outbox = _make_outbox()
    outbox.workspace = "w1"
    outbox.telemetry = telemetry
    change = _list_change(size)

    async def stamp() -> EventEnvelope:
        stamped: EventEnvelope = benchmark(outbox.stamp, change)
        return stamped

    assert asyncio.run(stamp()).payload is change
