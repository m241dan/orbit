"""Orbit's own warning and error log lines, exported as log records beside its events and
commands (the telemetry plan's decisions 12 and 15)."""

import logging
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from orbit.tracing import Attributes, Severity

LOGGER = "orbit"
"""The logger, with those under it, whose lines are exported; never ``opentelemetry``'s."""

LOG_LINE = "orbit.log"
"""The name of the log record each line becomes."""

LOGGER_KEY = "orbit.logger"
"""The attribute naming the logger a line was logged on."""

Recorder = Callable[[str, object, Attributes, Severity], None]
"""Emits one log record, given its name, body, attributes and severity, under orbit's current
span."""

_FORMATTER = logging.Formatter()  # Formats tracebacks as logging's handlers do.

_thread = threading.local()  # Whether this thread is emitting a line, or exporting records.


@contextmanager
def skip_lines() -> Iterator[None]:
    """Run the block, an export of log records or the emitting of a line, without exporting the
    lines logged in it, so a failing export can't loop."""
    _thread.busy = True
    try:
        yield
    finally:
        _thread.busy = False


def decide_line_severity(level: int) -> Severity:
    """The severity of a line logged at ``level``: ``error`` from ERROR up, ``warn`` below."""
    return "error" if level >= logging.ERROR else "warn"


def compose_line_body(record: logging.LogRecord) -> dict[str, str]:
    """The body of ``record``'s log record: its message, and its traceback if it has one."""
    message = {"message": record.getMessage()}
    if not record.exc_info:
        return message
    return {**message, "exception": _FORMATTER.formatException(record.exc_info)}


class LogLines(logging.Handler):
    """Turns each WARNING-and-above line of orbit's logger, while attached, into an ``orbit.log``
    record made through ``record``; lines logged while it's emitting one, or while records are
    exported, are dropped."""

    def __init__(self, record: Recorder) -> None:
        super().__init__(logging.WARNING)
        self._record = record

    def attach(self) -> None:
        """Have orbit's logger's lines come here too."""
        logging.getLogger(LOGGER).addHandler(self)

    def detach(self) -> None:
        """Stop orbit's logger's lines coming here."""
        logging.getLogger(LOGGER).removeHandler(self)

    def emit(self, record: logging.LogRecord) -> None:
        """Make the record of ``record``, unless this thread is emitting or exporting already."""
        if getattr(_thread, "busy", False):
            return
        with skip_lines():
            try:
                attributes = {LOGGER_KEY: record.name}
                self._record(
                    LOG_LINE,
                    compose_line_body(record),
                    attributes,
                    decide_line_severity(record.levelno),
                )
            except Exception:
                self.handleError(record)
