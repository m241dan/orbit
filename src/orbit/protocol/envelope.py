from collections.abc import Mapping
from typing import Protocol, Self

from pydantic import Field

from orbit.protocol.commands import Command
from orbit.protocol.events import (
    AgentsChanged,
    BatchChanged,
    BatchDeleted,
    BatchFinished,
    Catalog,
    DirectoryListing,
    Event,
    FindingShown,
    HabitatChanged,
    HabitatProgress,
    HistoryPage,
    MemoryUse,
    ReportShown,
    ReportsListed,
    ScenarioShown,
    SessionStateChanged,
    Snapshot,
    TaskShown,
    UsageChanged,
    UsageTotals,
    Welcome,
    WorkspaceCloning,
)
from orbit.protocol.models import WireTolerant

SESSIONLESS_EVENTS: tuple[type[Event], ...] = (
    UsageChanged,
    Catalog,
    SessionStateChanged,
    HabitatChanged,
    HabitatProgress,
    WorkspaceCloning,
    BatchChanged,
    BatchDeleted,
    BatchFinished,
    AgentsChanged,
    UsageTotals,
    DirectoryListing,
    ReportsListed,
    ReportShown,
    MemoryUse,
)

CONNECTION_EVENTS: tuple[type[Event], ...] = (
    Welcome,
    Catalog,
    Snapshot,
    HistoryPage,
    TaskShown,
    AgentsChanged,
    UsageTotals,
    DirectoryListing,
    ReportsListed,
    ReportShown,
    ScenarioShown,
    FindingShown,
    MemoryUse,
)

CONTROL_PLANE_EVENTS: tuple[type[Event], ...] = (
    Welcome,
    Catalog,
    UsageChanged,
    WorkspaceCloning,
    BatchChanged,
    BatchDeleted,
    BatchFinished,
    AgentsChanged,
    UsageTotals,
    DirectoryListing,
    MemoryUse,
)


class _Envelope(WireTolerant):
    workspace: str | None = None
    traceparent: str | None = None
    tracestate: str | None = None


class CommandEnvelope(_Envelope):
    """A command, ``payload``, with the ``command_id`` its sender chose for it, and the
    ``workspace`` and ``session`` it's for: ``None`` means the one the connection is attached
    to and the session it views."""

    command_id: str = Field(min_length=1)
    session: str | None = None
    payload: Command


class EventEnvelope(_Envelope):
    """An event, ``payload``, with its place ``seq`` in the backend's stream, counted from 1,
    and the ``session`` it belongs to, if any."""

    seq: int = Field(ge=1)
    session: str | None = None
    payload: Event


class _Traced(Protocol):
    @property
    def traceparent(self) -> str | None: ...

    @property
    def tracestate(self) -> str | None: ...

    def __replace__(
        self, *, traceparent: str | None = ..., tracestate: str | None = ...
    ) -> Self: ...


def trace_carrier(envelope: _Traced) -> dict[str, str]:
    fields = {"traceparent": envelope.traceparent, "tracestate": envelope.tracestate}
    return {name: value for name, value in fields.items() if value is not None}


def with_trace_carrier[E: _Traced](envelope: E, carrier: Mapping[str, str]) -> E:
    traceparent, tracestate = carrier.get("traceparent"), carrier.get("tracestate")
    return envelope.__replace__(traceparent=traceparent, tracestate=tracestate)


Snapshot.model_rebuild()
HistoryPage.model_rebuild()
EventEnvelope.model_rebuild()
