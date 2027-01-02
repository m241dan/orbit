import asyncio
import base64
import signal
import subprocess
import uuid
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from orbit.agent.application.ports import ProcessReading
from orbit.agent.domain.cgroup_memory import NO_PEAKS, ProcessEnding
from orbit.agent.domain.containers import WORKSPACE_LABEL, BuildSpec, ContainerSpec
from orbit.agent.domain.memory import convert_megabytes
from orbit.agent.domain.runner_rules import IMAGE_ID_PREFIX
from orbit.agent.external.podman_runner import PodmanFailed, PodmanRunner
from orbit.agent.external.runner_client import RunnerClient
from orbit.execution import ignore_awaited
from tests.real_podman import (
    IMAGE,
    TEST_LABEL,
    ImageOwner,
    PodmanRun,
    build_env,
    label_dockerfile,
    list_owned_images,
    needs_podman,
    owning_images,
)
from tests.runner_sockets import WAIT, ask, encode, read_frames, served

pytestmark = [pytest.mark.podman, needs_podman]


async def test_a_container_started_through_the_socket_runs_a_command_and_stops(
    test_podman: PodmanRun, scratch_dir: Path, tmp_path: Path
) -> None:
    podman_runner = PodmanRunner(test_podman.podman, f"test{uuid.uuid4().hex}", [str(scratch_dir)])
    socket_path = tmp_path / "r.sock"
    labels = {TEST_LABEL: test_podman.run_id}
    start = {"request": "start", "image": IMAGE, "user": "root", "network": "none"}

    try:
        async with served(socket_path, podman_runner):
            [started] = await ask(socket_path, encode({**start, "labels": labels}))
            container_id = started["container_id"]
            reader, writer = await asyncio.open_unix_connection(str(socket_path))
            command = ["echo", "hi"]
            writer.write(
                encode(
                    {
                        "request": "exec",
                        "container_id": container_id,
                        "command": command,
                        "cwd": "/",
                        "env": {},
                    }
                )
            )
            frames = await read_frames(reader)
            writer.close()
            stopped = await ask(
                socket_path, encode({"request": "stop", "container_id": container_id})
            )
            listed = await ask(socket_path, encode({"request": "list"}))
    finally:
        await podman_runner.remove_leftovers()

    output = b"".join(base64.b64decode(f["data"]) for f in frames if f["frame"] == "stdout")
    assert (output, frames[-1]) == (b"hi\n", {"frame": "exited", "status": 0})
    assert stopped == [{"frame": "done"}]
    assert listed == [{"frame": "containers", "containers": []}]


async def test_the_runner_client_runs_commands_signals_them_and_stops_the_container(
    test_podman: PodmanRun, scratch_dir: Path, tmp_path: Path
) -> None:
    podman_runner = PodmanRunner(test_podman.podman, f"test{uuid.uuid4().hex}", [str(scratch_dir)])
    socket_path = tmp_path / "r.sock"
    client = RunnerClient(socket_path)
    spec = ContainerSpec(
        image=IMAGE,
        user="root",
        binds=(),
        env={},
        network="none",
        memory=None,
        labels={TEST_LABEL: test_podman.run_id},
    )

    try:
        async with served(socket_path, podman_runner):
            container_id = (await client.start(spec)).container_id
            replying = ["sh", "-c", "read x; echo got $x; exit 4"]
            async with client.spawn(container_id, replying, "/", {}) as process:
                assert process.stdin is not None and process.stdout is not None
                process.stdin.write(b"hi\n")
                process.stdin.close()
                line = await asyncio.wait_for(process.stdout.readline(), WAIT)
                status = await asyncio.wait_for(process.wait(), WAIT)
            sleeping = ["sh", "-c", "echo ready; exec sleep 60"]
            async with client.spawn(container_id, sleeping, "/", {}) as process:
                assert process.stdout is not None
                await asyncio.wait_for(process.stdout.readline(), WAIT)
                process.send_signal(signal.SIGTERM)
                signalled = await asyncio.wait_for(process.wait(), WAIT)
            await client.stop(container_id)
            listed = await client.list_containers({})
    finally:
        await podman_runner.remove_leftovers()

    assert (line, status) == (b"got hi\n", 4)
    assert signalled == 128 + signal.SIGTERM
    assert listed == []


