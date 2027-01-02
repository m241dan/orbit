import asyncio
import signal
import subprocess
import uuid
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from orbit.agent.application.background_place import MachinePlace
from orbit.agent.application.container_memory import UNLIMITED
from orbit.agent.application.container_steps import ContainerSite, StepImages
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.pod_commands import (
    CommandSite,
    CommandsRun,
    PodCommands,
    hold_command_memory,
)
from orbit.agent.application.ports import RoundRequest
from orbit.agent.application.run_mounts import RunPlace
from orbit.agent.application.run_site import RunSite
from orbit.agent.domain.command_endings import (
    MAX_COMMAND_OUTPUT_BYTES,
    CommandExited,
    CommandTimedOut,
    OutputFile,
)
from orbit.agent.domain.containers import (
    UNNAMED_ORBIT,
    BindMount,
    BuildSpec,
    ContainerSpec,
    MountMode,
)
from orbit.agent.domain.habitats import detect_habitat
from orbit.agent.domain.memory import convert_megabytes
from orbit.agent.domain.mounts import (
    AGENT_HOME,
    AGENT_IDENTITY,
    KEPT_TARGET,
    Handed,
    MountPaths,
    RunKey,
    SpecCopy,
    choose_mounts,
    choose_turn_binds,
    find_conversation_keeping,
    find_conversation_root,
    find_state_layout,
    place_mounts,
)
from orbit.agent.domain.runtimes import CLAUDE, KIRO
from orbit.agent.domain.verification import VerificationStep
from orbit.agent.external.checks import build_step_runner
from orbit.agent.external.claude_cli import build_claude_home_files
from orbit.agent.external.container_spawner import ContainerSpawner
from orbit.agent.external.git_checkouts import GitCheckouts
from orbit.agent.external.git_mirror import GitMirror
from orbit.agent.external.identity_homes import IdentityHomes
from orbit.agent.external.kiro_agents import build_kiro_home_files
from orbit.agent.external.podman_runner import ContainerRefused, PodmanRunner
from orbit.execution import ignore_awaited, ignore_change
from orbit.execution.sleeping import sleep_for
from orbit.protocol import CODER
from tests.agent_fakes import ROLES, START, FakeTree
from tests.git_repo import commit_file, git, init_repo
from tests.podman_rigs import BUILD_WAIT, GIT_IMAGE, Rig, podman, runner_for
from tests.real_podman import (
    BUILD_LABEL,
    CRASHED_RUN_AGE,
    IMAGE,
    TEST_LABEL,
    UNUSED_VOLUMES,
    ImageOwner,
    PodmanRun,
    build_env,
    choose_left_volumes,
    label_dockerfile,
    list_volumes,
    needs_podman,
    needs_podman_userns,
    owning_images,
    prune_crashed_runs,
    remove_containers,
    remove_owned_images,
)
from tests.waiting import eventually, eventually_awaited, never_awaited

pytestmark = [pytest.mark.podman, needs_podman]

WAIT = 20
"""Seconds a command run in a test container has, at most, to finish."""

LIST_COMMANDS = "for p in /proc/[0-9]*; do tr '\\0' ' ' < $p/cmdline; echo; done"

COMMAND_WAIT = timedelta(seconds=WAIT)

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


def write_agent_dockerfile(scratch_dir: Path, owner: ImageOwner) -> Path:
    context = scratch_dir / "agent-image"
    context.mkdir()
    dockerfile = f"FROM {IMAGE}\nRUN useradd --create-home --uid 1000 orbit-agent\n"
    (context / "Dockerfile").write_text(label_dockerfile(dockerfile, owner))
    return context


@pytest.fixture
async def agent_image(
    runner: PodmanRunner, test_podman: PodmanRun, scratch_dir: Path
) -> AsyncIterator[str]:
    """The image is removed when the test ends, with the containers started from it."""
    with owning_images(test_podman) as owner:
        context = write_agent_dockerfile(scratch_dir, owner)
        spec = BuildSpec(str(context), "Dockerfile", None, {TEST_LABEL: test_podman.run_id})
        yield await runner.build(spec, ignore_awaited)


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
    return choose_turn_binds((), str(root), runtime, str(conversations))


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


SPEC_SCRIPT = "spec/bug-regression/test_parse.sh"


