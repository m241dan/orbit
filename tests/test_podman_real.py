"""The Podman adapter against a real test Podman; these run only when asked for, as
``tests/real_podman.py`` says, and those starting mapped containers only when user-namespaced
containers are asked for too."""

import asyncio
import signal
import uuid
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import replace
from pathlib import Path

import pytest

from orbit.agent.domain.containers import BindMount, BuildSpec, ContainerSpec, MountMode
from orbit.agent.domain.mounts import choose_state_binds, find_state_layout
from orbit.agent.domain.runtimes import CLAUDE, KIRO
from orbit.agent.external.claude_cli import build_claude_home_files
from orbit.agent.external.kiro_agents import build_kiro_home_files
from orbit.agent.external.podman_runner import ContainerRefused, OutputStream, PodmanRunner
from tests.real_podman import (
    IMAGE,
    TEST_LABEL,
    PodmanRun,
    needs_podman,
    needs_podman_userns,
    remove_images,
)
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
        memory=None,
        cpus=None,
        labels={TEST_LABEL: run.run_id},
    )


def bind(source: Path, mode: MountMode) -> BindMount:
    """``source`` bound at ``/work`` as ``mode`` says."""
    return BindMount(str(source), "/work", mode)


@pytest.fixture
def runner_id() -> str:
    """An id no other test's runner has."""
    return f"test{uuid.uuid4().hex}"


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
    container_id = (await runner.start(make_spec(test_podman))).container_id

    assert await run_in(runner, container_id, ["cat"], b"hi") == (b"hi", 0)


async def test_a_commands_exit_status_is_relayed(
    runner: PodmanRunner, test_podman: PodmanRun
) -> None:
    container_id = (await runner.start(make_spec(test_podman))).container_id

    assert await run_in(runner, container_id, ["sh", "-c", "exit 3"]) == (b"", 3)


async def test_a_signal_sent_to_the_process_ends_the_command(
    runner: PodmanRunner, test_podman: PodmanRun
) -> None:
    container_id = (await runner.start(make_spec(test_podman))).container_id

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
    container_id = (await runner.start(make_spec(test_podman))).container_id

    async with runner.exec(container_id, ["sleep", "60"], "/", {}):
        await eventually_awaited(lambda: sleep_listed(runner, container_id), timeout=WAIT, poll=0.2)

    await eventually_awaited(lambda: sleep_gone(runner, container_id), timeout=WAIT, poll=0.2)


async def test_leaving_exec_after_killing_the_relay_ends_the_command(
    runner: PodmanRunner, test_podman: PodmanRun
) -> None:
    container_id = (await runner.start(make_spec(test_podman))).container_id

    async with runner.exec(container_id, ["sleep", "60"], "/", {}) as process:
        await eventually_awaited(lambda: sleep_listed(runner, container_id), timeout=WAIT, poll=0.2)
        process.kill()
        await asyncio.wait_for(process.wait(), WAIT)

    await eventually_awaited(lambda: sleep_gone(runner, container_id), timeout=WAIT, poll=0.2)


async def test_leaving_exec_as_soon_as_it_yields_ends_the_command(
    runner: PodmanRunner, test_podman: PodmanRun
) -> None:
    container_id = (await runner.start(make_spec(test_podman))).container_id

    async with runner.exec(container_id, ["sleep", "60"], "/", {}):
        pass

    # Gone at once proves nothing, since ``sleep`` may not have started yet: it must not start
    # after the block is left.
    await never_awaited(lambda: sleep_listed(runner, container_id), window=STARTUP, poll=0.2)


async def test_processes_lists_a_background_sleep_with_a_stable_start_time(
    runner: PodmanRunner, test_podman: PodmanRun
) -> None:
    container_id = (await runner.start(make_spec(test_podman))).container_id
    command = ["sh", "-c", "sleep 60 > /dev/null 2>&1 & echo $!"]
    output, _ = await run_in(runner, container_id, command)
    pid = int(output)

    first = await runner.list_processes(container_id)
    second = await runner.list_processes(container_id)

    [sleep] = [process for process in first if process.pid == pid]
    assert sleep in second


async def test_a_stopped_container_is_no_longer_listed(
    runner: PodmanRunner, test_podman: PodmanRun
) -> None:
    container_id = (await runner.start(make_spec(test_podman))).container_id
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
    container_id = (
        await runner.start(make_spec(test_podman, [bind(scratch_dir, "writable")]))
    ).container_id

    assert await run_in(runner, container_id, ["cat", "/work/from-test"]) == (b"test\n", 0)
    write = ["sh", "-c", "echo container > /work/from-container"]
    assert await run_in(runner, container_id, write) == (b"", 0)
    assert (scratch_dir / "from-container").read_text() == "container\n"


