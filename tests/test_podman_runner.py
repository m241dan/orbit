import asyncio
import json
import re
import signal
import subprocess
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.application.ports import ContainerInfo, StartedContainer, StartedPod
from orbit.agent.domain.cgroup_memory import ProcessEnding
from orbit.agent.domain.containers import (
    RUNNER_LABEL,
    WORKSPACE_LABEL,
    BindMount,
    BuildSpec,
    ContainerSpec,
    RunNetwork,
)
from orbit.agent.domain.runner_checks import RunnerRefused
from orbit.agent.domain.runner_rules import (
    BUILD_ATTEMPTS,
    BUILD_RETRY_WAIT,
    FAILURE_LINES,
    FORWARDED_SIGNALS,
    MAX_HOME_FILES_BYTES,
    RECORD_PID,
    ContainerStart,
    ListAccepted,
    OwnedKind,
    Parents,
    PodMemberStart,
    PodStart,
    RemovableImage,
    StartPlace,
    build_build_arguments,
    build_exec_arguments,
    build_home_file_arguments,
    build_image_list_arguments,
    build_image_remove_arguments,
    build_memory_events_arguments,
    build_own_arguments,
    build_owner_arguments,
    build_processes_arguments,
    build_remove_arguments,
    build_signal_arguments,
    build_slice_dockerfile,
    build_start_arguments,
    check_exec,
    word_build_retry,
)
from orbit.agent.external import podman_runner
from orbit.agent.external.podman_runner import (
    ContainerRefused,
    OutputStream,
    PodmanFailed,
    PodmanRunner,
    RunnerSettings,
)
from orbit.tracing import AttributeKey, SpanEventName, use_span
from tests.fake_podman import is_group_live
from tests.habitat_fakes import EventSpan
from tests.podman_calls import fake_podman_command, read_records, write_scenario
from tests.process_checks import wait_until_gone
from tests.waiting import eventually

RUNNER_ID = "testrunner"

OWN = {"Id": "own", "Image": "debian", "Labels": {RUNNER_LABEL: RUNNER_ID}, "State": "running"}


class Waits:
    def __init__(self) -> None:
        self.waited: list[timedelta] = []

    async def wait(self, duration: timedelta) -> None:
        self.waited.append(duration)


def make_runner(
    tmp_path: Path,
    scenario: dict[str, Any],
    roots: tuple[Path, ...] = (),
    owner_id: int = 0,
    waits: Waits | None = None,
) -> tuple[PodmanRunner, Path]:
    scenario_path = write_scenario(tmp_path, scenario)
    return PodmanRunner(
        fake_podman_command(scenario_path),
        RUNNER_ID,
        [str(root) for root in roots],
        RunnerSettings(owner_id),
        (waits or Waits()).wait,
    ), scenario_path


def listing(*containers: dict[str, Any]) -> dict[str, Any]:
    return {"stdout": json.dumps(list(containers))}


def make_spec(*binds: BindMount) -> ContainerSpec:
    return ContainerSpec(
        image="debian",
        user="root",
        binds=binds,
        env={"A": "1"},
        network="none",
        memory=None,
        labels={"orbit.test": "x"},
    )


async def test_start_runs_podman_with_the_specs_arguments_and_returns_the_printed_id(
    tmp_path: Path,
) -> None:
    root = tmp_path / "root"
    (root / "work").mkdir(parents=True)
    runner, scenario = make_runner(tmp_path, {"run": {"stdout": "abc123\n"}}, (root,))
    spec = make_spec(BindMount(str(root / "work"), "/work", "writable"))

    container_id = (await runner.start(spec)).container_id

    assert container_id == "abc123"
    assert [call["argv"] for call in read_records(scenario)] == [
        list(
            build_start_arguments(
                ContainerStart(spec, {str(root / "work"): str((root / "work").resolve())}),
                StartPlace(RUNNER_ID, 0),
            )
        )
    ]


async def test_a_mapped_start_runs_with_the_maps_to_the_runners_owner(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"run": {"stdout": "abc123\n"}}, owner_id=1001)
    spec = replace(make_spec(), identity="mapped")

    await runner.start(spec)

    assert [call["argv"] for call in read_records(scenario)] == [
        list(build_start_arguments(ContainerStart(spec, {}), StartPlace(RUNNER_ID, 1001)))
    ]
    assert "1000:1001:1" in read_records(scenario)[0]["argv"]


def stdins(scenario_path: Path) -> list[dict[str, Any]]:
    path = Path(f"{scenario_path}.stdin")
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines()]


async def test_start_writes_the_home_files_into_the_started_container(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"run": {"stdout": "abc123\n"}})
    spec = replace(make_spec(), home_files={".claude/settings.json": "{}"})

    assert await runner.start(spec) == StartedContainer("abc123")

    assert [call["argv"][0] for call in read_records(scenario)] == ["run", "exec"]
    assert stdins(scenario) == [
        {
            "argv": list(build_home_file_arguments("abc123", ".claude/settings.json")),
            "stdin": "{}",
        }
    ]


async def test_a_mapped_start_gives_the_bind_parents_to_its_user_before_the_home_files(
    tmp_path: Path,
) -> None:
    root = tmp_path / "root"
    (root / "projects").mkdir(parents=True)
    runner, scenario = make_runner(tmp_path, {"run": {"stdout": "abc123\n"}}, (root,))
    bind = BindMount(str(root / "projects"), "/home/a/.claude/projects", "writable")
    spec = replace(make_spec(bind), identity="mapped", home_files={".claude/settings.json": "{}"})
    owner_arguments = build_owner_arguments("abc123", spec)
    assert owner_arguments is not None

    assert await runner.start(spec) == StartedContainer("abc123")

    assert [call["argv"] for call in read_records(scenario)][1:] == [
        list(owner_arguments),
        list(build_home_file_arguments("abc123", ".claude/settings.json")),
    ]


async def test_bind_parents_that_cant_be_given_fail_the_start_having_removed_the_container(
    tmp_path: Path,
) -> None:
    root = tmp_path / "root"
    (root / "projects").mkdir(parents=True)
    scenario_answers = {
        "run": {"stdout": "abc123\n"},
        "exec": {"stderr": "chown: denied\n", "exit": 1},
    }
    runner, scenario = make_runner(tmp_path, scenario_answers, (root,))
    bind = BindMount(str(root / "projects"), "/home/a/.claude/projects", "writable")

    with pytest.raises(PodmanFailed, match="podman exec exited with 1: chown: denied"):
        await runner.start(replace(make_spec(bind), identity="mapped"))

    assert [call["argv"][0] for call in read_records(scenario)] == ["run", "exec", "rm"]


