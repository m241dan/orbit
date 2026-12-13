"""The runner's server against a real test Podman, through its socket; these run only when
asked for, as ``tests/real_podman.py`` says."""

import asyncio
import base64
import uuid
from pathlib import Path

import pytest

from orbit.agent.external.podman_runner import PodmanRunner
from tests.real_podman import IMAGE, TEST_LABEL, PodmanRun, needs_podman
from tests.runner_sockets import ask, encode, read_frames, served

pytestmark = [pytest.mark.podman, needs_podman]


async def test_a_container_started_through_the_socket_runs_a_command_and_stops(
    test_podman: PodmanRun, scratch_dir: Path, tmp_path: Path
) -> None:
    podman_runner = PodmanRunner(test_podman.podman, f"test-{uuid.uuid4().hex}", [str(scratch_dir)])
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