async def test_an_overlay_binds_writes_stay_in_the_container(
    runner: PodmanRunner, test_podman: PodmanRun, scratch_dir: Path
) -> None:
    (scratch_dir / "from-test").write_text("test\n")
    container_id = (
        await runner.start(make_spec(test_podman, [bind(scratch_dir, "overlay")]))
    ).container_id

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

    container_id = (await runner.start(spec)).container_id

    assert await run_in(runner, container_id, ["cat", "/root/.claude/settings.json"]) == (b"{}", 0)


AGENT_HOME = "/home/orbit-agent"
"""The home of the uid 1000 user of :func:`agent_image`, as the agent slice makes it."""


async def discard_output(stream: OutputStream, chunk: bytes) -> None:
    """Take a build's output and keep none of it."""


@pytest.fixture
async def agent_image(
    runner: PodmanRunner, test_podman: PodmanRun, scratch_dir: Path
) -> AsyncIterator[str]:
    """The id of an image built from debian's with a uid 1000 user owning its home, as the
    agent slice leaves a habitat image, and nothing of ``~/.claude``, ``~/.kiro`` or
    ``~/.local``; removed when the test ends."""
    context = scratch_dir / "agent-image"
    context.mkdir()
    (context / "Dockerfile").write_text(
        f"FROM {IMAGE}\nRUN useradd --create-home --uid 1000 orbit-agent\n"
    )
    spec = BuildSpec(str(context), "Dockerfile", None, {TEST_LABEL: test_podman.run_id})
    image_id = await runner.build(spec, discard_output)
    try:
        yield image_id
    finally:
        remove_images(test_podman, [image_id])


def make_state_binds(root: Path, runtime: str) -> tuple[BindMount, ...]:
    """``runtime``'s state binds into :data:`AGENT_HOME` from an identity root at ``root``,
    having made every source they bind from, as ``IdentityHomes.prepare`` does."""
    layout = find_state_layout(runtime)
    state = root / runtime
    for directory in layout.directories:
        (state / directory).mkdir(parents=True)
    for placeholder in layout.placeholders:
        (state / placeholder).touch()
    return choose_state_binds(str(root), runtime, AGENT_HOME)


def make_mapped_spec(
    run: PodmanRun, image: str, binds: Sequence[BindMount], home_files: Mapping[str, str]
) -> ContainerSpec:
    """A mapped spec for a container from ``image`` labelled as ``run``'s, with ``binds`` and
    ``home_files``."""
    return replace(
        make_spec(run, binds), image=image, identity="mapped", home_files=dict(home_files)
    )


@pytest.mark.podman_userns
@needs_podman_userns
async def test_a_mapped_user_writes_claudes_home_files_beside_its_state_binds(
    runner: PodmanRunner, test_podman: PodmanRun, scratch_dir: Path, agent_image: str
) -> None:
    binds = make_state_binds(scratch_dir / "identity", CLAUDE)
    spec = make_mapped_spec(test_podman, agent_image, binds, build_claude_home_files())

    container_id = (await runner.start(spec)).container_id

    read = ["cat", f"{AGENT_HOME}/.claude/settings.json"]
    assert await run_in(runner, container_id, read) == (b"{}\n", 0)
    write = ["sh", "-c", f"echo kept > {AGENT_HOME}/.claude/projects/turn"]
    assert await run_in(runner, container_id, write) == (b"", 0)
    assert (scratch_dir / "identity" / CLAUDE / "projects" / "turn").read_text() == "kept\n"


@pytest.mark.podman_userns
@needs_podman_userns
async def test_a_mapped_user_writes_kiros_agent_config_beside_its_state_binds(
    runner: PodmanRunner, test_podman: PodmanRun, scratch_dir: Path, agent_image: str
) -> None:
    binds = make_state_binds(scratch_dir / "identity", KIRO)
    home_files = build_kiro_home_files("orbit-test", {"tools": []})
    spec = make_mapped_spec(test_podman, agent_image, binds, home_files)

    container_id = (await runner.start(spec)).container_id

    read = ["cat", f"{AGENT_HOME}/.kiro/agents/orbit-test.json"]
    assert await run_in(runner, container_id, read) == (
        home_files[".kiro/agents/orbit-test.json"].encode(),
        0,
    )


SERVE = (
    "use IO::Socket::INET; $| = 1;"
    " my $server = IO::Socket::INET->new(LocalAddr => '127.0.0.1:8080', Listen => 5,"
    " ReuseAddr => 1) or die $!; print qq(ready\\n);"
    " while (my $client = $server->accept) { print $client qq(hello from the pod\\n);"
    " close $client }"
)
"""A Perl server, as the debian image has no other, answering each connection on
``localhost:8080`` with a line, which prints ``ready`` once it listens."""