@pytest.mark.parametrize("path", ["../x", "/etc/x"])
async def test_a_home_file_leaving_the_home_is_refused_without_calling_podman(
    tmp_path: Path, path: str
) -> None:
    runner, scenario = make_runner(tmp_path, {"run": {"stdout": "abc123\n"}})

    with pytest.raises(ContainerRefused, match="the home file"):
        await runner.start(replace(make_spec(), home_files={path: ""}))

    assert read_records(scenario) == []


async def test_home_files_over_the_limit_are_refused_without_calling_podman(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, {"run": {"stdout": "abc123\n"}})
    spec = replace(make_spec(), home_files={"big": "x" * (MAX_HOME_FILES_BYTES + 1)})

    with pytest.raises(ContainerRefused, match="more than"):
        await runner.start(spec)

    assert read_records(scenario) == []


@pytest.mark.parametrize("removal", [{}, {"exit": 1}])
async def test_a_home_file_that_cant_be_written_fails_having_removed_the_container(
    tmp_path: Path, removal: dict[str, Any]
) -> None:
    scenario_answers = {
        "run": {"stdout": "abc123\n"},
        "exec": {"stderr": "sh: can't create\n", "exit": 2},
        "rm": removal,
    }
    runner, scenario = make_runner(tmp_path, scenario_answers)

    with pytest.raises(PodmanFailed, match="podman exec exited with 2: sh: can't create"):
        await runner.start(replace(make_spec(), home_files={"a": "b"}))

    assert read_records(scenario)[-1]["argv"] == list(
        build_remove_arguments(OwnedKind.CONTAINER, ("abc123",))
    )


async def test_a_bind_outside_the_roots_is_refused_without_calling_podman(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    runner, scenario = make_runner(tmp_path, {}, (root,))

    with pytest.raises(ContainerRefused) as refused:
        await runner.start(make_spec(BindMount(str(tmp_path), "/work", "writable")))

    assert "outside the runner's roots" in refused.value.reason
    assert read_records(scenario) == []


async def test_a_symlink_under_a_root_pointing_outside_it_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (tmp_path / "outside").mkdir()
    (root / "link").symlink_to(tmp_path / "outside")
    runner, scenario = make_runner(tmp_path, {}, (root,))

    with pytest.raises(ContainerRefused, match="outside the runner's roots"):
        await runner.start(make_spec(BindMount(str(root / "link"), "/work", "read-only")))

    assert read_records(scenario) == []


async def test_a_symlink_inside_a_root_is_mounted_from_its_real_path(tmp_path: Path) -> None:
    root = tmp_path / "root"
    (root / "real").mkdir(parents=True)
    (root / "link").symlink_to(root / "real")
    runner, scenario = make_runner(tmp_path, {"run": {"stdout": "abc123\n"}}, (root,))

    await runner.start(make_spec(BindMount(str(root / "link"), "/work", "writable")))

    [call] = read_records(scenario)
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

    assert [call["env"] for call in read_records(scenario)] == [{}, {}, {}, {}]


async def test_given_an_auth_file_every_podman_call_reads_its_registry_logins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("REGISTRY_AUTH_FILE", raising=False)
    context = make_context(tmp_path / "root")
    answers = {"run": {"stdout": "abc\n"}, "ps": listing(OWN), "build": {"iid": "sha256:a\n"}}
    scenario = write_scenario(tmp_path, answers)
    podman = fake_podman_command(scenario)
    settings = RunnerSettings(auth_file="/run/orbit-auth/auth.json")
    runner = PodmanRunner(podman, RUNNER_ID, [str(tmp_path / "root")], settings)

    await runner.start(make_spec())
    async with runner.exec("own", ["true"], "/", {}) as process:
        await process.communicate()
    await runner.build(BuildSpec(str(context), "Dockerfile", None, {}), Output().take)

    assert {call["env"].get("REGISTRY_AUTH_FILE") for call in read_records(scenario)} == {
        "/run/orbit-auth/auth.json"
    }


async def test_exec_runs_the_command_with_the_exec_arguments_relaying_stdin_and_status(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN), "exec": {"exit": 3}})

    async with runner.exec("own", ["cat"], "/work", {"B": "2"}) as process:
        output, _ = await process.communicate(b"hi")

    assert (output, process.returncode) == (b"hi", 3)
    argv = read_records(scenario)[1]["argv"]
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
        await eventually(lambda: len(read_records(scenario)) == 2)
        process.send_signal(caught)
        await eventually(lambda: len(read_records(scenario)) == 3)

    argv = read_records(scenario)[1]["argv"]
    pid_file = argv[argv.index(RECORD_PID) + 1]
    delivery = read_records(scenario)[2]["argv"]
    assert delivery == list(build_signal_arguments("own", caught, pid_file))


def read_caught_signals(pid: int) -> set[int]:
    status = Path(f"/proc/{pid}/status").read_text()
    [mask] = [line.split()[1] for line in status.splitlines() if line.startswith("SigCgt:")]
    return {number for number in range(1, 65) if int(mask, 16) >> (number - 1) & 1}


@pytest.mark.skipif(not Path("/proc/self/status").exists(), reason="reads /proc")
async def test_the_relay_catches_exactly_the_forwarded_signals(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN), "exec": {"hang": True}})

    async with runner.exec("own", ["sleep", "60"], "/", {}) as process:
        await eventually(lambda: len(read_records(scenario)) == 2)
        caught = read_caught_signals(process.pid)

    assert caught == {int(forwarded) for forwarded in FORWARDED_SIGNALS}


async def test_leaving_exec_with_the_command_running_kills_it_in_the_container(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN), "exec": {"hang": True}})

    async with runner.exec("own", ["sleep", "60"], "/", {}) as process:
        await eventually(lambda: len(read_records(scenario)) == 2)

    assert process.returncode is not None
    argv = read_records(scenario)[1]["argv"]
    pid_file = argv[argv.index(RECORD_PID) + 1]
    kill = read_records(scenario)[-1]["argv"]
    assert kill == list(build_signal_arguments("own", signal.SIGKILL, pid_file))