def place_coder_with_spec(scratch: Path) -> tuple[tuple[BindMount, ...], Path, Path]:
    """The binds Orbit chooses for a coder carrying a proof, its checkout and its spec copy made
    under ``scratch`` as Orbit makes them, the checkout's folder empty."""
    checkout, copy, mirror = scratch / "coder", scratch / "spec-copy-1", scratch / "mirror.git"
    for directory in (checkout / "spec", copy / "bug-regression", mirror):
        directory.mkdir(parents=True)
    (copy / "bug-regression" / "test_parse.sh").write_text("echo ran\n")
    spec = SpecCopy(CODER, "spec", {SPEC_SCRIPT: "echo ran\n"}, "excluded")
    mounts = choose_mounts("worktree", "abc", "ws1", "other-run", Handed(spec=spec))
    paths = MountPaths((str(checkout),), str(mirror), None, None, None, str(copy))
    return place_mounts(mounts, paths).binds, checkout, copy


def list_files(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): path.read_text() for path in root.rglob("*") if path.is_file()
    }


@pytest.mark.podman_userns
@needs_podman_userns
async def test_a_mapped_coder_reads_and_runs_orbits_spec_copy_and_cant_change_it(
    runner: PodmanRunner, test_podman: PodmanRun, scratch_dir: Path, agent_image: str
) -> None:
    binds, checkout, copy = place_coder_with_spec(scratch_dir)
    spec = make_mapped_spec(test_podman, agent_image, binds, {})
    container_id = (await runner.start(spec)).container_id
    folder = f"{checkout}/spec"
    script = f"{checkout}/{SPEC_SCRIPT}"

    read = await run_in(runner, container_id, ["cat", script])
    ran = await run_in(runner, container_id, ["sh", script])
    changes = [
        await run_in(runner, container_id, ["sh", "-c", command])
        for command in (
            f"echo changed > {folder}/new.txt",
            f"echo changed > {script}",
            f"rm -f {script}",
            f"mv {folder} {checkout}/moved",
            f"rm -rf {folder}",
        )
    ]
    beside = await run_in(runner, container_id, ["sh", "-c", f"echo kept > {checkout}/a.txt"])

    assert read == (b"echo ran\n", 0)
    assert ran == (b"ran\n", 0)
    assert all(status not in (0, None) for _, status in changes)
    assert beside[1] == 0
    assert list_files(copy) == {"bug-regression/test_parse.sh": "echo ran\n"}
    assert (checkout / "spec").is_dir()
    assert not (checkout / "moved").exists()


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


VOLUME_MOUNTS = '{{range .Mounts}}{{if eq .Type "volume"}}{{.Name}} {{end}}{{end}}'
"""The ``podman inspect`` template printing the names of the volumes mounted into a container."""


def make_volume_spec(run: PodmanRun) -> ContainerSpec:
    """A spec of the git image, which declares ``VOLUME /git``, so each container started from it
    gets an anonymous volume."""
    return replace(make_spec(run), image=GIT_IMAGE)


def find_volume_mounts(run: PodmanRun, container_id: str) -> list[str]:
    inspected = subprocess.run(
        [*run.podman, "inspect", "--format", VOLUME_MOUNTS, container_id],
        env=build_env(run.home),
        capture_output=True,
        check=True,
        timeout=60,
    )
    return inspected.stdout.decode().split()


def find_present(run: PodmanRun, names: Sequence[str]) -> list[str]:
    volumes = list_volumes(run.podman, run.home)
    return sorted(name for name in names if name in volumes)


SLEEPING_GIT = ("--entrypoint", "sleep", GIT_IMAGE, "infinity")


def start_volume_container(run: PodmanRun, label: str, *options: str) -> str:
    started = subprocess.run(
        [*run.podman, "run", "--detach", "--label", label, *options, *SLEEPING_GIT],
        env=build_env(run.home),
        capture_output=True,
        check=True,
        timeout=BUILD_WAIT,
    )
    return started.stdout.decode().strip()


async def test_stopping_a_container_removes_the_anonymous_volume_its_image_declares(
    runner: PodmanRunner, test_podman: PodmanRun
) -> None:
    container_id = (await runner.start(make_volume_spec(test_podman))).container_id
    volumes = find_volume_mounts(test_podman, container_id)

    await runner.stop(container_id)

    assert len(volumes) == 1
    assert find_present(test_podman, volumes) == []


