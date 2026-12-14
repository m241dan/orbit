"""The Podman adapter against a real test Podman; these run only when asked for, as
``tests/real_podman.py`` says."""

import asyncio
import signal
import uuid
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import replace
from pathlib import Path

import pytest

from orbit.agent.domain.containers import BindMount, ContainerSpec, MountMode
from orbit.agent.external.podman_runner import PodmanRunner
from tests.real_podman import IMAGE, TEST_LABEL, PodmanRun, needs_podman
from tests.waiting import eventually_awaited, never_awaited

pytestmark = [pytest.mark.podman, needs_podman]

WAIT = 20
"""Seconds a command run in a test container has, at most, to finish."""

LIST_COMMANDS = "for p in /proc/[0-9]*; do tr '\\0' ' ' < $p/cmdline; echo; done"
"""A script printing the command line of every process in the container, one a line."""

STARTUP = 5
"""Seconds, longer than any lag in starting a command, that a command left before it started
is watched for, to see it never starts."""


def make_spec(run: PodmanRun, binds: Sequence[BindMount] = ()) -> ContainerSpec:
    """A spec for a debian container labelled as ``run``'s, with ``binds``."""
    return ContainerSpec(
        image=IMAGE,
        user="root",
        binds=tuple(binds),
        env={},
        network="none",
        memory_mb=None,
        cpus=None,
        labels={TEST_LABEL: run.run_id},
    )


def bind(source: Path, mode: MountMode) -> BindMount:
    """``source`` bound at ``/work`` as ``mode`` says."""
    return BindMount(str(source), "/work", mode)


@pytest.fixture
def runner_id() -> str:
    """An id no other test's runner has."""
    return f"test-{uuid.uuid4().hex}"


@pytest.fixture
async def runner(
    test_podman: PodmanRun, scratch_dir: Path, runner_id: str
) -> AsyncIterator[PodmanRunner]:
    """A runner of its own on the test Podman, binding from ``scratch_dir``, whose containers
    are removed when the test ends."""
    own = PodmanRunner(test_podman.podman, runner_id, [str(scratch_dir)])
    try:
        yield own
    finally:
        await own.remove_leftovers()


async def run_in(
    runner: PodmanRunner,
    container_id: str,
    command: Sequence[str],
    stdin: bytes = b"",
    env: Mapping[str, str] | None = None,
) -> tuple[bytes, int | None]:
    """What ``command`` run in ``container_id`` prints given ``stdin``, and its exit status."""
    async with runner.exec(container_id, command, "/", env or {}) as process:
        output, _ = await asyncio.wait_for(process.communicate(stdin), WAIT)
    return output, process.returncode


async def test_a_command_gets_its_stdin_and_prints_it(
    runner: PodmanRunner, test_podman: PodmanRun
) -> None:
    container_id = await runner.start(make_spec(test_podman))

    assert await run_in(runner, container_id, ["cat"], b"hi") == (b"hi", 0)


async def test_a_commands_exit_status_is_relayed(
    runner: PodmanRunner, test_podman: PodmanRun
) -> None:
    container_id = await runner.start(make_spec(test_podman))

    assert await run_in(runner, container_id, ["sh", "-c", "exit 3"]) == (b"", 3)


async def test_a_signal_sent_to_the_process_ends_the_command(
    runner: PodmanRunner, test_podman: PodmanRun
) -> None:
    container_id = await runner.start(make_spec(test_podman))

    # ``sh`` says it's ready only once the relay has its handlers and ``podman exec`` runs, and
    # then becomes ``sleep``, keeping the recorded pid the signal is forwarded to.
    command = ["sh", "-c", "echo ready; exec sleep 60"]
    async with runner.exec(container_id, command, "/", {}) as process:
        assert process.stdout is not None
        assert await asyncio.wait_for(process.stdout.readline(), WAIT) == b"ready\n"
        process.send_signal(signal.SIGTERM)
        status = await asyncio.wait_for(process.wait(), WAIT)

    assert status == 128 + signal.SIGTERM
    output, _ = await run_in(runner, container_id, ["sh", "-c", LIST_COMMANDS])
    assert b"sleep 60" not in output


async def list_commands(runner: PodmanRunner, container_id: str) -> bytes:
    """The command lines of every process in ``container_id``, one a line."""
    output, _ = await run_in(runner, container_id, ["sh", "-c", LIST_COMMANDS])
    return output