async def test_leaving_exec_after_killing_the_relay_kills_the_command_and_the_client(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN), "exec": {"hang": True}})

    async with runner.exec("own", ["sleep", "60"], "/", {}) as process:
        await eventually(lambda: len(read_records(scenario)) == 2)
        process.kill()
        await asyncio.wait_for(process.wait(), 10)
        assert is_group_live(process.pid)

    argv = read_records(scenario)[1]["argv"]
    pid_file = argv[argv.index(RECORD_PID) + 1]
    kill = read_records(scenario)[2]["argv"]
    assert kill == list(build_signal_arguments("own", signal.SIGKILL, pid_file))
    await eventually(lambda: not is_group_live(process.pid))


async def test_leaving_exec_before_the_pid_is_recorded_kills_the_command_once_the_relay_stopped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(podman_runner, "PID_DIRECTORY", str(tmp_path))
    scenario = {"ps": listing(OWN), "exec": {"local": True, "delay": 0.5}}
    runner, scenario_path = make_runner(tmp_path, scenario)
    command = ["sh", "-c", "trap '' TERM; exec sleep 60"]

    async with runner.exec("own", command, "/", {}) as process:
        await eventually(lambda: len(read_records(scenario_path)) == 2)

    _, exec_call, *_, kill_call = read_records(scenario_path)
    pid_file = exec_call["argv"][exec_call["argv"].index(RECORD_PID) + 1]
    assert kill_call["argv"] == list(build_signal_arguments("own", signal.SIGKILL, pid_file))
    assert process.pid == exec_call["group"]
    assert process.pid not in kill_call["live_groups"]
    pid = int(Path(pid_file).read_text())
    await wait_until_gone(pid)


async def test_leaving_exec_after_the_command_finished_leaves_no_relay_group(
    tmp_path: Path,
) -> None:
    runner, _ = make_runner(tmp_path, {"ps": listing(OWN)})

    async with runner.exec("own", ["true"], "/", {}) as process:
        await asyncio.wait_for(process.communicate(), 10)

    assert process.returncode == 0
    assert not is_group_live(process.pid)


async def test_a_failed_kill_on_leaving_exec_is_let_be(tmp_path: Path) -> None:
    scenario = {"ps": listing(OWN), "exec": {"hang": True, "exit": 125}}
    runner, scenario_path = make_runner(tmp_path, scenario)

    async with runner.exec("own", ["sleep", "60"], "/", {}) as process:
        await eventually(lambda: len(read_records(scenario_path)) == 2)

    assert process.returncode is not None


def memory_events(oom_kill: int) -> dict[str, Any]:
    return {"stdout": f"low 0\nhigh 0\nmax 4\noom 1\noom_kill {oom_kill}\n"}


async def watch_ending(runner: PodmanRunner) -> tuple[int | None, ProcessEnding]:
    async with runner.watch_exec("own", ["true"], "/", {}) as watched:
        await asyncio.wait_for(watched.process.communicate(), 10)
        return watched.process.returncode, await watched.read_ending()


async def test_a_watched_exec_whose_oom_kill_count_rose_was_killed_for_memory(
    tmp_path: Path,
) -> None:
    exec_answers = [memory_events(0), {"exit": 137}, memory_events(1)]
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN), "exec": exec_answers})

    ended = await watch_ending(runner)

    assert ended == (137, "killed_for_memory")
    calls = [call["argv"] for call in read_records(scenario)]
    reads = list(build_memory_events_arguments("own"))
    assert (calls[1], calls[3]) == (reads, reads)
    assert calls[2][:2] == ["exec", "--interactive"]


async def test_a_watched_exec_whose_oom_kill_count_held_exited(tmp_path: Path) -> None:
    exec_answers = [memory_events(2), {"exit": 137}, memory_events(2)]
    runner, _ = make_runner(tmp_path, {"ps": listing(OWN), "exec": exec_answers})

    assert await watch_ending(runner) == (137, "exited")


async def test_an_unread_memory_events_file_counts_as_exited_and_is_recorded(
    tmp_path: Path,
) -> None:
    unread = {"stderr": "no such file", "exit": 1}
    exec_answers = [memory_events(0), {"exit": 137}, unread]
    runner, _ = make_runner(tmp_path, {"ps": listing(OWN), "exec": exec_answers})

    with use_span(EventSpan("runner")) as span:
        ended = await watch_ending(runner)

    assert ended == (137, "exited")
    [(name, attributes)] = span.events
    assert name == SpanEventName.MEMORY_EVENTS_UNREAD
    assert "no such file" in str(attributes[AttributeKey.ERROR_MESSAGE])


async def test_a_memory_events_file_unread_at_the_start_isnt_read_at_the_end(
    tmp_path: Path,
) -> None:
    exec_answers = [{"stderr": "no such file", "exit": 1}, {"exit": 137}, memory_events(1)]
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN), "exec": exec_answers})

    with use_span(EventSpan("runner")) as span:
        ended = await watch_ending(runner)

    assert ended == (137, "exited")
    assert [name for name, _ in span.events] == [SpanEventName.MEMORY_EVENTS_UNREAD]
    reads = list(build_memory_events_arguments("own"))
    assert [call["argv"] for call in read_records(scenario)].count(reads) == 1


async def test_a_watched_exec_refuses_a_container_without_the_runners_label(
    tmp_path: Path,
) -> None:
    other = {**OWN, "Id": "other", "Labels": {RUNNER_LABEL: "another"}}
    runner, scenario = make_runner(tmp_path, {"ps": listing(other)})

    with pytest.raises(ContainerRefused, match="isn't one of runner 'testrunner''s containers"):
        async with runner.watch_exec("other", ["true"], "/", {}):
            pass  # pragma: no cover

    assert [call["argv"][0] for call in read_records(scenario)] == ["ps"]


async def test_exec_and_stop_refuse_a_container_without_the_runners_label(tmp_path: Path) -> None:
    other = {**OWN, "Id": "other", "Labels": {RUNNER_LABEL: "another"}}
    runner, scenario = make_runner(tmp_path, {"ps": listing(other)})

    with pytest.raises(ContainerRefused, match="isn't one of runner 'testrunner''s containers"):
        async with runner.exec("other", ["true"], "/", {}):
            pass  # pragma: no cover
    with pytest.raises(ContainerRefused):
        await runner.stop("other")

    assert [call["argv"][0] for call in read_records(scenario)] == ["ps", "ps"]