async def test_stopping_a_pod_removes_the_anonymous_volumes_of_its_containers(
    runner: PodmanRunner, test_podman: PodmanRun
) -> None:
    spec = make_volume_spec(test_podman)
    started = await runner.start_pod([spec, spec], {})
    volumes = [
        volume
        for container_id in started.container_ids
        for volume in find_volume_mounts(test_podman, container_id)
    ]

    await runner.stop_pod(started.pod_id)

    assert len(volumes) == 2
    assert find_present(test_podman, volumes) == []


def test_removing_a_container_keeps_the_named_volume_mounted_into_it(
    test_podman: PodmanRun,
) -> None:
    label = f"{TEST_LABEL}={test_podman.run_id}"
    named = f"orbit-test-{uuid.uuid4().hex}"
    podman(test_podman, "volume", "create", "--label", label, named)
    try:
        container_id = start_volume_container(test_podman, label, "--volume", f"{named}:/kept")
        volumes = find_volume_mounts(test_podman, container_id)

        remove_containers(test_podman, [container_id])

        assert len(volumes) == 2
        assert find_present(test_podman, volumes) == [named]
    finally:
        podman(test_podman, "volume", "rm", "--force", named)


def remove_volume_container(run: PodmanRun, container_id: str, volumes: Sequence[str]) -> None:
    remove_containers(run, [container_id])
    present = find_present(run, volumes)
    if present:
        podman(run, "volume", "rm", "--force", *present)


def test_a_crashed_runs_container_is_pruned_with_its_anonymous_volume(
    test_podman: PodmanRun,
) -> None:
    crashed = f"{TEST_LABEL}=crashed-{uuid.uuid4().hex}"
    container_id = start_volume_container(test_podman, crashed)
    volumes = find_volume_mounts(test_podman, container_id)
    try:
        now = datetime.now(UTC) + CRASHED_RUN_AGE + timedelta(minutes=1)

        prune_crashed_runs(test_podman, now, crashed)

        assert len(volumes) == 1
        assert find_present(test_podman, volumes) == []
    finally:
        remove_volume_container(test_podman, container_id, volumes)


def test_an_owned_images_container_is_removed_with_its_anonymous_volume(
    test_podman: PodmanRun,
) -> None:
    owner = ImageOwner(test_podman.run_id, uuid.uuid4().hex)
    labels = ("--label", f"{BUILD_LABEL}={owner.build_id}")
    container_id = start_volume_container(test_podman, f"{TEST_LABEL}={owner.run_id}", *labels)
    volumes = find_volume_mounts(test_podman, container_id)
    try:
        remove_owned_images(test_podman, owner)

        assert len(volumes) == 1
        assert find_present(test_podman, volumes) == []
    finally:
        remove_volume_container(test_podman, container_id, volumes)


def test_the_session_check_finds_the_volume_a_removal_without_volumes_leaves(
    test_podman: PodmanRun,
) -> None:
    before = list_volumes(test_podman.podman, test_podman.home)
    container_id = start_volume_container(test_podman, f"{TEST_LABEL}={test_podman.run_id}")
    volumes = find_volume_mounts(test_podman, container_id)
    podman(test_podman, "rm", "--force", container_id)
    try:
        unused = list_volumes(test_podman.podman, test_podman.home, UNUSED_VOLUMES)

        assert len(volumes) == 1
        assert set(volumes) <= set(choose_left_volumes(before, unused))
    finally:
        podman(test_podman, "volume", "rm", "--force", *volumes)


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


@dataclass(frozen=True)
class RoleSite:
    runner: PodmanRunner
    run: PodmanRun
    image: str
    scratch: Path


@pytest.fixture
def role_site(
    runner: PodmanRunner, test_podman: PodmanRun, agent_image: str, scratch_dir: Path
) -> RoleSite:
    (scratch_dir / "state").mkdir()
    (scratch_dir / "own-home").mkdir()
    return RoleSite(runner, test_podman, agent_image, scratch_dir)


@dataclass(frozen=True)
class RoleTurn:
    role: str
    runtime: str
    workspace_id: str
    run_id: str = "agent-1"

    @property
    def run(self) -> RunKey:
        return RunKey(UNNAMED_ORBIT, self.workspace_id, self.run_id)


