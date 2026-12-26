import asyncio
import signal
import uuid
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import replace
from pathlib import Path

import pytest

from orbit.agent.domain.containers import BindMount, BuildSpec, ContainerSpec, MountMode
from orbit.agent.domain.memory import convert_megabytes
from orbit.agent.domain.mounts import (
    choose_conversation_binds,
    choose_state_binds,
    find_conversation_root,
    find_state_layout,
)
from orbit.agent.domain.runtimes import CLAUDE, KIRO
from orbit.agent.external.claude_cli import build_claude_home_files
from orbit.agent.external.kiro_agents import build_kiro_home_files
from orbit.agent.external.podman_runner import ContainerRefused, PodmanRunner
from orbit.execution import ignore_awaited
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

STARTUP = 5
"""Seconds, longer than any lag in starting a command, that a command left before it started is
watched for, to see it never starts."""


def make_spec(run: PodmanRun, binds: Sequence[BindMount] = ()) -> ContainerSpec:
    return ContainerSpec(
        image=IMAGE,
        user="root",
        binds=tuple(binds),
        env={},
        network="none",
        memory=None,
        labels={TEST_LABEL: run.run_id},
    )


def bind(source: Path, mode: MountMode) -> BindMount:
    return BindMount(str(source), "/work", mode)


@pytest.fixture
def runner_id() -> str:
    return f"test{uuid.uuid4().hex}"


@pytest.fixture
async def runner(
    test_podman: PodmanRun, scratch_dir: Path, runner_id: str
) -> AsyncIterator[PodmanRunner]:
    """The runner's containers are removed when the test ends."""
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
    output, _ = await run_in(runner, container_id, ["sh", "-c", LIST_COMMANDS])
    return output


async def sleep_listed(runner: PodmanRunner, container_id: str) -> bool:
    return b"sleep 60" in await list_commands(runner, container_id)


async def sleep_gone(runner: PodmanRunner, container_id: str) -> bool:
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


FIND_TMP_MOUNT = "grep ' /tmp ' /proc/mounts"

RUN_FROM_TMP = "printf '#!/bin/sh\\necho ran\\n' > /tmp/s && chmod +x /tmp/s && /tmp/s"

FILL_TMP = "dd if=/dev/zero of=/tmp/fill bs=1M count=32"


async def test_a_checks_in_memory_tmp_is_a_tmpfs_of_its_size_that_runs_scripts(
    runner: PodmanRunner, test_podman: PodmanRun
) -> None:
    spec = replace(make_spec(test_podman), kind="check", tmp_size=convert_megabytes(16))
    container_id = (await runner.start(spec)).container_id

    mount, status = await run_in(runner, container_id, ["sh", "-c", FIND_TMP_MOUNT])
    _, target, kind, options, *_ = mount.decode().split()
    assert (status, target, kind) == (0, "/tmp", "tmpfs")
    assert {"rw", "nosuid", "nodev", "size=16384k"} <= set(options.split(","))
    assert "noexec" not in options.split(",")
    assert await run_in(runner, container_id, ["stat", "-c", "%a", "/tmp"]) == (b"1777\n", 0)
    assert await run_in(runner, container_id, ["sh", "-c", RUN_FROM_TMP]) == (b"ran\n", 0)
    filled, fill_status = await run_in(runner, container_id, ["sh", "-c", f"{FILL_TMP} 2>&1"])
    assert fill_status != 0
    assert b"No space left on device" in filled


AGENT_HOME = "/home/orbit-agent"


@pytest.fixture
async def agent_image(
    runner: PodmanRunner, test_podman: PodmanRun, scratch_dir: Path
) -> AsyncIterator[str]:
    """The image is removed when the test ends."""
    context = scratch_dir / "agent-image"
    context.mkdir()
    (context / "Dockerfile").write_text(
        f"FROM {IMAGE}\nRUN useradd --create-home --uid 1000 orbit-agent\n"
    )
    spec = BuildSpec(str(context), "Dockerfile", None, {TEST_LABEL: test_podman.run_id})
    image_id = await runner.build(spec, ignore_awaited)
    try:
        yield image_id
    finally:
        remove_images(test_podman, [image_id])


CONVERSING = ("ws1", "planner")


def find_conversations(root: Path, runtime: str) -> Path:
    return Path(find_conversation_root(str(root), *CONVERSING, runtime))


def make_state_binds(root: Path, runtime: str) -> tuple[BindMount, ...]:
    """Make every source the planner's binds bind from, as ``IdentityHomes.prepare`` and
    ``IdentityHomes.prepare_conversations`` do."""
    layout = find_state_layout(runtime)
    state = root / runtime
    state.mkdir(parents=True)
    for directory in layout.directories:
        (state / directory).mkdir(parents=True)
    for placeholder in layout.placeholders:
        (state / placeholder).touch()
    conversations = find_conversations(root, runtime)
    for path in layout.conversations:
        (conversations / path.source).mkdir(parents=True)
    return (
        *choose_state_binds(str(root), runtime, AGENT_HOME),
        *choose_conversation_binds(str(conversations), runtime, AGENT_HOME),
    )


def make_mapped_spec(
    run: PodmanRun, image: str, binds: Sequence[BindMount], home_files: Mapping[str, str]
) -> ContainerSpec:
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
    conversations = find_conversations(scratch_dir / "identity", CLAUDE)
    assert (conversations / "projects" / "turn").read_text() == "kept\n"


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
"""A Perl server, as the debian image has no other, which prints ``ready`` once it listens."""

REACH = 'exec 3<>"/dev/tcp/$0/$1" && cat <&3'


async def test_a_pods_containers_reach_each_other_on_localhost_and_nothing_outside(
    runner: PodmanRunner, test_podman: PodmanRun
) -> None:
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
    spec = make_spec(test_podman)
    started = await runner.start_pod([spec, spec], {})

    await runner.prune({TEST_LABEL: test_podman.run_id})

    assert await runner.list_containers({}) == []
    with pytest.raises(ContainerRefused):
        await runner.stop_pod(started.pod_id)


TURN = f"{AGENT_HOME}/.claude/projects/turn"

WRITE_TURN = ["sh", "-c", f"echo kept > {TURN}"]


async def run_in_each(
    runner: PodmanRunner, container_ids: Sequence[str], command: Sequence[str]
) -> list[tuple[bytes, int | None]]:
    return [await run_in(runner, container_id, command) for container_id in container_ids]


def find_owner(path: Path) -> tuple[int, int]:
    status = path.stat()
    return status.st_uid, status.st_gid


async def write_turn_alone(
    runner: PodmanRunner, test_podman: PodmanRun, root: Path, agent_image: str
) -> tuple[int, int]:
    binds = make_state_binds(root, CLAUDE)
    spec = make_mapped_spec(test_podman, agent_image, binds, build_claude_home_files())
    container_id = (await runner.start(spec)).container_id
    assert await run_in(runner, container_id, WRITE_TURN) == (b"", 0)
    await runner.stop(container_id)
    return find_owner(find_conversations(root, CLAUDE) / "projects" / "turn")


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
    written = [find_conversations(root, CLAUDE) / "projects" / "turn" for root in roots]
    assert [path.read_text() for path in written] == ["kept\n", "kept\n"]
    assert [find_owner(path) for path in written] == [lone_owner, lone_owner]
    assert await runner.list_containers({}) == []
    with pytest.raises(ContainerRefused):
        await runner.stop_pod(started.pod_id)