async def test_the_ownership_check_lists_only_the_asked_container_of_the_runners(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN)})

    await runner.stop("own")

    assert read_records(scenario)[0]["argv"] == list(
        build_own_arguments(OwnedKind.CONTAINER, "own", RUNNER_ID)
    )


async def test_a_container_whose_id_only_begins_with_the_asked_one_is_refused(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN)})

    with pytest.raises(ContainerRefused, match="isn't one of runner 'testrunner''s containers"):
        async with runner.exec("ow", ["true"], "/", {}):
            pass  # pragma: no cover
    with pytest.raises(ContainerRefused):
        await runner.stop("ow")
    with pytest.raises(ContainerRefused):
        await runner.list_processes("ow")

    assert [call["argv"][0] for call in read_records(scenario)] == ["ps", "ps", "ps"]


@pytest.mark.parametrize(
    ("command", "cwd"),
    [([], "/"), (["true"], "work"), (["true"], "/work/../etc")],
)
async def test_exec_refuses_what_the_exec_rules_refuse_without_calling_podman(
    tmp_path: Path, command: list[str], cwd: str
) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN)})
    check = check_exec(command, cwd, {})
    assert isinstance(check, RunnerRefused)

    with pytest.raises(ContainerRefused) as refused:
        async with runner.exec("own", command, cwd, {}):
            pass  # pragma: no cover

    assert refused.value.reason == check.reason
    assert read_records(scenario) == []


async def test_stop_removes_the_runners_container(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN)})

    await runner.stop("own")

    assert read_records(scenario)[-1]["argv"] == ["rm", "--force", "--volumes", "own"]


STATS = (
    "1\n"
    "1 (catatonit) S 0 1 1 0 -1 4194560 0 0 0 0 0 0 0 0 20 0 1 0 500 1000 200\n"
    "/catatonit -P\n"
    "9\n"
    "9 (sleep) S 1 1 1 0 -1 4194560 0 0 0 0 0 0 0 0 20 0 1 0 900 1000 200\n"
    "sleep 300\n"
)


async def test_processes_of_the_runners_container_are_parsed_from_its_stats(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN), "exec": {"stdout": STATS}})

    processes = await runner.list_processes("own")

    assert {(process.pid, process.start_ticks, process.command) for process in processes} == {
        (1, 500, "/catatonit -P"),
        (9, 900, "sleep 300"),
    }
    assert read_records(scenario)[-1]["argv"] == list(build_processes_arguments("own"))


async def test_a_command_line_cut_through_a_multibyte_character_ends_in_a_replacement(
    tmp_path: Path,
) -> None:
    cut = "9\n9 (sleep) S 1 1 1 0 -1 4194560 0 0 0 0 0 0 0 0 20 0 1 0 900 1000 200\nsleep caf"
    answer = {"stdout": STATS[: STATS.index("9\n")], "stdout_hex": (cut.encode() + b"\xc3\n").hex()}
    runner, _ = make_runner(tmp_path, {"ps": listing(OWN), "exec": answer})

    processes = await runner.list_processes("own")

    assert {(process.pid, process.command) for process in processes} == {
        (1, "/catatonit -P"),
        (9, "sleep caf\ufffd"),
    }


async def test_processes_printing_what_isnt_a_listing_of_processes_fails(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {"ps": listing(OWN), "exec": {"stdout": "oops\n\n\n"}})

    with pytest.raises(PodmanFailed, match="line 1 of the process listing isn't a process id"):
        await runner.list_processes("own")


async def test_processes_of_a_stopped_container_fails_with_podmans_message(
    tmp_path: Path,
) -> None:
    scenario = {"ps": listing(OWN), "exec": {"stderr": "container is not running", "exit": 125}}
    runner, _ = make_runner(tmp_path, scenario)

    with pytest.raises(PodmanFailed, match="container is not running"):
        await runner.list_processes("own")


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
    assert read_records(scenario)[0]["argv"] == [
        "ps",
        "--all",
        "--format",
        "json",
        "--filter",
        "label=kind=turn",
        "--filter",
        f"label={RUNNER_LABEL}={RUNNER_ID}",
    ]


@pytest.mark.parametrize(
    "call",
    [
        lambda runner, labels: runner.list_containers(labels),
        lambda runner, labels: runner.prune(labels),
    ],
)
async def test_listing_refuses_for_the_first_bad_label_without_calling_podman(
    tmp_path: Path, call: Callable[[PodmanRunner, dict[str, str]], Awaitable[object]]
) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN)})

    with pytest.raises(ContainerRefused) as refused:
        await call(runner, {"": "x", RUNNER_LABEL: "other"})

    assert str(refused.value) == "the label name '' is empty or holds '='"
    assert read_records(scenario) == []


@pytest.mark.parametrize(
    ("command", "message", "call"),
    [
        (
            "ps",
            "podman ps printed what isn't its list of containers: ",
            lambda runner: runner.list_containers({}),
        ),
        (
            "ps",
            "podman ps printed what isn't its list of containers: ",
            lambda runner: runner.stop("c1"),
        ),
        (
            "pod ps",
            "podman pod ps printed what isn't its list of pods: ",
            lambda runner: runner.stop_pod("pod1"),
        ),
        (
            "images",
            "podman images printed what isn't its list of images: ",
            lambda runner: runner.remove_images("w1", []),
        ),
    ],
)
async def test_a_malformed_listing_fails_naming_the_command_and_what_it_lists(
    tmp_path: Path,
    command: str,
    message: str,
    call: Callable[[PodmanRunner], Awaitable[object]],
) -> None:
    runner, _ = make_runner(tmp_path, {command: {"stdout": "[{"}})

    with pytest.raises(PodmanFailed, match=f"^{re.escape(message)}"):
        await call(runner)


async def test_remove_leftovers_removes_exactly_the_containers_with_the_runners_label(
    tmp_path: Path,
) -> None:
    second = {**OWN, "Id": "second", "State": "exited"}
    other = {**OWN, "Id": "other", "Labels": {RUNNER_LABEL: "another"}}
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN, other, second)})

    await runner.remove_leftovers()

    assert read_records(scenario)[-1]["argv"] == ["rm", "--force", "--volumes", "own", "second"]