async def prepare_role_binds(scratch: Path, turn: RoleTurn) -> tuple[BindMount, ...]:
    homes = IdentityHomes(scratch / "state", scratch / "own-home")
    root = await homes.prepare(AGENT_IDENTITY, turn.runtime)
    folder = await prepare_conversation(homes, turn)
    return choose_turn_binds((), root, turn.runtime, folder)


async def prepare_conversation(homes: IdentityHomes, turn: RoleTurn) -> str:
    if find_conversation_keeping(ROLES[turn.role]) == "run":
        return await homes.prepare_run_conversation(AGENT_IDENTITY, turn.runtime, turn.run)
    return await homes.prepare_conversations(
        AGENT_IDENTITY, turn.runtime, turn.workspace_id, turn.role
    )


def build_home_files(runtime: str) -> Mapping[str, str]:
    if runtime == CLAUDE:
        return build_claude_home_files()
    return build_kiro_home_files("orbit-test", {"tools": []})


async def run_turn(site: RoleSite, turn: RoleTurn, script: str) -> tuple[bytes, int | None]:
    binds = await prepare_role_binds(site.scratch, turn)
    spec = make_mapped_spec(site.run, site.image, binds, build_home_files(turn.runtime))
    container_id = (await site.runner.start(spec)).container_id
    try:
        return await run_in(site.runner, container_id, ["sh", "-c", script])
    finally:
        await site.runner.stop(container_id)


def find_conversation_folders(runtime: str) -> tuple[str, ...]:
    return tuple(f"{AGENT_HOME}/{path.target}" for path in find_state_layout(runtime).conversations)


WORKSPACE_A = "ws-a"

WORKSPACE_B = "ws-b"

PLANNED = "planners-turn"

SEARCH = f"find / \\( -path /proc -o -path /sys \\) -prune -o -name {PLANNED} -print 2>/dev/null"

KEPT_RUNTIMES = pytest.mark.parametrize("runtime", [CLAUDE, KIRO])


def list_folders(runtime: str) -> str:
    return "; ".join(f"ls -A {folder} 2>/dev/null" for folder in find_conversation_folders(runtime))


async def write_planners_turn(site: RoleSite, runtime: str) -> tuple[str, ...]:
    planned = tuple(f"{folder}/{PLANNED}" for folder in find_conversation_folders(runtime))
    turn = RoleTurn("planner", runtime, WORKSPACE_A)
    script = " && ".join(f"echo planned > {path}" for path in planned)
    assert await run_turn(site, turn, script) == (b"", 0)
    return planned


def split_reads(output: str, count: int) -> tuple[list[str], list[str]]:
    lines = output.splitlines()
    return lines[:count], lines[count:]


async def search_turn(site: RoleSite, turn: RoleTurn) -> bytes:
    output, _ = await run_turn(site, turn, f"{SEARCH}; {list_folders(turn.runtime)}")
    return output


@pytest.mark.podman_userns
@needs_podman_userns
@KEPT_RUNTIMES
async def test_a_planners_kept_conversation_is_found_only_by_its_next_container_in_its_workspace(
    role_site: RoleSite, runtime: str
) -> None:
    planned = await write_planners_turn(role_site, runtime)

    next_turn = RoleTurn("planner", runtime, WORKSPACE_A)
    found, _ = await run_turn(role_site, next_turn, f"cat {' '.join(planned)}; {SEARCH}")
    read, searched = split_reads(found.decode(), len(planned))
    others = [
        RoleTurn("coder", runtime, WORKSPACE_A),
        RoleTurn("experimenter", runtime, WORKSPACE_A),
        RoleTurn("planner", runtime, WORKSPACE_B),
    ]
    missed = [await search_turn(role_site, turn) for turn in others]

    assert read == ["planned"] * len(planned)
    assert sorted(searched) == sorted(planned)
    assert missed == [b"", b"", b""]


@pytest.mark.podman_userns
@needs_podman_userns
@KEPT_RUNTIMES
async def test_a_task_runs_conversation_is_found_by_its_next_container_and_by_no_other_run(
    role_site: RoleSite, runtime: str
) -> None:
    folders = find_conversation_folders(runtime)
    turn = RoleTurn("coder", runtime, WORKSPACE_A)
    script = " && ".join(f"echo said > {folder}/turn" for folder in folders)

    written = await run_turn(role_site, turn, script)
    kept, _ = await run_turn(role_site, turn, list_folders(runtime))
    other, _ = await run_turn(role_site, replace(turn, run_id="agent-2"), list_folders(runtime))
    homes = IdentityHomes(role_site.scratch / "state", role_site.scratch / "own-home")
    await homes.remove_run_conversation(AGENT_IDENTITY, turn.run)

    assert written == (b"", 0)
    assert kept == b"turn\n" * len(folders)
    assert other == b""
    homes_root = role_site.scratch / "state" / "homes" / AGENT_IDENTITY
    runs = homes_root / "runs" / UNNAMED_ORBIT / WORKSPACE_A
    assert sorted(path.name for path in runs.iterdir()) == ["agent-2"]