ALLOCATES_PAST_ITS_LIMIT = ["dd", "if=/dev/zero", "of=/dev/null", "bs=512M", "count=1"]

KILLS_ITSELF = ["sh", "-c", "kill -KILL $$"]


async def test_a_process_past_its_containers_memory_limit_ends_killed_for_memory(
    test_podman: PodmanRun, scratch_dir: Path, tmp_path: Path
) -> None:
    podman_runner = PodmanRunner(test_podman.podman, f"test{uuid.uuid4().hex}", [str(scratch_dir)])
    socket_path = tmp_path / "r.sock"
    client = RunnerClient(socket_path)
    labels = {TEST_LABEL: test_podman.run_id}
    spec = ContainerSpec(IMAGE, "root", (), {}, "none", convert_megabytes(64), labels)
    ended: dict[str, tuple[int, ProcessEnding]] = {}

    try:
        async with served(socket_path, podman_runner):
            container_id = (await client.start(spec)).container_id
            for name, command in (("allocates", ALLOCATES_PAST_ITS_LIMIT), ("kills", KILLS_ITSELF)):
                spawn = client.spawn(
                    container_id, command, "/", {}, ProcessReading(memory_watch="watched")
                )
                async with spawn as process:
                    await asyncio.wait_for(process.communicate(), WAIT)
                    ended[name] = (await process.wait(), process.ending)
            await client.stop(container_id)
    finally:
        await podman_runner.remove_leftovers()

    assert ended == {
        "allocates": (128 + signal.SIGKILL, "killed_for_memory"),
        "kills": (128 + signal.SIGKILL, "exited"),
    }


HOLDS_200_MB = (
    "dd if=/dev/zero bs=200M count=1 status=none"
    " | { dd bs=1 count=1 status=none of=/dev/null; echo filled; exec sleep 60; }"
)

TWO_HUNDRED_MB = convert_megabytes(200)


async def test_a_turn_reports_the_anonymous_memory_its_process_holds(
    test_podman: PodmanRun, scratch_dir: Path, tmp_path: Path
) -> None:
    podman_runner = PodmanRunner(test_podman.podman, f"test{uuid.uuid4().hex}", [str(scratch_dir)])
    socket_path = tmp_path / "r.sock"
    client = RunnerClient(socket_path)
    labels = {TEST_LABEL: test_podman.run_id}
    spec = replace(
        ContainerSpec(IMAGE, "root", (), {}, "none", convert_megabytes(512), labels), kind="turn"
    )

    try:
        async with served(socket_path, podman_runner):
            container_id = (await client.start(spec)).container_id
            async with client.spawn(container_id, ["sh", "-c", HOLDS_200_MB], "/", {}) as process:
                assert process.stdout is not None
                filled = await asyncio.wait_for(process.stdout.readline(), WAIT)
                peaks = await client.read_memory_use(container_id)
            await client.stop(container_id)
            forgotten = await client.read_memory_use(container_id)
    finally:
        await podman_runner.remove_leftovers()

    assert filled == b"filled\n"
    assert abs(peaks.anon.bytes - TWO_HUNDRED_MB.bytes) <= TWO_HUNDRED_MB.bytes // 10
    assert forgotten == NO_PEAKS


BURNS_CPU = ["sh", "-c", "i=0; while [ $i -lt 300000 ]; do i=$((i + 1)); done"]


async def test_a_container_reports_the_cpu_time_its_processes_burned(
    test_podman: PodmanRun, scratch_dir: Path, tmp_path: Path
) -> None:
    podman_runner = PodmanRunner(test_podman.podman, f"test{uuid.uuid4().hex}", [str(scratch_dir)])
    socket_path = tmp_path / "r.sock"
    client = RunnerClient(socket_path)
    labels = {TEST_LABEL: test_podman.run_id}
    spec = replace(ContainerSpec(IMAGE, "root", (), {}, "none", None, labels), kind="check")

    try:
        async with served(socket_path, podman_runner):
            container_id = (await client.start(spec)).container_id
            before = await client.read_cpu_use(container_id)
            async with client.spawn(container_id, BURNS_CPU, "/", {}) as process:
                await asyncio.wait_for(process.communicate(), WAIT)
            after = await client.read_cpu_use(container_id)
            await client.stop(container_id)
    finally:
        await podman_runner.remove_leftovers()

    assert process.returncode == 0
    assert after > before >= timedelta()