async def test_prune_with_nothing_to_remove_removes_nothing(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN)})

    await runner.prune({"kind": "turn"})

    assert [call["argv"][:2] for call in read_records(scenario)] == [["pod", "ps"], ["ps", "--all"]]


async def test_exec_relays_stderr(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {"ps": listing(OWN), "exec": {"stderr": "warning\n"}})

    async with runner.exec("own", ["true"], "/", {}) as process:
        _, errors = await asyncio.wait_for(process.communicate(), 10)

    assert errors == b"warning\n"


class Output:
    def __init__(self) -> None:
        self.chunks: list[tuple[OutputStream, bytes]] = []

    async def take(self, stream: OutputStream, data: bytes) -> None:
        self.chunks.append((stream, data))

    def read(self, stream: OutputStream) -> bytes:
        return b"".join(data for name, data in self.chunks if name == stream)


def make_context(root: Path) -> Path:
    context = root / "repo"
    context.mkdir(parents=True)
    (context / "Dockerfile").write_text("FROM debian\n")
    return context


def option_value(argv: list[str], name: str) -> str:
    return argv[argv.index(name) + 1]


async def test_build_runs_podman_with_the_builds_arguments_and_returns_the_written_id(
    tmp_path: Path,
) -> None:
    context = make_context(tmp_path / "root")
    runner, scenario = make_runner(
        tmp_path, {"build": {"iid": "sha256:abc123\n"}}, (tmp_path / "root",)
    )
    spec = BuildSpec(str(context), "Dockerfile", "toolchain", {"orbit.test": "x"})

    image_id = await runner.build(spec, Output().take)

    [call] = read_records(scenario)
    real_context = str(context.resolve())
    expected = build_build_arguments(
        spec,
        RUNNER_ID,
        real_context,
        f"{real_context}/Dockerfile",
        option_value(call["argv"], "--iidfile"),
    )
    assert (image_id, call["argv"]) == ("abc123", list(expected))
    assert not Path(option_value(call["argv"], "--iidfile")).parent.exists()


async def test_a_build_on_a_run_network_resolves_the_gateway_at_its_address_there(
    tmp_path: Path,
) -> None:
    context = make_context(tmp_path / "root")
    scenario = {"build": {"iid": "sha256:abc123\n"}, "inspect": {"stdout": "10.213.1.2\n"}}
    runner, scenario_path = make_runner(tmp_path, scenario, (tmp_path / "root",))
    spec = BuildSpec(str(context), "Dockerfile", None, {}, RunNetwork("w1"))

    await runner.build(spec, Output().take)

    [inspect, build] = read_records(scenario_path)
    template = f'{{{{(index .NetworkSettings.Networks "orbit-run-{RUNNER_ID}-w1").IPAddress}}}}'
    assert inspect["argv"] == ["inspect", "--format", template, f"orbit-gateway-{RUNNER_ID}"]
    assert option_value(build["argv"], "--add-host") == f"orbit-gateway-{RUNNER_ID}:10.213.1.2"


async def test_a_build_on_a_run_network_without_its_gateway_resolves_none(
    tmp_path: Path,
) -> None:
    context = make_context(tmp_path / "root")
    scenario = {
        "build": {"iid": "sha256:abc123\n"},
        "inspect": {"stderr": "no such container", "exit": 125},
    }
    runner, scenario_path = make_runner(tmp_path, scenario, (tmp_path / "root",))
    spec = BuildSpec(str(context), "Dockerfile", None, {}, RunNetwork("w1"))

    assert await runner.build(spec, Output().take) == "abc123"

    [_, build] = read_records(scenario_path)
    assert "--add-host" not in build["argv"]


async def test_build_hands_podmans_output_to_the_sink_in_order(tmp_path: Path) -> None:
    context = make_context(tmp_path / "root")
    answer = {"iid": "abc", "stdout": "STEP 1/2\nSTEP 2/2\n", "stderr": "warning\n"}
    runner, _ = make_runner(tmp_path, {"build": answer}, (tmp_path / "root",))
    output = Output()

    await runner.build(BuildSpec(str(context), "Dockerfile", None, {}), output.take)

    assert (output.read("stdout"), output.read("stderr")) == (b"STEP 1/2\nSTEP 2/2\n", b"warning\n")


@pytest.mark.parametrize(
    ("context", "dockerfile", "target", "named"),
    [
        ("outside", "Dockerfile", None, "outside the runner's roots"),
        ("root/escape", "Dockerfile", None, "outside the runner's roots"),
        ("root/repo", "../Dockerfile", None, "isn't a relative path without '..'"),
        ("root/repo", "escape", None, "is outside the build context"),
        ("root/repo", "Dockerfile", "-x", "the target '-x'"),
    ],
)
async def test_a_build_the_rules_refuse_is_refused_without_calling_podman(
    tmp_path: Path, context: str, dockerfile: str, target: str | None, named: str
) -> None:
    make_context(tmp_path / "root")
    (tmp_path / "outside").mkdir()
    (tmp_path / "root" / "escape").symlink_to(tmp_path / "outside")
    (tmp_path / "root" / "repo" / "escape").symlink_to(tmp_path / "outside" / "Dockerfile")
    runner, scenario = make_runner(tmp_path, {"build": {"iid": "abc"}}, (tmp_path / "root",))
    spec = BuildSpec(str(tmp_path / context), dockerfile, target, {})

    with pytest.raises(ContainerRefused) as refused:
        await runner.build(spec, Output().take)

    assert named in refused.value.reason
    assert read_records(scenario) == []


async def test_a_failing_build_fails_with_the_last_lines_of_podmans_stderr(
    tmp_path: Path,
) -> None:
    context = make_context(tmp_path / "root")
    stderr = "".join(f"line {number}\n" for number in range(40)) + "Error: no such image\n"
    runner, scenario = make_runner(
        tmp_path, {"build": {"stderr": stderr, "exit": 125}}, (tmp_path / "root",)
    )

    with pytest.raises(PodmanFailed) as failed:
        await runner.build(BuildSpec(str(context), "Dockerfile", None, {}), Output().take)

    assert len(read_records(scenario)) == 1
    message = str(failed.value)
    assert message.startswith("podman build exited with 125: ")
    assert message.endswith("line 39\nError: no such image")
    assert len(message.splitlines()) == FAILURE_LINES