async def wait_forever(_length: timedelta) -> None:
    await asyncio.Event().wait()


@pytest.mark.timeout(BUILD_WAIT)
async def test_a_background_round_cancelled_midway_leaves_no_container_and_keeps_its_files(
    test_podman: PodmanRun, scratch_dir: Path
) -> None:
    repository = init_repo(scratch_dir / "repo")
    commit_file(repository, "a.txt", "one\n", "Add a")
    state = scratch_dir / "state"
    mirror = GitMirror(state, "w1", str(repository))
    checkouts = GitCheckouts(state, lambda _: mirror)
    kept = Path(await checkouts.keep_directory("w1", "kept-soak"))
    tree = FakeTree()
    tree.base = git(repository, "rev-parse", "HEAD")
    soak = VerificationStep("Soak", ("sh", "-c", f"echo kept > {KEPT_TARGET}/found; sleep 600"))
    request = RoundRequest("w1", "soak", (soak,), timedelta(minutes=30))

    async with runner_for(test_podman, scratch_dir) as rig:
        detected = detect_habitat("w1", None, ("Dockerfile",), None)
        record = replace(detected, state="proven", slice_digest=rig.digest)
        site = ContainerSite(
            RunSite(rig.client, addresses=RunAddresses()),
            "w1",
            str(mirror.path),
            lambda: record,
            checkouts,
        )
        place = MachinePlace(
            tree,
            build_step_runner(ContainerSpawner(rig.client)),
            StepImages(site),
            lambda: UNLIMITED,
            None,
            lambda: START,
            wait_forever,
            lambda run_step: run_step,
        )
        running = asyncio.create_task(place.run(request, ignore_change))
        await eventually(lambda: (kept / "found").exists() or running.done(), timeout=60)
        assert not running.done(), running.result()
        running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running
        left = await rig.runner.list_containers({})

    assert left == []
    assert (kept / "found").read_text() == "kept\n"


def read_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class CommandRig:
    commands: PodCommands
    checkout: Path
    tmp: Path
    rig: Rig


@asynccontextmanager
async def commands_in(run: PodmanRun, scratch: Path) -> AsyncIterator[CommandRig]:
    """A run's commands over a coder's writable checkout of a one-file repository, in containers
    from an image holding git; the commands are closed when the block ends."""
    repository = init_repo(scratch / "repo")
    commit_file(repository, "a.txt", "one\n", "Add a")
    state = scratch / "state"
    mirror = GitMirror(state, "w1", str(repository))
    await mirror.sync()
    checkouts = GitCheckouts(state, lambda _: mirror)
    checkout = await checkouts.make("w1", git(repository, "rev-parse", "HEAD"), "coder-1")
    async with runner_for(run, scratch) as rig:
        detected = detect_habitat("w1", None, ("Dockerfile",), None)
        record = replace(detected, state="proven", slice_digest=rig.digest)
        site = ContainerSite(
            RunSite(rig.client, addresses=RunAddresses()),
            "w1",
            str(mirror.path),
            lambda: record,
            checkouts,
        )
        images = StepImages(site)
        place = RunPlace(checkout, checkout, (BindMount(checkout, checkout, "writable"),))
        command_site = CommandSite(
            images,
            build_step_runner(ContainerSpawner(rig.client)),
            ignore_awaited,
            read_now,
            sleep_for,
        )
        hold = hold_command_memory(UNLIMITED, "w1", "session-1", None)
        commands = PodCommands(
            command_site,
            CommandsRun("agent-1", place, images.choose_check_image(place.binds), hold),
        )
        tmp = state / "checkouts" / "w1" / "command-tmp-agent-1"
        try:
            yield CommandRig(commands, Path(checkout), tmp, rig)
        finally:
            await commands.close()