TOOL = "#!/bin/sh\necho hello from the tools\n"

WHO_AND_HOME = (
    'entry=$(getent passwd 1000); home=$(echo "$entry" | cut -d: -f6);'
    ' echo "$entry"; stat -c %u:%A "$home"'
)


def write_context(
    directory: Path, dockerfile: str, owner: ImageOwner, files: dict[str, str] | None = None
) -> Path:
    directory.mkdir()
    (directory / "Dockerfile").write_text(label_dockerfile(dockerfile, owner))
    for name, text in (files or {}).items():
        (directory / name).write_text(text)
        (directory / name).chmod(0o755)
    return directory


async def run_in(client: RunnerClient, spec: ContainerSpec, image: str, script: str) -> bytes:
    """The container is removed afterwards."""
    container_id = (await client.start(replace(spec, image=image))).container_id
    try:
        async with client.spawn(container_id, ["sh", "-c", script], "/", {}) as process:
            output, _ = await asyncio.wait_for(process.communicate(), WAIT)
        return output
    finally:
        await client.stop(container_id)


async def test_builds_and_slices_give_images_with_the_tools_on_path_and_a_uid_1000_user(
    test_podman: PodmanRun, scratch_dir: Path, tmp_path: Path
) -> None:
    podman_runner = PodmanRunner(test_podman.podman, f"test{uuid.uuid4().hex}", [str(scratch_dir)])
    socket_path = tmp_path / "r.sock"
    client = RunnerClient(socket_path)
    labels = {TEST_LABEL: test_podman.run_id}
    spec = ContainerSpec(IMAGE, "root", (), {}, "none", None, labels)
    built: list[str] = []
    lines: list[str] = []

    with owning_images(test_podman) as owner:
        habitat = write_context(
            scratch_dir / "habitat", f"FROM {IMAGE}\nRUN touch /step\nRUN touch /built\n", owner
        )
        tools = write_context(
            scratch_dir / "tools",
            "FROM scratch\nCOPY hello /opt/orbit-tools/bin/hello\n",
            owner,
            {"hello": TOOL},
        )
        owned = write_context(
            scratch_dir / "owned", f"FROM {IMAGE}\nRUN useradd -m -u 1000 dev\n", owner
        )
        try:
            async with served(socket_path, podman_runner):
                for context in (habitat, tools, owned):
                    built.append(
                        await client.build(
                            BuildSpec(str(context), "Dockerfile", None, labels), lines.append
                        )
                    )
                habitat_id, tools_id, owned_id = built
                built.append(await client.add_slice(habitat_id, tools_id, labels, lines.append))
                built.append(await client.add_slice(owned_id, tools_id, labels, lines.append))
                sliced, owned_sliced = built[3:]
                has_built = await run_in(client, spec, habitat_id, "test -f /built && echo yes")
                hello = await run_in(client, spec, sliced, f"hello && {WHO_AND_HOME}")
                kept = await run_in(client, spec, owned_sliced, WHO_AND_HOME)
        finally:
            await podman_runner.remove_leftovers()

    assert lines
    assert has_built == b"yes\n"
    greeting, entry, home = hello.decode().splitlines()
    kept_entry, kept_home = kept.decode().splitlines()
    assert greeting == "hello from the tools"
    assert (entry.split(":")[:3], home[:8]) == (["orbit-agent", "x", "1000"], "1000:drw")
    assert (kept_entry.split(":")[:3], kept_home[:8]) == (["dev", "x", "1000"], "1000:drw")


def strip_ids(image_ids: frozenset[str]) -> set[str]:
    return {image_id.removeprefix(IMAGE_ID_PREFIX) for image_id in image_ids}


