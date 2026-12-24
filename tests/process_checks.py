import asyncio
import contextlib
import socket
from collections.abc import Iterator, Mapping
from pathlib import Path

import pytest

from orbit.agent.external.processes import process_alive


def _zombie(pid: int) -> bool:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return False
    return stat.rpartition(")")[2].split()[0] == "Z"


async def gone(pid: int) -> bool:
    """Whether process ``pid`` has exited within a few seconds, a zombie counting as gone, as an
    orphan is only reaped once its new parent gets to it."""
    for _ in range(100):
        if not process_alive(pid) or _zombie(pid):
            return True
        await asyncio.sleep(0.05)
    return False


DETACHED = (
    "import subprocess, sys; "
    "sleeper = subprocess.Popen(['sleep', '30'], start_new_session=True, "
    "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); "
    "print(sleeper.pid, flush=True)"
)
"""Python that starts a sleep in a session of its own, as an agent's shell tool starts each
command, prints the sleep's pid and goes on: what stopping a process group can't reach."""


SHELL_VARIABLES = frozenset({"PWD", "SHLVL", "_"})
"""The variables the shell that starts each program may add to its environment, whichever
shell ``/bin/sh`` is."""


def drop_shell_variables(env: Mapping[str, str]) -> dict[str, str]:
    return {name: value for name, value in env.items() if name not in SHELL_VARIABLES}


OWN_SCORE = Path("/proc/self/oom_score_adj")


@contextlib.contextmanager
def ordinary_score() -> Iterator[None]:
    """Give this process the ordinary OOM killer score adjustment, 0, for the block, as it may have
    inherited 1000 from an orbit that started it; skips the test where the score can't be
    lowered."""
    before = OWN_SCORE.read_text()
    try:
        OWN_SCORE.write_text("0")
    except OSError:
        pytest.skip("this process's OOM score adjustment can't be lowered")
    try:
        yield
    finally:
        OWN_SCORE.write_text(before)


def is_port_open(port: int) -> bool:
    try:
        socket.create_connection(("127.0.0.1", port), timeout=1).close()
    except OSError:
        return False
    return True
