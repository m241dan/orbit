"""The Podman adapter, against the stand-in ``podman`` of ``tests/fake_podman.py``."""

import asyncio
import json
import os
import signal
import sys
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.application.ports import ContainerInfo
from orbit.agent.domain.containers import RUNNER_LABEL, BindMount, ContainerSpec
from orbit.agent.domain.runner_rules import (
    FORWARDED_SIGNALS,
    RECORD_PID,
    ExecRefused,
    build_exec_arguments,
    build_run_arguments,
    build_signal_arguments,
    check_exec,
)
from orbit.agent.external import podman_runner
from orbit.agent.external.podman_runner import ContainerRefused, PodmanFailed, PodmanRunner
from tests.waiting import eventually

FAKE_PODMAN = Path(__file__).parent / "fake_podman.py"

RUNNER_ID = "test-runner"

OWN = {"Id": "own", "Image": "debian", "Labels": {RUNNER_LABEL: RUNNER_ID}, "State": "running"}
"""A container ``ps`` lists carrying the runner's label."""


def make_runner(
    tmp_path: Path, scenario: dict[str, Any], roots: tuple[Path, ...] = ()
) -> tuple[PodmanRunner, Path]:
    """A runner whose Podman is the stand-in answering ``scenario``, binding from ``roots``,
    and the scenario's path."""
    scenario_path = tmp_path / "scenario.json"
    scenario_path.write_text(json.dumps(scenario))
    podman = (sys.executable, str(FAKE_PODMAN), str(scenario_path))
    return PodmanRunner(podman, RUNNER_ID, [str(root) for root in roots]), scenario_path


def calls(scenario_path: Path) -> list[dict[str, Any]]:
    """The calls the stand-in recorded, oldest first; none when it never ran."""
    path = Path(f"{scenario_path}.calls")
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines()]


def listing(*containers: dict[str, Any]) -> dict[str, Any]:
    """The answer of a ``ps`` listing ``containers``."""
    return {"stdout": json.dumps(list(containers))}


def make_spec(*binds: BindMount) -> ContainerSpec:
    """A spec for a debian container with ``binds``."""
    return ContainerSpec(
        image="debian",
        user="root",
        binds=binds,
        env={"A": "1"},
        network="open",
        memory_mb=None,
        cpus=None,
        labels={"orbit.test": "x"},
    )


async def test_start_runs_podman_with_the_specs_arguments_and_returns_the_printed_id(
    tmp_path: Path,
) -> None:
    root = tmp_path / "root"
    (root / "work").mkdir(parents=True)
    runner, scenario = make_runner(tmp_path, {"run": {"stdout": "abc123\n"}}, (root,))
    spec = make_spec(BindMount(str(root / "work"), "/work", "writable"))

    container_id = await runner.start(spec)

    assert container_id == "abc123"
    assert [call["argv"] for call in calls(scenario)] == [
        list(
            build_run_arguments(
                spec, RUNNER_ID, {str(root / "work"): str((root / "work").resolve())}
            )
        )
    ]


async def test_a_bind_outside_the_roots_is_refused_without_calling_podman(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    runner, scenario = make_runner(tmp_path, {}, (root,))

    with pytest.raises(ContainerRefused) as refused:
        await runner.start(make_spec(BindMount(str(tmp_path), "/work", "writable")))

    assert "outside the runner's roots" in refused.value.reason
    assert calls(scenario) == []


async def test_a_symlink_under_a_root_pointing_outside_it_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (tmp_path / "outside").mkdir()
    (root / "link").symlink_to(tmp_path / "outside")
    runner, scenario = make_runner(tmp_path, {}, (root,))

    with pytest.raises(ContainerRefused, match="outside the runner's roots"):
        await runner.start(make_spec(BindMount(str(root / "link"), "/work", "read-only")))

    assert calls(scenario) == []


async def test_a_symlink_inside_a_root_is_mounted_from_its_real_path(tmp_path: Path) -> None:
    root = tmp_path / "root"
    (root / "real").mkdir(parents=True)
    (root / "link").symlink_to(root / "real")
    runner, scenario = make_runner(tmp_path, {"run": {"stdout": "abc123\n"}}, (root,))

    await runner.start(make_spec(BindMount(str(root / "link"), "/work", "writable")))

    [call] = calls(scenario)
    assert f"type=bind,src={(root / 'real').resolve()},dst=/work" in call["argv"]


async def test_podman_failing_raises_with_its_message(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {"run": {"stderr": "Error: no such image\n", "exit": 125}})

    with pytest.raises(PodmanFailed, match="exited with 125: Error: no such image"):
        await runner.start(make_spec())


async def test_podman_printing_no_id_fails(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {"run": {"stdout": "\n"}})

    with pytest.raises(PodmanFailed, match="no container id"):
        await runner.start(make_spec())


async def test_a_podman_that_cant_start_fails(tmp_path: Path) -> None:
    runner = PodmanRunner((str(tmp_path / "no-podman"),), RUNNER_ID, ())

    with pytest.raises(PodmanFailed, match="no such program"):
        await runner.start(make_spec())


async def test_podman_never_gets_the_user_namespace_or_container_host_of_orbits_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PODMAN_USERNS", "keep-id")
    monkeypatch.setenv("CONTAINER_HOST", "unix:///elsewhere.sock")
    runner, scenario = make_runner(tmp_path, {"run": {"stdout": "abc\n"}, "ps": listing(OWN)})

    await runner.start(make_spec())
    async with runner.exec("own", ["true"], "/", {}) as process:
        await process.communicate()

    assert [call["env"] for call in calls(scenario)] == [{}, {}, {}, {}]


async def test_exec_runs_the_command_with_the_exec_arguments_relaying_stdin_and_status(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN), "exec": {"exit": 3}})

    async with runner.exec("own", ["cat"], "/work", {"B": "2"}) as process:
        output, _ = await process.communicate(b"hi")

    assert (output, process.returncode) == (b"hi", 3)
    argv = calls(scenario)[1]["argv"]
    pid_file = argv[argv.index(RECORD_PID) + 1]
    assert pid_file.startswith("/tmp/orbit-exec-")
    command = ("sh", "-c", RECORD_PID, pid_file, "cat")
    assert argv == list(build_exec_arguments("own", command, "/work", {"B": "2"}))