async def sleep_listed(runner: PodmanRunner, container_id: str) -> bool:
    """Whether ``sleep 60`` runs in ``container_id``."""
    return b"sleep 60" in await list_commands(runner, container_id)


async def sleep_gone(runner: PodmanRunner, container_id: str) -> bool:
    """Whether ``sleep 60`` no longer runs in ``container_id``."""
    return not await sleep_listed(runner, container_id)


async def test_leaving_exec_with_the_command_running_ends_it(
    runner: PodmanRunner, test_podman: PodmanRun
) -> None:
    container_id = await runner.start(make_spec(test_podman))

    async with runner.exec(container_id, ["sleep", "60"], "/", {}):
        await eventually_awaited(lambda: sleep_listed(runner, container_id), timeout=WAIT, poll=0.2)

    await eventually_awaited(lambda: sleep_gone(runner, container_id), timeout=WAIT, poll=0.2)


async def test_leaving_exec_after_killing_the_relay_ends_the_command(
    runner: PodmanRunner, test_podman: PodmanRun
) -> None:
    container_id = await runner.start(make_spec(test_podman))

    async with runner.exec(container_id, ["sleep", "60"], "/", {}) as process:
        await eventually_awaited(lambda: sleep_listed(runner, container_id), timeout=WAIT, poll=0.2)
        process.kill()
        await asyncio.wait_for(process.wait(), WAIT)

    await eventually_awaited(lambda: sleep_gone(runner, container_id), timeout=WAIT, poll=0.2)


async def test_leaving_exec_as_soon_as_it_yields_ends_the_command(
    runner: PodmanRunner, test_podman: PodmanRun
) -> None:
    container_id = await runner.start(make_spec(test_podman))

    async with runner.exec(container_id, ["sleep", "60"], "/", {}):
        pass

    # Gone at once proves nothing, since ``sleep`` may not have started yet: it must not start
    # after the block is left.
    await never_awaited(lambda: sleep_listed(runner, container_id), window=STARTUP, poll=0.2)


async def test_a_stopped_container_is_no_longer_listed(
    runner: PodmanRunner, test_podman: PodmanRun
) -> None:
    container_id = await runner.start(make_spec(test_podman))
    assert [info.state for info in await runner.list_containers({})] == ["running"]

    await runner.stop(container_id)

    assert await runner.list_containers({}) == []


async def test_a_runner_with_the_same_id_removes_what_the_last_one_left(
    runner: PodmanRunner, test_podman: PodmanRun, scratch_dir: Path, runner_id: str
) -> None:
    await runner.start(make_spec(test_podman))
    successor = PodmanRunner(test_podman.podman, runner_id, [str(scratch_dir)])

    await successor.remove_leftovers()

    assert await runner.list_containers({}) == []


async def test_a_writable_bind_is_shared_both_ways(
    runner: PodmanRunner, test_podman: PodmanRun, scratch_dir: Path
) -> None:
    (scratch_dir / "from-test").write_text("test\n")
    container_id = await runner.start(make_spec(test_podman, [bind(scratch_dir, "writable")]))

    assert await run_in(runner, container_id, ["cat", "/work/from-test"]) == (b"test\n", 0)
    write = ["sh", "-c", "echo container > /work/from-container"]
    assert await run_in(runner, container_id, write) == (b"", 0)
    assert (scratch_dir / "from-container").read_text() == "container\n"


async def test_an_overlay_binds_writes_stay_in_the_container(
    runner: PodmanRunner, test_podman: PodmanRun, scratch_dir: Path
) -> None:
    (scratch_dir / "from-test").write_text("test\n")
    container_id = await runner.start(make_spec(test_podman, [bind(scratch_dir, "overlay")]))

    write = ["sh", "-c", "echo container > /work/from-container && cat /work/from-test"]
    assert await run_in(runner, container_id, write) == (b"test\n", 0)
    assert await run_in(runner, container_id, ["cat", "/work/from-container"]) == (
        b"container\n",
        0,
    )
    assert not (scratch_dir / "from-container").exists()


async def test_home_files_are_written_into_the_started_container(
    runner: PodmanRunner, test_podman: PodmanRun
) -> None:
    spec = replace(make_spec(test_podman), home_files={".claude/settings.json": "{}"})

    container_id = await runner.start(spec)

    assert await run_in(runner, container_id, ["cat", "/root/.claude/settings.json"]) == (b"{}", 0)