async def test_a_failing_build_with_no_stderr_fails_with_the_end_of_its_stdout(
    tmp_path: Path,
) -> None:
    context = make_context(tmp_path / "root")
    runner, _ = make_runner(
        tmp_path, {"build": {"stdout": "RUN false\n", "exit": 1}}, (tmp_path / "root",)
    )

    with pytest.raises(PodmanFailed, match="exited with 1: RUN false"):
        await runner.build(BuildSpec(str(context), "Dockerfile", None, {}), Output().take)


STORE_RACE_ERROR = (
    "Error: checking if cached image exists from a previous build: "
    "getting top layer info: layer not known\n"
)

STORE_RACE: dict[str, Any] = {"stderr": STORE_RACE_ERROR, "exit": 125}


async def test_a_build_that_met_a_removed_layer_is_run_again_and_returns_its_image_id(
    tmp_path: Path,
) -> None:
    context = make_context(tmp_path / "root")
    answers = [
        {**STORE_RACE, "iid": "sha256:stale\n"},
        {"stdout": "built\n", "iid": "sha256:abc\n"},
    ]
    waits = Waits()
    runner, scenario = make_runner(tmp_path, {"build": answers}, (tmp_path / "root",), waits=waits)
    output = Output()

    image_id = await runner.build(BuildSpec(str(context), "Dockerfile", None, {}), output.take)

    assert image_id == "abc"
    assert waits.waited == [BUILD_RETRY_WAIT]
    [first, second] = read_records(scenario)
    assert first["argv"][0] == second["argv"][0] == "build"
    assert option_value(first["argv"], "--iidfile") != option_value(second["argv"], "--iidfile")
    assert output.read("stderr") == (STORE_RACE_ERROR + word_build_retry(2)).encode()
    assert output.read("stdout") == b"built\n"


async def test_a_build_run_again_that_writes_no_image_id_fails_whatever_the_first_wrote(
    tmp_path: Path,
) -> None:
    context = make_context(tmp_path / "root")
    answers = [{**STORE_RACE, "iid": "sha256:stale\n"}, {}]
    runner, _ = make_runner(tmp_path, {"build": answers}, (tmp_path / "root",))

    with pytest.raises(PodmanFailed, match="wrote no image id"):
        await runner.build(BuildSpec(str(context), "Dockerfile", None, {}), Output().take)


async def test_a_build_that_meets_a_removed_layer_every_time_fails_after_its_attempts(
    tmp_path: Path,
) -> None:
    context = make_context(tmp_path / "root")
    waits = Waits()
    runner, scenario = make_runner(
        tmp_path, {"build": STORE_RACE}, (tmp_path / "root",), waits=waits
    )
    output = Output()

    with pytest.raises(PodmanFailed) as failed:
        await runner.build(BuildSpec(str(context), "Dockerfile", None, {}), output.take)

    assert waits.waited == [BUILD_RETRY_WAIT * attempt for attempt in range(1, BUILD_ATTEMPTS)]

    assert str(failed.value) == f"podman build exited with 125: {STORE_RACE_ERROR.strip()}"
    assert len(read_records(scenario)) == BUILD_ATTEMPTS
    again = "".join(
        word_build_retry(attempt) + STORE_RACE_ERROR for attempt in range(2, BUILD_ATTEMPTS + 1)
    )
    assert output.read("stderr").decode() == STORE_RACE_ERROR + again


async def test_a_slice_whose_build_met_a_removed_layer_is_built_again(tmp_path: Path) -> None:
    answers = [STORE_RACE, {"iid": "slice1"}]
    runner, scenario = make_runner(tmp_path, {"build": answers})

    assert await runner.add_slice("habitat1", "tools", {}, Output().take) == "slice1"

    assert [call["argv"][0] for call in read_records(scenario)] == ["image", "build", "build"]


async def test_a_build_writing_no_image_id_fails(tmp_path: Path) -> None:
    context = make_context(tmp_path / "root")
    runner, _ = make_runner(tmp_path, {}, (tmp_path / "root",))

    with pytest.raises(PodmanFailed, match="wrote no image id"):
        await runner.build(BuildSpec(str(context), "Dockerfile", None, {}), Output().take)


async def test_a_build_with_a_podman_that_cant_start_fails(tmp_path: Path) -> None:
    context = make_context(tmp_path / "root")
    runner = PodmanRunner((str(tmp_path / "no-podman"),), RUNNER_ID, (str(tmp_path / "root"),))

    with pytest.raises(PodmanFailed, match="no such program"):
        await runner.build(BuildSpec(str(context), "Dockerfile", None, {}), Output().take)


async def test_add_slice_builds_the_generated_dockerfile_from_a_directory_of_its_own(
    tmp_path: Path,
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    runner, scenario = make_runner(tmp_path, {"build": {"iid": "slice1"}}, (root,))

    labels = {"orbit.test": "x"}

    image_id = await runner.add_slice("habitat1", "localhost/tools", labels, Output().take)

    [inspect, build] = read_records(scenario)
    context = Path(build["argv"][-1])
    expected = build_build_arguments(
        BuildSpec(str(context), "Dockerfile", None, labels),
        RUNNER_ID,
        str(context),
        str(context / "Dockerfile"),
        option_value(build["argv"], "--iidfile"),
    )
    assert image_id == "slice1"
    assert inspect["argv"] == ["image", "inspect", "--format", "{{.Config.User}}", "habitat1"]
    assert build["dockerfile"] == build_slice_dockerfile("habitat1", "localhost/tools", "")
    assert build["argv"] == list(expected)
    assert not context.is_relative_to(root)
    assert not context.exists()


async def test_add_slice_restores_the_habitat_images_own_user(tmp_path: Path) -> None:
    scenario_answers = {"image": {"stdout": "node\n"}, "build": {"iid": "slice1"}}
    runner, scenario = make_runner(tmp_path, scenario_answers)

    await runner.add_slice("habitat1", "tools", {}, Output().take)

    assert read_records(scenario)[1]["dockerfile"] == build_slice_dockerfile(
        "habitat1", "tools", "node"
    )


async def test_add_slice_over_an_image_whose_user_cant_be_restored_fails(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"image": {"stdout": "a b\n"}})

    with pytest.raises(
        PodmanFailed, match="has the user 'a b', more than a name or id and a group"
    ):
        await runner.add_slice("habitat1", "tools", {}, Output().take)

    assert [call["argv"][0] for call in read_records(scenario)] == ["image"]