REACH = 'exec 3<>"/dev/tcp/$0/$1" && cat <&3'
"""A Bash script printing what the server at the address ``$0`` and port ``$1`` sends."""


async def test_a_pods_containers_reach_each_other_on_localhost_and_nothing_outside(
    runner: PodmanRunner, test_podman: PodmanRun
) -> None:
    # The pod carries no test label: its infra container would carry it too, which removing a
    # crashed run's containers one by one can't remove.
    spec = make_spec(test_podman)
    started = await runner.start_pod([spec, spec], {})
    server, client = started.container_ids

    async with runner.exec(server, ["perl", "-e", SERVE], "/", {}) as serving:
        assert serving.stdout is not None
        ready = await asyncio.wait_for(serving.stdout.readline(), WAIT)
        reached = await run_in(runner, client, ["bash", "-c", REACH, "localhost", "8080"])
        outside = [
            await run_in(runner, container_id, ["bash", "-c", REACH, "1.1.1.1", "80"])
            for container_id in started.container_ids
        ]
    await runner.stop_pod(started.pod_id)

    assert ready == b"ready\n"
    assert reached == (b"hello from the pod\n", 0)
    assert [status for _, status in outside] == [1, 1]
    assert await runner.list_containers({}) == []
    with pytest.raises(ContainerRefused):
        await runner.stop_pod(started.pod_id)


async def test_prune_removes_the_unlabelled_pod_holding_labelled_containers(
    runner: PodmanRunner, test_podman: PodmanRun
) -> None:
    # The pod carries no test label, so only the containers' ``Pod`` field leads prune to it.
    spec = make_spec(test_podman)
    started = await runner.start_pod([spec, spec], {})

    await runner.prune({TEST_LABEL: test_podman.run_id})

    assert await runner.list_containers({}) == []
    with pytest.raises(ContainerRefused):
        await runner.stop_pod(started.pod_id)


TURN = f"{AGENT_HOME}/.claude/projects/turn"
"""Where :data:`WRITE_TURN` writes, through Claude's state bind of its projects."""

WRITE_TURN = ["sh", "-c", f"echo kept > {TURN}"]
"""A command writing a line through Claude's state bind of its projects."""


async def run_in_each(
    runner: PodmanRunner, container_ids: Sequence[str], command: Sequence[str]
) -> list[tuple[bytes, int | None]]:
    """What ``command`` run in each of ``container_ids``, in turn, prints, and its exit
    status."""
    return [await run_in(runner, container_id, command) for container_id in container_ids]


def find_owner(path: Path) -> tuple[int, int]:
    """The uid and gid owning ``path``."""
    status = path.stat()
    return status.st_uid, status.st_gid


async def write_turn_alone(
    runner: PodmanRunner, test_podman: PodmanRun, root: Path, agent_image: str
) -> tuple[int, int]:
    """The uid and gid owning the file a lone mapped container from ``agent_image``, its
    Claude state bound from the identity root ``root``, writes through :data:`WRITE_TURN`,
    having stopped the container."""
    binds = make_state_binds(root, CLAUDE)
    spec = make_mapped_spec(test_podman, agent_image, binds, build_claude_home_files())
    container_id = (await runner.start(spec)).container_id
    assert await run_in(runner, container_id, WRITE_TURN) == (b"", 0)
    await runner.stop(container_id)
    return find_owner(root / CLAUDE / "projects" / "turn")


@pytest.mark.podman_userns
@needs_podman_userns
async def test_a_mapped_pods_containers_read_their_home_files_and_write_through_their_binds(
    runner: PodmanRunner, test_podman: PodmanRun, scratch_dir: Path, agent_image: str
) -> None:
    lone_owner = await write_turn_alone(runner, test_podman, scratch_dir / "lone", agent_image)
    roots = [scratch_dir / "first", scratch_dir / "second"]
    home_files = build_claude_home_files()
    specs = [
        make_mapped_spec(test_podman, agent_image, make_state_binds(root, CLAUDE), home_files)
        for root in roots
    ]

    started = await runner.start_pod(specs, {})
    read = ["cat", f"{AGENT_HOME}/.claude/settings.json"]
    reads = await run_in_each(runner, started.container_ids, read)
    writes = await run_in_each(runner, started.container_ids, WRITE_TURN)
    await runner.stop_pod(started.pod_id)

    assert reads == [(b"{}\n", 0), (b"{}\n", 0)]
    assert writes == [(b"", 0), (b"", 0)]
    written = [root / CLAUDE / "projects" / "turn" for root in roots]
    assert [path.read_text() for path in written] == ["kept\n", "kept\n"]
    assert [find_owner(path) for path in written] == [lone_owner, lone_owner]
    assert await runner.list_containers({}) == []
    with pytest.raises(ContainerRefused):
        await runner.stop_pod(started.pod_id)