@pytest.mark.parametrize("caught", FORWARDED_SIGNALS, ids=lambda caught: caught.name)
async def test_a_forwarded_signal_sent_to_the_process_is_delivered_in_the_container(
    tmp_path: Path, caught: signal.Signals
) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN), "exec": {"hang": True}})

    async with runner.exec("own", ["sleep", "60"], "/", {}) as process:
        await eventually(lambda: len(calls(scenario)) == 2)
        process.send_signal(caught)
        await eventually(lambda: len(calls(scenario)) == 3)

    argv = calls(scenario)[1]["argv"]
    pid_file = argv[argv.index(RECORD_PID) + 1]
    delivery = calls(scenario)[2]["argv"]
    assert delivery == list(build_signal_arguments("own", caught, pid_file))


def read_caught_signals(pid: int) -> set[int]:
    """The numbers of the signals process ``pid`` catches, from its ``SigCgt`` mask."""
    status = Path(f"/proc/{pid}/status").read_text()
    [mask] = [line.split()[1] for line in status.splitlines() if line.startswith("SigCgt:")]
    return {number for number in range(1, 65) if int(mask, 16) >> (number - 1) & 1}


@pytest.mark.skipif(not Path("/proc/self/status").exists(), reason="reads /proc")
async def test_the_relay_catches_exactly_the_forwarded_signals(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN), "exec": {"hang": True}})

    async with runner.exec("own", ["sleep", "60"], "/", {}) as process:
        # The relay starts the client only once its handlers are in place.
        await eventually(lambda: len(calls(scenario)) == 2)
        caught = read_caught_signals(process.pid)

    assert caught == {int(forwarded) for forwarded in FORWARDED_SIGNALS}


async def test_leaving_exec_with_the_command_running_kills_it_in_the_container(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN), "exec": {"hang": True}})

    async with runner.exec("own", ["sleep", "60"], "/", {}) as process:
        await eventually(lambda: len(calls(scenario)) == 2)

    assert process.returncode is not None
    argv = calls(scenario)[1]["argv"]
    pid_file = argv[argv.index(RECORD_PID) + 1]
    kill = calls(scenario)[-1]["argv"]
    assert kill == list(build_signal_arguments("own", signal.SIGKILL, pid_file))


def group_running(group: int) -> bool:
    """Whether process group ``group`` still has a process."""
    try:
        os.killpg(group, 0)
    except ProcessLookupError:
        return False
    return True


async def test_leaving_exec_after_killing_the_relay_kills_the_command_and_the_client(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN), "exec": {"hang": True}})

    async with runner.exec("own", ["sleep", "60"], "/", {}) as process:
        await eventually(lambda: len(calls(scenario)) == 2)
        process.kill()
        await asyncio.wait_for(process.wait(), 10)
        assert group_running(process.pid)

    argv = calls(scenario)[1]["argv"]
    pid_file = argv[argv.index(RECORD_PID) + 1]
    kill = calls(scenario)[2]["argv"]
    assert kill == list(build_signal_arguments("own", signal.SIGKILL, pid_file))
    # The orphaned client is reaped by its new parent, which can lag the kill.
    await eventually(lambda: not group_running(process.pid))


