"""With telemetry keeping no log records, off or without content logs, publishing an event,
handling a command or handing an agent its launch builds no record: no event is dumped, and no
agent looked up."""

from collections.abc import Iterator
from typing import Any

import pytest
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from orbit.agent.application.command_trace import ACCEPTED, CommandScope
from orbit.agent.application.content_trace import (
    AgentFacts,
    find_no_agent,
    record_command,
    record_launch,
)
from orbit.agent.application.outbox import Outbox
from orbit.agent.application.ports import AgentLaunch, ContainerPlace
from orbit.agent.application.tasks import make_id
from orbit.agent.domain.agents import Agent
from orbit.protocol import AcceptTask, CommandEnvelope, EventEnvelope, Settings, ToolCallFinished
from orbit.telemetry.otel import otel_telemetry
from orbit.tracing import Attributes, NoSpan, NoTelemetry, Severity, Span, Telemetry
from tests.agent_fakes import FakeStore
from tests.telemetry_helpers import Traced

FAILED = ToolCallFinished(
    turn_id="turn-1", agent_id="agent-1", call_id="call-1", output="no", is_error=True
)
ACCEPT = CommandEnvelope(command_id="c9", payload=AcceptTask(task_id="1"))
LAUNCH = AgentLaunch(
    Agent("agent-1", "coder", "t1", "token-1"),
    "url",
    "Go.",
    Settings(),
    ".",
    "",
    (),
    "w",
    process_tag=make_id(),
    place=ContainerPlace("container-1", "/work"),
)


class Unkept(NoTelemetry):
    """Telemetry keeping no records, which remembers the names of any it's given anyway."""

    def __init__(self) -> None:
        self.recorded: list[str] = []

    def record(
        self,
        name: str,
        body: object,
        attributes: Attributes | None = None,
        severity: Severity = "info",
        parent: Span | None = None,
    ) -> None:
        self.recorded.append(name)


@pytest.fixture(params=["off", "no logs"])
def unkept(request: pytest.FixtureRequest) -> Iterator[Telemetry]:
    """Telemetry that keeps no log records: turned off, or started without a log pipeline."""
    if request.param == "off":
        yield NoTelemetry()
        return
    telemetry = otel_telemetry(InMemorySpanExporter(), InMemoryMetricReader(), Resource.create({}))
    yield telemetry
    telemetry.close()


def test_telemetry_without_a_log_pipeline_keeps_no_records(unkept: Telemetry) -> None:
    assert not unkept.keeps_records


async def test_publishing_an_event_never_dumps_it_nor_looks_up_its_agent(
    unkept: Telemetry, monkeypatch: pytest.MonkeyPatch
) -> None:
    looked_up: list[str] = []

    def fail_to_dump(self: ToolCallFinished, **kwargs: Any) -> dict[str, Any]:
        raise AssertionError("dumped an event no record keeps")

    def find_agent(agent_id: str) -> AgentFacts | None:
        looked_up.append(agent_id)
        return None

    monkeypatch.setattr(ToolCallFinished, "model_dump", fail_to_dump)
    outbox = Outbox(lambda: "a", FakeStore())
    outbox.telemetry = unkept
    outbox.find_agent = find_agent
    sent: list[EventEnvelope] = []
    outbox.deliver = sent.append

    outbox.put_nowait(FAILED)

    assert [envelope.payload for envelope in sent] == [FAILED]
    assert looked_up == []
    await outbox.close()


def test_a_command_is_not_recorded_when_no_record_is_kept() -> None:
    telemetry = Unkept()

    record_command(telemetry, ACCEPT, CommandScope(), ACCEPTED, NoSpan("command"))

    assert telemetry.recorded == []


def test_a_launch_is_not_recorded_when_no_record_is_kept() -> None:
    telemetry = Unkept()

    record_launch(telemetry, LAUNCH, "claude", ("code-style",), NoSpan("process"))

    assert telemetry.recorded == []


def test_telemetry_with_a_log_pipeline_keeps_records() -> None:
    traced = Traced()

    assert traced.telemetry.keeps_records
    traced.close()


def test_the_control_planes_lookup_knows_no_agent() -> None:
    assert find_no_agent("agent-1") is None