async def test_removing_a_slice_keeps_its_habitat_and_a_habitat_goes_with_its_slice(
    test_podman: PodmanRun, scratch_dir: Path, tmp_path: Path
) -> None:
    podman_runner = PodmanRunner(test_podman.podman, f"test{uuid.uuid4().hex}", [str(scratch_dir)])
    socket_path = tmp_path / "r.sock"
    client = RunnerClient(socket_path)
    workspace = f"w-{uuid.uuid4().hex}"
    labels = {TEST_LABEL: test_podman.run_id, WORKSPACE_LABEL: workspace}
    spec = ContainerSpec(IMAGE, "root", (), {}, "none", None, {TEST_LABEL: test_podman.run_id})
    built: list[str] = []
    lines: list[str] = []

    with owning_images(test_podman) as owner:
        habitat = write_context(
            scratch_dir / "habitat", f"FROM {IMAGE}\nRUN touch /step\nRUN touch /built\n", owner
        )

        async def build_slice(name: str) -> str:
            dockerfile = f"FROM {built[0]}\nRUN touch /{name}-step\nRUN touch /{name}\n"
            context = write_context(scratch_dir / name, dockerfile, owner)
            slice_spec = BuildSpec(str(context), "Dockerfile", None, labels)
            return await client.build(slice_spec, lines.append)

        try:
            async with served(socket_path, podman_runner):
                built.append(
                    await client.build(
                        BuildSpec(str(habitat), "Dockerfile", None, labels), lines.append
                    )
                )
                built.append(await build_slice("first"))
                slice_only = await client.remove_images(workspace, {built[0]})
                has_built = await run_in(client, spec, built[0], "test -f /built && echo yes")
                built.append(await build_slice("second"))
                both = await client.remove_images(workspace, set())
                left = await client.remove_images(workspace, set())
        finally:
            await podman_runner.remove_leftovers()

    assert strip_ids(frozenset({built[1]})) <= strip_ids(slice_only)
    assert strip_ids(frozenset({built[0]})).isdisjoint(strip_ids(slice_only))
    assert has_built == b"yes\n"
    assert strip_ids(frozenset({built[0], built[2]})) <= strip_ids(both)
    assert left == frozenset()


def has_image(run: PodmanRun, image: str) -> bool:
    exists = subprocess.run(
        [*run.podman, "image", "exists", image],
        env=build_env(run.home),
        capture_output=True,
        timeout=60,
    )
    return exists.returncode == 0


async def test_the_steps_a_build_failing_midway_left_go_when_its_owner_ends(
    test_podman: PodmanRun, scratch_dir: Path
) -> None:
    runner = PodmanRunner(test_podman.podman, f"test{uuid.uuid4().hex}", [str(scratch_dir)])
    dockerfile = f"FROM {IMAGE}\nRUN touch /one\nRUN touch /two\nRUN exit 3\n"
    labels = {TEST_LABEL: test_podman.run_id}
    with owning_images(test_podman) as owner:
        context = write_context(scratch_dir / "failing", dockerfile, owner)
        with pytest.raises(PodmanFailed):
            await runner.build(BuildSpec(str(context), "Dockerfile", None, labels), ignore_awaited)
        left_by_the_build = list_owned_images(test_podman, owner)

    assert len(left_by_the_build) == 3
    assert list_owned_images(test_podman, owner) == []
    assert has_image(test_podman, IMAGE)


async def test_a_built_image_its_steps_and_a_container_on_it_go_when_its_owner_ends(
    test_podman: PodmanRun, scratch_dir: Path
) -> None:
    runner = PodmanRunner(test_podman.podman, f"test{uuid.uuid4().hex}", [str(scratch_dir)])
    dockerfile = f"FROM {IMAGE}\nRUN touch /one\nRUN touch /two\n"
    labels = {TEST_LABEL: test_podman.run_id}
    try:
        with owning_images(test_podman) as owner:
            context = write_context(scratch_dir / "passing", dockerfile, owner)
            spec = BuildSpec(str(context), "Dockerfile", None, labels)
            image = await runner.build(spec, ignore_awaited)
            built = list_owned_images(test_podman, owner)
            await runner.start(ContainerSpec(image, "root", (), {}, "none", None, labels))
    finally:
        await runner.remove_leftovers()

    assert len(built) == 4
    assert not has_image(test_podman, image)
    assert list_owned_images(test_podman, owner) == []
    assert has_image(test_podman, IMAGE)
