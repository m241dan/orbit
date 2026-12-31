import os
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager

opened: list[str] = []
_recording = threading.Event()


def _record_open(event: str, args: tuple[object, ...]) -> None:
    if not _recording.is_set():
        return
    if event == "open" and isinstance(args[0], (str, os.PathLike)):
        opened.append(os.path.realpath(os.fspath(args[0])))


sys.addaudithook(_record_open)


@contextmanager
def record_opens() -> Iterator[None]:
    opened.clear()
    _recording.set()
    try:
        yield
    finally:
        _recording.clear()
