"""What tracing offers the code it traces: spans, the telemetry that starts them and records log
records, the envelopes that carry their trace context between processes, and the gauges that
report live values."""

from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager
from typing import Literal, Protocol, Self

type AttributeValue = (
    str | bool | int | float | Sequence[str] | Sequence[bool] | Sequence[int] | Sequence[float]
)
"""What a span attribute may hold: a value, or a sequence of values of one kind."""

type Attributes = Mapping[str, AttributeValue]
"""A span's, an event's or a gauge's value's attributes, by name."""

type Reading = tuple[float, Attributes]
"""A gauge's value, with its attributes."""

type Severity = Literal["info", "warn", "error"]
"""How severe what a log record tells is."""


class Span(Protocol):
    """One timed operation, with the attributes, events and failure recorded on it."""

    def set(self, **attributes: AttributeValue) -> None:
        """Set ``attributes`` on the span."""

    def set_attributes(self, attributes: Attributes) -> None:
        """Set ``attributes`` on the span, for names that aren't Python identifiers."""

    def event(self, name: str, attributes: Attributes | None = None) -> None:
        """Record that ``name`` happened now, with ``attributes``."""

    def error(self, message: str, exception: BaseException | None = None) -> None:
        """Mark the span failed with ``message``, recording ``exception`` as an event."""


class SpanHandle(Span, Protocol):
    """A span that outlives the block that starts it, and ends when told to."""

    def end(self) -> None:
        """End the span now."""

    def use(self) -> AbstractContextManager[Span]:
        """Make the span the current one for a block, without ending it."""


class Carrier(Protocol):
    """What carries a trace context between processes, as orbit's envelopes do: its W3C
    ``traceparent`` and ``tracestate``, and copies carrying others."""

    @property
    def traceparent(self) -> str | None:
        """The W3C ``traceparent`` carried, if any."""

    @property
    def tracestate(self) -> str | None:
        """The W3C ``tracestate`` carried, if any."""

    def __replace__(self, *, traceparent: str | None = ..., tracestate: str | None = ...) -> Self:
        """A copy carrying ``traceparent`` and ``tracestate`` instead."""


class Telemetry(Protocol):
    """What starts spans, each a child of the current span, if any, records log records, and
    carries the current span's trace context in envelopes."""

    def span(
        self, name: str, attributes: Attributes | None = None, links: Sequence[Span] = ()
    ) -> AbstractContextManager[Span]:
        """A span called ``name``, linked to each of ``links``, current for the block and ended
        on leaving it; an error escaping the block is recorded on it and re-raised."""

    def start(
        self, name: str, attributes: Attributes | None = None, links: Sequence[Span] = ()
    ) -> SpanHandle:
        """A span called ``name`` that runs until its ``end``, linked to each of ``links``: spans
        of this process, or remote ones from :meth:`carried`."""

    def carry[E: Carrier](self, envelope: E) -> E:
        """``envelope`` carrying the current span's trace context."""

    def carried(self, envelope: Carrier) -> Span:
        """The remote span whose trace context ``envelope`` carries, to make current so the
        spans started under it are its children, or to link to."""

    @property
    def keeps_records(self) -> bool:
        """Whether :meth:`record` keeps the log records it's given, so callers can skip building
        a record's body when it would be thrown away."""
        ...

    def record(
        self,
        name: str,
        body: object,
        attributes: Attributes | None = None,
        severity: Severity = "info",
        parent: Span | None = None,
    ) -> None:
        """Emit one log record called ``name`` whose body is ``body``, a JSON-able value, with
        ``attributes``, at ``severity``, carrying the trace context of ``parent``, or of the
        current span when ``parent`` is ``None``."""

    def hide(self, value: str, kind: str) -> None:
        """Have log records show ``[redacted:<kind>]`` in place of ``value`` from now on."""

    def forget(self, value: str) -> None:
        """Stop redacting ``value`` in log records, as :meth:`hide` had them."""


class Gauges(Protocol):
    """What reports live values, each gauge read as metrics are collected."""

    def register(
        self, name: str, unit: str, description: str, read: Callable[[], Iterable[Reading]]
    ) -> None:
        """Have the gauge ``name``, measured in ``unit`` and described by ``description``,
        report what ``read`` gives each time metrics are collected: a value for each set of
        attributes. ``read`` may be called from any thread, so it only reads, and quickly."""


def drop_unknown[K, V](known: Mapping[K, V | None]) -> dict[K, V]:
    """The entries of ``known`` whose values are known: all but those that are ``None``."""
    return {name: value for name, value in known.items() if value is not None}
