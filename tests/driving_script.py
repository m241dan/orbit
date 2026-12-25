import argparse
import asyncio
import runpy
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any, cast

from orbit.headless.exchange import Channel, Greeting
from orbit.headless.exchange_progress import Failed
from orbit.protocol import Command, Event
from tests.overview_fakes import Answer, FakeConnection
from tests.server_fakes import Lines

READS = ["skills/driving-orbit/**"]
SKILL = Path(__file__).parent.parent / "skills" / "driving-orbit"
SCRIPT = SKILL / "scripts" / "drive.py"
LAUNCHER = SKILL / "scripts" / "drive"

SPACE: dict[str, Any] = runpy.run_path(str(SCRIPT), run_name="driving")

main = cast(Callable[[Sequence[str]], int], SPACE["main"])
drive = cast(Callable[[object], Awaitable[int | Failed]], SPACE["drive"])
parse = cast(Callable[[], argparse.ArgumentParser], SPACE["build_parser"])
make_run = cast(Callable[..., object], SPACE["Run"])


class Driven:
    """The driver talking to a control plane that gives ``answers``, its lines in ``said``."""

    def __init__(self, answers: dict[type[Command], Answer] | None = None) -> None:
        self.connection = FakeConnection(answers)
        self._lines = Lines()

    @property
    def said(self) -> list[str]:
        return self._lines.said

    async def run(self, *argv: str, stdin: bytes = b"") -> int | Failed:
        channel = Channel(self.connection, self.connection, Greeting("drive test", "hello"))
        run = make_run(parse().parse_args(argv), stdin, channel, self._lines)
        return await asyncio.wait_for(drive(run), 5)

    def tell_later(self, *events: Event) -> None:
        def tell() -> None:
            for event in events:
                self.connection.tell(event)

        asyncio.get_running_loop().call_later(0.02, tell)