async def test_add_slice_refuses_an_image_that_could_be_read_as_an_option(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {})

    with pytest.raises(ContainerRefused, match="could be read as an option"):
        await runner.add_slice("-x", "tools", {}, Output().take)

    assert read_records(scenario) == []


def store_images(scenario_path: Path, *images: dict[str, Any]) -> None:
    Path(f"{scenario_path}.images").write_text(json.dumps(list(images)))


def own_image(image_id: str, created: int) -> dict[str, Any]:
    labels = {RUNNER_LABEL: RUNNER_ID, WORKSPACE_LABEL: "w1"}
    return {"Id": image_id, "Labels": labels, "Created": created}


async def test_remove_images_lists_the_workspaces_images_and_removes_them_newest_first(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, {})
    store_images(scenario, own_image("habitat", 1), own_image("slice", 2), own_image("kept", 3))

    removed = await runner.remove_images("w1", ["kept"])

    listing = build_image_list_arguments("w1", RUNNER_ID)
    assert isinstance(listing, ListAccepted)
    assert removed == ("slice", "habitat")
    assert [call["argv"] for call in read_records(scenario)] == [
        list(listing.arguments),
        list(build_image_remove_arguments(RemovableImage("slice", Parents.PRUNED))),
        list(build_image_remove_arguments(RemovableImage("habitat", Parents.PRUNED))),
    ]


async def test_remove_images_passes_over_an_image_podman_says_is_in_use(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {})
    store_images(scenario, own_image("idle", 1), {**own_image("running", 2), "InUse": True})

    assert await runner.remove_images("w1", []) == ("idle",)


async def test_remove_images_refuses_an_empty_workspace_without_calling_podman(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, {})

    with pytest.raises(ContainerRefused, match="the workspace id is empty"):
        await runner.remove_images("", [])

    assert read_records(scenario) == []


async def test_remove_images_counts_an_image_gone_by_its_removal_as_removed(
    tmp_path: Path,
) -> None:
    runner, _ = make_runner(tmp_path, {"images": {"stdout": json.dumps([own_image("gone", 1)])}})

    assert await runner.remove_images("w1", []) == ("gone",)


async def test_a_failing_image_removal_fails_with_podmans_message(tmp_path: Path) -> None:
    runner, scenario = make_runner(
        tmp_path, {"rmi": {"exit": 125, "stderr": "Error: the store is locked"}}
    )
    store_images(scenario, own_image("old", 1))

    with pytest.raises(PodmanFailed, match="podman rmi exited with 125: Error: the store is"):
        await runner.remove_images("w1", [])


@pytest.mark.parametrize(
    ("options", "left"), [((), {"tagged"}), (("--no-prune",), {"tagged", "base", "parent"})]
)
def test_the_stand_in_prunes_the_untagged_images_a_removal_leaves_childless_unless_told_not_to(
    tmp_path: Path, options: tuple[str, ...], left: set[str]
) -> None:
    _, scenario = make_runner(tmp_path, {})
    store_images(
        scenario,
        {**own_image("tagged", 1), "Names": ["localhost/tagged:latest"]},
        {**own_image("base", 2), "ParentId": "tagged"},
        {**own_image("parent", 3), "ParentId": "base"},
        {**own_image("child", 4), "ParentId": "parent"},
    )
    podman = fake_podman_command(scenario)

    subprocess.run([*podman, "rmi", *options, "child"], check=True, capture_output=True)

    held = json.loads(Path(f"{scenario}.images").read_text())
    assert {image["Id"] for image in held} == left


OWN_POD = {"Id": "pod1", "Labels": {RUNNER_LABEL: RUNNER_ID}}


def pod_listing(*pods: dict[str, Any]) -> dict[str, Any]:
    return {"stdout": json.dumps(list(pods))}


async def test_start_pod_creates_a_pod_on_no_network_and_starts_each_spec_in_it(
    tmp_path: Path,
) -> None:
    root = tmp_path / "root"
    (root / "work").mkdir(parents=True)
    runner, scenario = make_runner(tmp_path, {"pod create": {"stdout": "pod1\n"}}, (root,))
    Path(f"{scenario}.containers").write_text("[]")
    first = make_spec(BindMount(str(root / "work"), "/work", "writable"))
    second = replace(make_spec(), labels={"orbit.side": "consumer"})
    real_sources = {str(root / "work"): str((root / "work").resolve())}

    started = await runner.start_pod([first, second], {"orbit.pair": "p1"})

    container_ids = [
        container["Id"] for container in json.loads(Path(f"{scenario}.containers").read_text())
    ]
    assert started == StartedPod("pod1", tuple(container_ids))
    assert len(set(container_ids)) == 2
    assert [call["argv"] for call in read_records(scenario)] == [
        list(
            build_start_arguments(
                PodStart({"orbit.pair": "p1"}, make_spec().identity), StartPlace(RUNNER_ID, 0)
            )
        ),
        list(
            build_start_arguments(
                PodMemberStart(first, real_sources, "pod1"), StartPlace(RUNNER_ID, 0)
            )
        ),
        list(build_start_arguments(PodMemberStart(second, {}, "pod1"), StartPlace(RUNNER_ID, 0))),
    ]
    assert read_records(scenario)[0]["argv"][:4] == ["pod", "create", "--network", "none"]
    assert all("--network" not in call["argv"] for call in read_records(scenario)[1:])


async def test_a_mapped_pod_takes_the_maps_to_the_runners_owner(tmp_path: Path) -> None:
    runner, scenario = make_runner(
        tmp_path, {"pod create": {"stdout": "pod1\n"}, "run": {"stdout": "c1\n"}}, owner_id=1001
    )

    await runner.start_pod([replace(make_spec(), identity="mapped")], {})

    assert read_records(scenario)[0]["argv"] == list(
        build_start_arguments(PodStart({}, "mapped"), StartPlace(RUNNER_ID, 1001))
    )
    assert "1000:1001:1" in read_records(scenario)[0]["argv"]


