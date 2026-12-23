import logging
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from orbit.tracing import AttributeKey, Attributes, RecordName, Severity

LOGGER = "orbit"

Recorder = Callable[[str, object, Attributes, Severity], None]

_TRACEBACK_FORMATTER = logging.Formatter()

_emitting_thread = threading.local()


@contextmanager
def skip_lines() -> Iterator[None]:
    """Run the block without exporting the lines logged in it, so a failing export can't loop."""
    _emitting_thread.busy = True
    try:
        yield
    finally:
        _emitting_thread.busy = False


def decide_line_severity(level: int) -> Severity:
    return "error" if level >= logging.ERROR else "warn"


def compose_line_body(record: logging.LogRecord) -> dict[str, str]:
    message = {"message": record.getMessage()}
    if not record.exc_info:
        return message
    return {**message, "exception": _TRACEBACK_FORMATTER.formatException(record.exc_info)}


class LogLines(logging.Handler):
    """Turns each WARNING-and-above line of orbit's logger, while attached, into a record made
    through ``record``; lines logged while it's emitting one, or while records are exported, are
    dropped."""

    def __init__(self, record: Recorder) -> None:
        super().__init__(logging.WARNING)
        self._record = record

    def attach(self) -> None:
        logging.getLogger(LOGGER).addHandler(self)

    def detach(self) -> None:
        logging.getLogger(LOGGER).removeHandler(self)

    def emit(self, record: logging.LogRecord) -> None:
        if getattr(_emitting_thread, "busy", False):
            return
        with skip_lines():
            try:
                attributes = {AttributeKey.LOGGER: record.name}
                self._record(
                    RecordName.LOG_LINE,
                    compose_line_body(record),
                    attributes,
                    decide_line_severity(record.levelno),
                )
            except Exception:
                self.handleError(record)