def is_process_live(pid: int) -> bool:
    """Whether process ``pid`` still runs."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


async def test_leaving_exec_before_the_pid_is_recorded_kills_the_command_once_the_relay_stopped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(podman_runner, "PID_DIRECTORY", str(tmp_path))
    scenario = {"ps": listing(OWN), "exec": {"local": True, "delay": 0.5}}
    runner, scenario_path = make_runner(tmp_path, scenario)
    # Ignoring SIGTERM, the command outlives every signal the relay forwards: only the kill ends it.
    command = ["sh", "-c", "trap '' TERM; exec sleep 60"]

    async with runner.exec("own", command, "/", {}) as process:
        await eventually(lambda: len(calls(scenario_path)) == 2)

    _, exec_call, *_, kill_call = calls(scenario_path)
    pid_file = exec_call["argv"][exec_call["argv"].index(RECORD_PID) + 1]
    assert kill_call["argv"] == list(build_signal_arguments("own", signal.SIGKILL, pid_file))
    assert process.pid == exec_call["group"]
    assert process.pid not in kill_call["live_groups"]
    pid = int(Path(pid_file).read_text())
    # The killed command is reaped by its new parent, which can lag the kill.
    await eventually(lambda: not is_process_live(pid))


async def test_leaving_exec_after_the_command_finished_leaves_no_relay_group(
    tmp_path: Path,
) -> None:
    runner, _ = make_runner(tmp_path, {"ps": listing(OWN)})

    async with runner.exec("own", ["true"], "/", {}) as process:
        await asyncio.wait_for(process.communicate(), 10)

    assert process.returncode == 0
    assert not group_running(process.pid)


async def test_a_failed_kill_on_leaving_exec_is_let_be(tmp_path: Path) -> None:
    scenario = {"ps": listing(OWN), "exec": {"hang": True, "exit": 125}}
    runner, scenario_path = make_runner(tmp_path, scenario)

    async with runner.exec("own", ["sleep", "60"], "/", {}) as process:
        await eventually(lambda: len(calls(scenario_path)) == 2)

    assert process.returncode is not None


async def test_exec_and_stop_refuse_a_container_without_the_runners_label(tmp_path: Path) -> None:
    other = {**OWN, "Id": "other", "Labels": {RUNNER_LABEL: "another"}}
    runner, scenario = make_runner(tmp_path, {"ps": listing(other)})

    with pytest.raises(ContainerRefused, match="isn't one of runner 'test-runner''s containers"):
        async with runner.exec("other", ["true"], "/", {}):
            pass  # pragma: no cover
    with pytest.raises(ContainerRefused):
        await runner.stop("other")

    assert [call["argv"][0] for call in calls(scenario)] == ["ps", "ps"]


@pytest.mark.parametrize(
    ("command", "cwd"),
    [([], "/"), (["true"], "work"), (["true"], "/work/../etc")],
)
async def test_exec_refuses_what_the_exec_rules_refuse_without_calling_podman(
    tmp_path: Path, command: list[str], cwd: str
) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN)})
    check = check_exec(command, cwd, {})
    assert isinstance(check, ExecRefused)

    with pytest.raises(ContainerRefused) as refused:
        async with runner.exec("own", command, cwd, {}):
            pass  # pragma: no cover

    assert refused.value.reason == check.reason
    assert calls(scenario) == []


async def test_stop_removes_the_runners_container(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN)})

    await runner.stop("own")

    assert calls(scenario)[-1]["argv"] == ["rm", "--force", "own"]


async def test_list_containers_filters_by_the_runners_label_and_the_given_ones(
    tmp_path: Path,
) -> None:
    tagged = {**OWN, "Labels": {RUNNER_LABEL: RUNNER_ID, "kind": "turn"}}
    unlabelled = {"Id": "bare", "Image": "debian", "Labels": None, "State": "exited"}
    runner, scenario = make_runner(tmp_path, {"ps": listing(tagged, OWN, unlabelled)})

    infos = await runner.list_containers({"kind": "turn"})

    assert infos == [
        ContainerInfo("own", "debian", {RUNNER_LABEL: RUNNER_ID, "kind": "turn"}, "running")
    ]
    assert calls(scenario)[0]["argv"] == [
        "ps",
        "--all",
        "--format",
        "json",
        "--filter",
        "label=kind=turn",
        "--filter",
        f"label={RUNNER_LABEL}={RUNNER_ID}",
    ]


async def test_list_containers_refuses_another_runners_label_without_calling_podman(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN)})

    with pytest.raises(ContainerRefused, match=f"the label '{RUNNER_LABEL}' is the runner's own"):
        await runner.list_containers({RUNNER_LABEL: "other"})

    assert calls(scenario) == []


async def test_ps_printing_what_isnt_a_list_of_containers_fails(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {"ps": {"stdout": '{"Id": "x"}'}})

    with pytest.raises(PodmanFailed, match="isn't its list of containers"):
        await runner.list_containers({})


async def test_remove_leftovers_removes_exactly_the_containers_with_the_runners_label(
    tmp_path: Path,
) -> None:
    second = {**OWN, "Id": "second", "State": "exited"}
    other = {**OWN, "Id": "other", "Labels": {RUNNER_LABEL: "another"}}
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN, other, second)})

    await runner.remove_leftovers()

    assert calls(scenario)[-1]["argv"] == ["rm", "--force", "own", "second"]


async def test_prune_with_nothing_to_remove_removes_nothing(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN)})

    await runner.prune({"kind": "turn"})

    assert [call["argv"][0] for call in calls(scenario)] == ["ps"]


async def test_exec_relays_stderr(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {"ps": listing(OWN), "exec": {"stderr": "warning\n"}})

    async with runner.exec("own", ["true"], "/", {}) as process:
        _, errors = await asyncio.wait_for(process.communicate(), 10)

    assert errors == b"warning\n"