@pytest.mark.timeout(BUILD_WAIT)
async def test_a_command_sees_an_edit_made_just_before_it_and_its_changes_reach_the_checkout(
    test_podman: PodmanRun, scratch_dir: Path
) -> None:
    async with commands_in(test_podman, scratch_dir) as commanded:
        (commanded.checkout / "a.txt").write_text("edited\n")

        run = await commanded.commands.run("cat a.txt && echo made > b.txt", COMMAND_WAIT)

        assert run.ending == CommandExited(0, "edited\n")
        assert (commanded.checkout / "b.txt").read_text() == "made\n"


@pytest.mark.timeout(BUILD_WAIT)
async def test_a_file_a_command_leaves_in_tmp_is_there_for_the_next_command(
    test_podman: PodmanRun, scratch_dir: Path
) -> None:
    async with commands_in(test_podman, scratch_dir) as commanded:
        await commanded.commands.run("echo kept > /tmp/note", COMMAND_WAIT)

        run = await commanded.commands.run("cat /tmp/note; stat -c %a /tmp", COMMAND_WAIT)

        assert run.ending == CommandExited(0, "kept\n1777\n")
        assert (commanded.tmp / "orbit-output-2.txt").read_text() == "kept\n1777\n"
    assert not commanded.tmp.exists()


@pytest.mark.timeout(BUILD_WAIT)
async def test_a_commands_big_output_stays_whole_in_its_file_and_comes_back_cut(
    test_podman: PodmanRun, scratch_dir: Path
) -> None:
    async with commands_in(test_podman, scratch_dir) as commanded:
        run = await commanded.commands.run(
            "echo START; yes x | head -c 3000000; echo END >&2", COMMAND_WAIT
        )

        assert isinstance(run.ending, CommandExited)
        assert run.ending.output.startswith("START\nx\nx\n")
        assert run.ending.output.endswith("x\nEND\n")
        assert len(run.ending.output.encode()) < MAX_COMMAND_OUTPUT_BYTES + 100
        whole = (commanded.tmp / "orbit-output-1.txt").read_bytes()
        assert len(whole) == len("START\n") + 3000000 + len("END\n")
        assert run.output_file == OutputFile("/tmp/orbit-output-1.txt", len(whole))


@pytest.mark.timeout(BUILD_WAIT)
async def test_a_silent_failing_command_leaves_an_empty_output_file(
    test_podman: PodmanRun, scratch_dir: Path
) -> None:
    async with commands_in(test_podman, scratch_dir) as commanded:
        run = await commanded.commands.run("grep -q nothing a.txt", COMMAND_WAIT)

        assert run.ending == CommandExited(1, "")
        assert (commanded.tmp / "orbit-output-1.txt").read_bytes() == b""


@pytest.mark.timeout(BUILD_WAIT)
async def test_a_timed_out_command_leaves_what_it_printed_so_far_in_its_file(
    test_podman: PodmanRun, scratch_dir: Path
) -> None:
    async with commands_in(test_podman, scratch_dir) as commanded:
        run = await commanded.commands.run("echo started; sleep 600", timedelta(seconds=3))

        assert run.ending == CommandTimedOut("started\n")
        assert (commanded.tmp / "orbit-output-1.txt").read_text() == "started\n"


@pytest.mark.timeout(BUILD_WAIT)
async def test_a_background_process_a_command_started_is_gone_with_its_container(
    test_podman: PodmanRun, scratch_dir: Path
) -> None:
    async with commands_in(test_podman, scratch_dir) as commanded:
        run = await commanded.commands.run("sleep 600 > /dev/null 2>&1 & echo $!", COMMAND_WAIT)

        assert isinstance(run.ending, CommandExited)
        assert run.ending.status == 0
        assert await commanded.rig.runner.list_containers({}) == []


@pytest.mark.timeout(BUILD_WAIT)
async def test_a_commands_container_mounts_no_login(
    test_podman: PodmanRun, scratch_dir: Path
) -> None:
    async with commands_in(test_podman, scratch_dir) as commanded:
        run = await commanded.commands.run("cat /proc/self/mountinfo", COMMAND_WAIT)

    assert isinstance(run.ending, CommandExited)
    mounts = run.ending.output
    assert f" {commanded.checkout} " in mounts
    assert " /tmp " in mounts
    assert ".credentials.json" not in mounts
    assert "kiro" not in mounts
    assert AGENT_HOME not in mounts