async def test_a_pod_spec_binding_outside_the_roots_is_refused_without_calling_podman(
    tmp_path: Path,
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (tmp_path / "outside").mkdir()
    runner, scenario = make_runner(tmp_path, {"pod create": {"stdout": "pod1\n"}}, (root,))
    outside = make_spec(BindMount(str(tmp_path / "outside"), "/work", "writable"))

    with pytest.raises(ContainerRefused, match="outside"):
        await runner.start_pod([make_spec(), outside], {})

    assert read_records(scenario) == []


async def test_a_pod_spec_asking_for_a_network_is_refused_without_calling_podman(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, {"pod create": {"stdout": "pod1\n"}})

    with pytest.raises(ContainerRefused, match="a pod's network is none"):
        await runner.start_pod([replace(make_spec(), network=RunNetwork("w1"))], {})

    assert read_records(scenario) == []


async def test_a_second_spec_failing_to_start_removes_the_pod(tmp_path: Path) -> None:
    scenario_answers = {
        "pod create": {"stdout": "pod1\n"},
        "run": {"stdout": "c1\n"},
        "exec": {"stderr": "no home\n", "exit": 1},
    }
    runner, scenario = make_runner(tmp_path, scenario_answers)
    failing = replace(make_spec(), home_files={".config/x": "y"})

    with pytest.raises(PodmanFailed, match="podman exec exited with 1: no home"):
        await runner.start_pod([make_spec(), failing], {})

    assert [call["argv"][:2] for call in read_records(scenario)] == [
        ["pod", "create"],
        ["run", "--detach"],
        ["run", "--detach"],
        ["exec", "--interactive"],
        ["pod", "rm"],
    ]
    assert read_records(scenario)[-1]["argv"] == ["pod", "rm", "--force", "pod1"]


async def test_a_container_printing_no_id_fails_the_pod_having_removed_it(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"pod create": {"stdout": "pod1\n"}})

    with pytest.raises(PodmanFailed, match="podman run printed no container id"):
        await runner.start_pod([make_spec()], {})

    assert read_records(scenario)[-1]["argv"] == ["pod", "rm", "--force", "pod1"]


async def test_a_pod_create_printing_no_id_fails(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {})

    with pytest.raises(PodmanFailed, match="podman pod create printed no pod id"):
        await runner.start_pod([make_spec()], {})

    assert [call["argv"][:2] for call in read_records(scenario)] == [["pod", "create"]]


async def test_stop_pod_removes_the_runners_pod(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"pod ps": pod_listing(OWN_POD)})

    await runner.stop_pod("pod1")

    assert read_records(scenario)[-1]["argv"] == ["pod", "rm", "--force", "pod1"]


@pytest.mark.parametrize(
    "listed",
    [
        [{**OWN_POD, "Labels": {RUNNER_LABEL: "another"}}],
        [{**OWN_POD, "Id": "pod1-longer"}],
        [],
    ],
)
async def test_stop_pod_refuses_a_pod_that_isnt_the_runners(
    tmp_path: Path, listed: list[dict[str, Any]]
) -> None:
    runner, scenario = make_runner(tmp_path, {"pod ps": pod_listing(*listed)})

    with pytest.raises(ContainerRefused, match="the pod 'pod1' isn't one of runner"):
        await runner.stop_pod("pod1")

    assert [call["argv"][:2] for call in read_records(scenario)] == [["pod", "ps"]]


async def test_prune_removes_the_runners_pods_with_the_labels_before_its_containers(
    tmp_path: Path,
) -> None:
    other = {"Id": "pod2", "Labels": {RUNNER_LABEL: "another"}}
    unlabelled = {"Id": "pod3", "Labels": None}
    runner, scenario = make_runner(
        tmp_path, {"pod ps": pod_listing(OWN_POD, other, unlabelled), "ps": listing(OWN)}
    )

    await runner.remove_leftovers()

    assert [call["argv"] for call in read_records(scenario)][1::2] == [
        ["pod", "rm", "--force", "pod1"],
        ["rm", "--force", "--volumes", "own"],
    ]


async def test_prune_removes_the_pod_holding_a_container_with_the_labels(tmp_path: Path) -> None:
    runner, scenario = make_runner(
        tmp_path, {"pod create": {"stdout": "pod1\n"}, "pod ps": pod_listing(OWN_POD)}
    )
    Path(f"{scenario}.containers").write_text("[]")
    await runner.start_pod([replace(make_spec(), labels={"kind": "turn"})], {})

    await runner.prune({"kind": "turn"})

    removals = [call["argv"] for call in read_records(scenario) if "--force" in call["argv"]]
    assert removals == [["pod", "rm", "--force", "pod1"]]


async def test_prune_removes_only_the_runners_pods_with_the_labels(tmp_path: Path) -> None:
    labelled = {"Id": "pod2", "Labels": {RUNNER_LABEL: RUNNER_ID, "kind": "turn"}}
    runner, scenario = make_runner(
        tmp_path, {"pod ps": pod_listing(OWN_POD, labelled), "ps": listing()}
    )

    await runner.prune({"kind": "turn"})

    assert [call["argv"] for call in read_records(scenario)][1] == ["pod", "rm", "--force", "pod2"]


async def test_prune_leaves_the_pods_holding_no_container_with_the_labels(tmp_path: Path) -> None:
    held = {**OWN, "Labels": {RUNNER_LABEL: RUNNER_ID, "kind": "turn"}, "Pod": "pod1"}
    foreign = {**held, "Id": "foreign", "Pod": "pod3"}
    other = {**OWN_POD, "Id": "pod2"}
    foreign_pod = {"Id": "pod3", "Labels": {RUNNER_LABEL: "another"}}
    runner, scenario = make_runner(
        tmp_path,
        {"pod ps": pod_listing(OWN_POD, other, foreign_pod), "ps": listing(held, foreign)},
    )

    await runner.prune({"kind": "turn"})

    assert [call["argv"] for call in read_records(scenario) if "--force" in call["argv"]] == [
        ["pod", "rm", "--force", "pod1"],
        ["rm", "--force", "--volumes", "foreign"],
    ]


async def test_prune_refuses_the_runners_own_label_without_calling_podman(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {})

    with pytest.raises(ContainerRefused, match="the runner's own"):
        await runner.prune({RUNNER_LABEL: "other"})

    assert read_records(scenario) == []


async def test_list_containers_leaves_out_the_infra_containers_of_pods(tmp_path: Path) -> None:
    infra = {**OWN, "Id": "infra", "IsInfra": True}
    runner, _ = make_runner(tmp_path, {"ps": listing(OWN, infra)})

    assert [info.id for info in await runner.list_containers({})] == ["own"]
