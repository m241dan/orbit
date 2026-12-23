import asyncio
import cProfile
import sys
import threading
import time
import traceback
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TextIO


@dataclass
class LoopWatchdog:
    """Logs each time ``loop``, running in thread ``thread_id``, is blocked for over ``threshold``
    seconds, checking every ``interval`` seconds."""

    loop: asyncio.AbstractEventLoop
    thread_id: int
    name: str
    log: TextIO
    threshold: float = 0.05
    interval: float = 0.01
    _thread: threading.Thread | None = field(default=None, init=False)
    _stopping: threading.Event = field(default_factory=threading.Event, init=False)
    _pending: threading.Event = field(default_factory=threading.Event, init=False)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._watch, name=f"{self.name}-watchdog")
        self._thread.daemon = True
        self._thread.start()

    def stop(self) -> None:
        if self._thread is None:
            return
        self._stopping.set()
        self._pending.set()
        self._thread.join()

    def _watch(self) -> None:
        while not self._stopping.is_set():
            self._check()
            self._stopping.wait(self.interval)

    def _check(self) -> None:
        ran = self._pending = threading.Event()
        started = time.monotonic()
        self.loop.call_soon_threadsafe(ran.set)
        if ran.wait(self.threshold) or self._stopping.is_set():
            return
        self._write(
            f"{_now()} {self.name} blocked for {_ms(time.monotonic() - started)} so far;"
            f" its thread was running:\n{self._stack()}"
        )
        ran.wait()
        self._write(f"{_now()} {self.name} unblocked after {_ms(time.monotonic() - started)}\n")

    def _stack(self) -> str:
        return "".join(traceback.format_stack(sys._current_frames()[self.thread_id]))

    def _write(self, record: str) -> None:
        self.log.write(record)
        self.log.flush()


def _now() -> str:
    return datetime.now().isoformat(sep=" ", timespec="milliseconds")


def _ms(seconds: float) -> str:
    return f"{seconds * 1000:.0f} ms"


@contextmanager
def profiled(directory: Path, name: str) -> Iterator[None]:
    """Profile the current thread, and log each time its loop is blocked, while the block runs, into
    ``directory``. Only one profile can be on at a time, so if another thread's is on, this
    writes only the log."""
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / f"{name}-blocked.log").open("w") as log:
        watchdog = LoopWatchdog(asyncio.get_running_loop(), threading.get_ident(), name, log)
        watchdog.start()
        try:
            with _profile(directory / f"{name}.prof"):
                yield
        finally:
            watchdog.stop()


@contextmanager
def _profile(path: Path) -> Iterator[None]:
    profile = cProfile.Profile()
    try:
        profile.enable()
    except ValueError:
        yield
        return
    try:
        yield
    finally:
        profile.disable()
        profile.dump_stats(path)
