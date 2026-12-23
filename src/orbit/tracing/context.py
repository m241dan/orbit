from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from orbit.tracing.port import Attributes, AttributeValue, Span, SpanHandle


@dataclass(frozen=True, eq=False)
class NoSpan:
    name: str

    def set(self, **attributes: AttributeValue) -> None: ...

    def set_attributes(self, attributes: Attributes) -> None: ...

    def event(self, name: str, attributes: Attributes | None = None) -> None: ...

    def error(self, message: str, exception: BaseException | None = None) -> None: ...

    def end(self) -> None: ...

    def use(self) -> AbstractContextManager[Span]:
        return use_span(self)


_NONE = NoSpan("none")
_current: ContextVar[Span] = ContextVar("orbit_current_span", default=_NONE)


def current_span() -> Span:
    return _current.get()


@contextmanager
def use_span[S: Span](span: S) -> Iterator[S]:
    token = _current.set(span)
    try:
        yield span
    finally:
        _current.reset(token)


@contextmanager
def no_span() -> Iterator[None]:
    """Make no span current for a block, restoring the one before after it: for starting work that
    outlives the block, such as a background task, which must not record on its starter's span."""
    with use_span(_NONE):
        yield


@contextmanager
def span_block[H: SpanHandle](handle: H) -> Iterator[H]:
    """Make ``handle`` the current span for a block and end it on leaving, recording an error
    escaping the block on it and re-raising it."""
    try:
        with use_span(handle):
            yield handle
    except Exception as error:
        handle.error(str(error), error)
        raise
    finally:
        handle.end()
