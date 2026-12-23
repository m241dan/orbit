from collections.abc import Callable, Iterable, Sequence
from contextlib import AbstractContextManager

from orbit.tracing.context import NoSpan, span_block
from orbit.tracing.port import Attributes, Carrier, Reading, Severity, Span


class NoTelemetry:
    def span(
        self, name: str, attributes: Attributes | None = None, links: Sequence[Span] = ()
    ) -> AbstractContextManager[NoSpan]:
        return span_block(self.start(name, attributes, links))

    def start(
        self, name: str, attributes: Attributes | None = None, links: Sequence[Span] = ()
    ) -> NoSpan:
        return NoSpan(name)

    def carry[E: Carrier](self, envelope: E) -> E:
        return envelope

    def carried(self, envelope: Carrier) -> NoSpan:
        return NoSpan("carried")

    @property
    def keeps_records(self) -> bool:
        return False

    def record(
        self,
        name: str,
        body: object,
        attributes: Attributes | None = None,
        severity: Severity = "info",
        parent: Span | None = None,
    ) -> None: ...

    def hide(self, value: str, kind: str) -> None: ...

    def forget(self, value: str) -> None: ...


class NoGauges:
    def register(
        self, name: str, unit: str, description: str, read: Callable[[], Iterable[Reading]]
    ) -> None: ...
