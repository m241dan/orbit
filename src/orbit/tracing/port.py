from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager
from typing import Literal, Protocol, Self

type AttributeValue = (
    str | bool | int | float | Sequence[str] | Sequence[bool] | Sequence[int] | Sequence[float]
)

type Attributes = Mapping[str, AttributeValue]

type Reading = tuple[float, Attributes]

type Severity = Literal["info", "warn", "error"]


class Span(Protocol):
    def set(self, **attributes: AttributeValue) -> None: ...

    def set_attributes(self, attributes: Attributes) -> None:
        """Set ``attributes`` on the span, for names that aren't Python identifiers."""

    def event(self, name: str, attributes: Attributes | None = None) -> None: ...

    def error(self, message: str, exception: BaseException | None = None) -> None:
        """Mark the span failed with ``message``, recording ``exception`` as an event."""


class SpanHandle(Span, Protocol):
    """A span that outlives the block that starts it, and ends when told to."""

    def end(self) -> None: ...

    def use(self) -> AbstractContextManager[Span]: ...


class Carrier(Protocol):
    @property
    def traceparent(self) -> str | None: ...

    @property
    def tracestate(self) -> str | None: ...

    def __replace__(
        self, *, traceparent: str | None = ..., tracestate: str | None = ...
    ) -> Self: ...


class Telemetry(Protocol):
    """What starts spans, each a child of the current span, if any, records log records, and carries
    the current span's trace context in envelopes."""

    def span(
        self, name: str, attributes: Attributes | None = None, links: Sequence[Span] = ()
    ) -> AbstractContextManager[Span]:
        """A span current for the block and ended on leaving it; an error escaping the block is
        recorded on it and re-raised."""

    def start(
        self, name: str, attributes: Attributes | None = None, links: Sequence[Span] = ()
    ) -> SpanHandle:
        """A span that runs until its ``end``, linked to each of ``links``: spans of this process,
        or remote ones from :meth:`carried`."""

    def carry[E: Carrier](self, envelope: E) -> E: ...

    def carried(self, envelope: Carrier) -> Span:
        """The remote span whose trace context ``envelope`` carries, to make current so the spans
        started under it are its children, or to link to."""

    @property
    def keeps_records(self) -> bool:
        """Whether :meth:`record` keeps the log records it's given, so callers can skip building a
        body that would be thrown away."""
        ...

    def record(
        self,
        name: str,
        body: object,
        attributes: Attributes | None = None,
        severity: Severity = "info",
        parent: Span | None = None,
    ) -> None:
        """Emit one log record whose ``body`` is a JSON-able value, carrying the trace context of
        ``parent``, or of the current span when ``parent`` is ``None``."""

    def hide(self, value: str, kind: str) -> None:
        """Have log records show ``[redacted:<kind>]`` in place of ``value`` from now on."""

    def forget(self, value: str) -> None: ...


class Gauges(Protocol):
    def register(
        self, name: str, unit: str, description: str, read: Callable[[], Iterable[Reading]]
    ) -> None:
        """Have the gauge ``name`` report what ``read`` gives each time metrics are collected.
        ``read`` may be called from any thread, so it only reads, and quickly."""


def drop_unknown[K, V](known: Mapping[K, V | None]) -> dict[K, V]:
    return {name: value for name, value in known.items() if value is not None}
