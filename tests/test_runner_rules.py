import os
import posixpath
import shutil
import signal
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from orbit.agent.domain.containers import (
    RUNNER_LABEL,
    WORKSPACE_LABEL,
    BindMount,
    BuildSpec,
    ContainerSpec,
    Identity,
    MountMode,
    RunNetwork,
)
from orbit.agent.domain.memory import convert_megabytes
from orbit.agent.domain.runner_checks import (
    Removal,
    RunnerAccepted,
    RunnerRefused,
    read_removal,
    refuse_first,
)
from orbit.agent.domain.runner_rules import (
    BUILD_ATTEMPTS,
    DELIVER_SIGNAL,
    FAILURE_LINES,
    FORWARDED_SIGNALS,
    IMAGE_ID_PREFIX,
    IMAGE_NOT_KNOWN_MESSAGE,
    LAST_MAPPED_ID,
    LIST_PROCESSES,
    MAPPED_ID,
    MAX_COMMAND_CHARACTERS,
    MAX_COMMAND_LINE_BYTES,
    MAX_HOME_FILES_BYTES,
    MAX_PID,
    MAX_POD_SPECS,
    MAX_START_TICKS,
    OWN_BIND_PARENTS,
    RECORD_LINES,
    RECORD_PID,
    SLICE_USER_SCRIPT,
    STAT_START_INDEX,
    WRITE_HOME_FILE,
    ContainerStart,
    IdMap,
    ListAccepted,
    ListedImage,
    OwnedKind,
    Parents,
    PodMemberStart,
    PodStart,
    RemovableImage,
    SignalSlots,
    StartKind,
    StartPlace,
    StatsUnreadable,
    build_build_arguments,
    build_exec_arguments,
    build_home_file_arguments,
    build_id_maps,
    build_image_list_arguments,
    build_image_remove_arguments,
    build_list_arguments,
    build_own_arguments,
    build_owner_arguments,
    build_pod_start,
    build_processes_arguments,
    build_remove_arguments,
    build_signal_arguments,
    build_signal_slots,
    build_slice_dockerfile,
    build_start_arguments,
    build_user_arguments,
    build_wrapped_command,
    can_retry_build,
    check_exec,
    check_image_build,
    check_image_user,
    check_pod,
    check_signal,
    check_slice,
    check_spec,
    choose_removable_images,
    parse_process_stats,
    select_own,
    word_build_failure,
    word_build_retry,
    word_not_own,
)
from orbit.agent.domain.stray_processes import ProcessIdentity

ROOTS = ("/scratch/checkouts",)

SPEC = ContainerSpec(
    image="docker.io/library/debian:bookworm-slim",
    user="1000:1000",
    binds=(),
    env={},
    network="none",
    memory=None,
    labels={},
)

_PROPERTY_SETTINGS = settings(database=None)


def bind_spec(source: str, target: str = "/work/repo") -> ContainerSpec:
    return replace(SPEC, binds=(BindMount(source, target, "writable"),))


def own_sources(spec: ContainerSpec) -> dict[str, str]:
    return {bind.source: bind.source for bind in spec.binds}


def check_own_sources(
    spec: ContainerSpec, roots: tuple[str, ...] = ROOTS
) -> RunnerAccepted | RunnerRefused:
    return check_spec(spec, roots, own_sources(spec), "local")


@pytest.mark.parametrize(
    "spec",
    [
        SPEC,
        bind_spec("/scratch/checkouts/task-1"),
        bind_spec("/scratch/checkouts"),
        bind_spec("/scratch/checkouts/"),
        replace(
            SPEC,
            env={"_A1": "x"},
            labels={"orbit.task": "7"},
            memory=convert_megabytes(512),
        ),
    ],
)
def test_check_spec_accepts_a_spec_whose_binds_stay_inside_the_roots(spec: ContainerSpec) -> None:
    assert check_own_sources(spec) == RunnerAccepted()


def test_check_spec_accepts_a_root_of_slash_for_any_absolute_source() -> None:
    assert check_own_sources(bind_spec("/anything/at/all"), ("/",)) == RunnerAccepted()


@pytest.mark.parametrize(
    ("spec", "named"),
    [
        (bind_spec("/scratch/checkouts-evil/x"), "'/scratch/checkouts-evil/x'"),
        (bind_spec("/scratch"), "'/scratch'"),
        (bind_spec("scratch/checkouts/x"), "'scratch/checkouts/x'"),
        (bind_spec("/scratch/checkouts/../etc"), "'/scratch/checkouts/../etc'"),
        (bind_spec("/scratch/checkouts/a,dst=/proc"), "'/scratch/checkouts/a,dst=/proc'"),
        (bind_spec("/scratch/checkouts/a:b"), "'/scratch/checkouts/a:b'"),
    ],
)
def test_check_spec_refuses_a_source_outside_the_roots_naming_it(
    spec: ContainerSpec, named: str
) -> None:
    refusal = check_own_sources(spec)

    assert isinstance(refusal, RunnerRefused)
    assert named in refusal.reason


def test_check_spec_refuses_a_source_whose_real_path_leaves_the_roots() -> None:
    refusal = check_spec(
        bind_spec("/scratch/checkouts/link"), ROOTS, {"/scratch/checkouts/link": "/etc"}, "local"
    )

    assert refusal == RunnerRefused(
        "the bind source '/scratch/checkouts/link', really '/etc', is outside the runner's roots"
    )


@pytest.mark.parametrize("real_source", ["/scratch/checkouts/../etc", "/scratch/checkouts/./x"])
def test_check_spec_refuses_a_source_whose_real_path_is_not_normal(real_source: str) -> None:
    refusal = check_spec(
        bind_spec("/scratch/checkouts/link"),
        ROOTS,
        {"/scratch/checkouts/link": real_source},
        "local",
    )

    assert refusal == RunnerRefused(
        f"the bind source '/scratch/checkouts/link', really {real_source!r}, is outside the "
        "runner's roots"
    )


@pytest.mark.parametrize("source", ["cache", "checkouts/x", "/scratch/checkouts/./x"])
def test_check_spec_refuses_a_source_that_is_not_an_absolute_normal_path_naming_it(
    source: str,
) -> None:
    spec = replace(SPEC, binds=(BindMount(source, "/work", "overlay"),))

    refusal = check_spec(spec, ROOTS, {source: "/scratch/checkouts/cache"}, "local")

    assert refusal == RunnerRefused(f"the bind source {source!r} isn't an absolute, normal path")


@pytest.mark.parametrize(
    "real_source", ["/scratch/checkouts/a,dst=/proc", "/scratch/checkouts/a:b"]
)
def test_check_spec_refuses_a_source_whose_real_path_holds_a_separator(real_source: str) -> None:
    refusal = check_spec(
        bind_spec("/scratch/checkouts/link"),
        ROOTS,
        {"/scratch/checkouts/link": real_source},
        "local",
    )

    assert refusal == RunnerRefused(
        f"the bind source '/scratch/checkouts/link', really {real_source!r}, holds ',' or ':'"
    )


def test_check_spec_refuses_a_source_with_no_real_path() -> None:
    assert check_spec(bind_spec("/scratch/checkouts/x"), ROOTS, {}, "local") == RunnerRefused(
        "the bind source '/scratch/checkouts/x' has no known real path"
    )


def test_check_spec_with_two_problems_names_the_image_before_the_bind() -> None:
    spec = replace(bind_spec("/scratch/checkouts/x", "/proc/x"), image="-x")

    assert check_spec(spec, ROOTS, {}, "local") == RunnerRefused(
        "the image '-x' could be read as an option"
    )


def test_check_spec_with_two_bind_problems_names_the_source_before_the_target() -> None:
    spec = bind_spec("/scratch/checkouts/x", "/proc/x")

    assert check_spec(spec, ROOTS, {}, "local") == RunnerRefused(
        "the bind source '/scratch/checkouts/x' has no known real path"
    )


def test_refuse_first_refuses_for_the_first_reason_a_generator_yields() -> None:
    reasons = (reason for reason in ("first", "second"))

    assert refuse_first(reasons) == RunnerRefused("first")


def test_refuse_first_accepts_a_generator_that_yields_nothing() -> None:
    no_reasons: tuple[str, ...] = ()

    assert refuse_first(reason for reason in no_reasons) == RunnerAccepted()


def test_check_spec_refuses_a_run_network_for_a_runner_whose_id_has_a_dash() -> None:
    assert check_spec(replace(SPEC, network=RunNetwork("W")), ROOTS, {}, "a-b") == RunnerRefused(
        "the runner's id 'a-b' isn't [A-Za-z0-9][A-Za-z0-9_.]*"
    )
    assert check_spec(replace(SPEC, network=RunNetwork("b-W")), ROOTS, {}, "a") == RunnerAccepted()


def test_check_spec_refuses_a_relative_root() -> None:
    assert isinstance(check_own_sources(bind_spec("/scratch/x"), ("scratch",)), RunnerRefused)


def test_check_spec_refuses_any_bind_when_there_are_no_roots() -> None:
    assert check_own_sources(bind_spec("/scratch/checkouts/x"), ()) == RunnerRefused(
        "the runner has no roots, so the bind of '/scratch/checkouts/x' is refused"
    )


@pytest.mark.parametrize(
    "target",
    ["relative", "/", "/proc", "/sys/fs", "/dev/fuse", "/work/../proc", "/work/a,ro", "/work:O"],
)
def test_check_spec_refuses_a_target_that_is_not_allowed_naming_it(target: str) -> None:
    refusal = check_own_sources(bind_spec("/scratch/checkouts/x", target))

    assert isinstance(refusal, RunnerRefused)
    assert repr(target) in refusal.reason


def test_check_spec_accepts_an_ordinary_absolute_target() -> None:
    assert check_own_sources(bind_spec("/scratch/checkouts/x", "/work/repo")) == RunnerAccepted()


@pytest.mark.parametrize(
    ("spec", "named"),
    [
        (replace(SPEC, image="-v"), "'-v'"),
        (replace(SPEC, image=""), "image is empty"),
        (replace(SPEC, env={"1X": "1"}), "'1X'"),
        (replace(SPEC, env={"A-B": "1"}), "'A-B'"),
        (replace(SPEC, labels={"orbit.runner": "other"}), "'orbit.runner'"),
        (replace(SPEC, labels={"orbit.runner=x": "y"}), "'orbit.runner=x'"),
        (replace(SPEC, labels={"": "y"}), "''"),
        (replace(SPEC, user="--privileged"), "'--privileged'"),
        (replace(SPEC, memory=convert_megabytes(0)), "0 MB"),
    ],
)
def test_check_spec_refuses_a_bad_name_or_limit_naming_it(spec: ContainerSpec, named: str) -> None:
    refusal = check_own_sources(spec)

    assert isinstance(refusal, RunnerRefused)
    assert named in refusal.reason


_TMP_SPEC = replace(SPEC, kind="check", memory=convert_megabytes(4096))

_TMPFS_OF_512 = ("--tmpfs", "/tmp:rw,exec,nosuid,nodev,mode=1777,size=512m")


@pytest.mark.parametrize(
    "spec",
    [
        replace(_TMP_SPEC, tmp_size=convert_megabytes(512)),
        replace(_TMP_SPEC, tmp_size=convert_megabytes(4095)),
        replace(_TMP_SPEC, memory=None, tmp_size=convert_megabytes(1 << 20)),
    ],
)
def test_check_spec_accepts_a_positive_in_memory_tmp_below_the_memory_limit_of_a_check(
    spec: ContainerSpec,
) -> None:
    assert check_own_sources(spec) == RunnerAccepted()


@pytest.mark.parametrize(
    ("spec", "reason"),
    [
        (
            replace(_TMP_SPEC, kind="turn", tmp_size=convert_megabytes(512)),
            "only a check's container may have an in-memory /tmp, not a turn's",
        ),
        (
            replace(_TMP_SPEC, tmp_size=convert_megabytes(0)),
            "the in-memory /tmp of 0 MB isn't positive",
        ),
        (
            replace(_TMP_SPEC, tmp_size=convert_megabytes(4096)),
            "the in-memory /tmp of 4096 MB isn't below the memory limit of 4096 MB",
        ),
    ],
)
def test_check_spec_refuses_an_in_memory_tmp_off_a_check_not_positive_or_not_below_the_limit(
    spec: ContainerSpec, reason: str
) -> None:
    assert check_own_sources(spec) == RunnerRefused(reason)


def test_check_pod_refuses_a_member_with_an_in_memory_tmp_off_a_check() -> None:
    refusal = check_own_pod((replace(SPEC, tmp_size=convert_megabytes(16)),))

    assert refusal == RunnerRefused(
        "only a check's container may have an in-memory /tmp, not a other's"
    )


def test_build_start_arguments_gives_an_in_memory_tmp_beside_the_memory_limit() -> None:
    spec = replace(_TMP_SPEC, tmp_size=convert_megabytes(512))
    without = build_start_arguments(ContainerStart(_TMP_SPEC, {}), StartPlace("local", 0))
    memory_end = without.index("--memory") + 2

    built = build_start_arguments(ContainerStart(spec, {}), StartPlace("local", 0))

    assert built == (*without[:memory_end], *_TMPFS_OF_512, *without[memory_end:])
    assert built[memory_end - 2 : memory_end] == ("--memory", "4096m")


def test_build_start_arguments_gives_no_tmpfs_without_an_in_memory_tmp() -> None:
    built = build_start_arguments(ContainerStart(_TMP_SPEC, {}), StartPlace("local", 0))

    assert "--tmpfs" not in built


def test_build_start_arguments_gives_every_part_of_the_spec() -> None:
    spec = ContainerSpec(
        image="debian:bookworm-slim",
        user="1000",
        binds=(
            BindMount("/r/a", "/work/a", "read-only"),
            BindMount("/r/b", "/work/b", "writable"),
            BindMount("/r/c", "/work/c", "overlay"),
        ),
        env={"A": "1", "B": "two words"},
        network="none",
        memory=convert_megabytes(512),
        labels={"orbit.task": "7"},
    )

    assert build_start_arguments(
        ContainerStart(spec, own_sources(spec)), StartPlace("local", 0)
    ) == (
        "run",
        "--detach",
        "--init",
        "--label",
        "orbit.runner=local",
        "--label",
        "orbit.task=7",
        "--user",
        "1000",
        "--env",
        "A=1",
        "--env",
        "B=two words",
        "--mount",
        "type=bind,src=/r/a,dst=/work/a,ro",
        "--mount",
        "type=bind,src=/r/b,dst=/work/b",
        "-v",
        "/r/c:/work/c:O",
        "--network",
        "none",
        "--memory",
        "512m",
        "--entrypoint",
        "sleep",
        "debian:bookworm-slim",
        "infinity",
    )


@pytest.mark.parametrize(
    ("mode", "arguments"),
    [
        ("read-only", ("--mount", "type=bind,src=/r/real,dst=/work,ro")),
        ("writable", ("--mount", "type=bind,src=/r/real,dst=/work")),
        ("overlay", ("-v", "/r/real:/work:O")),
    ],
)
def test_build_start_arguments_mounts_each_binds_real_path_not_the_requested_one(
    mode: MountMode, arguments: tuple[str, str]
) -> None:
    spec = replace(SPEC, binds=(BindMount("/r/link", "/work", mode),))

    built = build_start_arguments(
        ContainerStart(spec, {"/r/link": "/r/real"}), StartPlace("local", 0)
    )

    assert built[7:9] == arguments
    assert "/r/link" not in "".join(built)


def test_build_start_arguments_puts_a_spec_on_no_network_on_none() -> None:
    assert build_start_arguments(ContainerStart(SPEC, {}), StartPlace("local", 0)) == (
        "run",
        "--detach",
        "--init",
        "--label",
        "orbit.runner=local",
        "--user",
        "1000:1000",
        "--network",
        "none",
        "--entrypoint",
        "sleep",
        "docker.io/library/debian:bookworm-slim",
        "infinity",
    )


MAPS_FOR_ROOT = (
    "--uidmap",
    "0:1:1000",
    "--uidmap",
    "1000:0:1",
    "--uidmap",
    "1001:1001:64536",
    "--gidmap",
    "0:1:1000",
    "--gidmap",
    "1000:0:1",
    "--gidmap",
    "1001:1001:64536",
)


def test_build_start_arguments_runs_a_mapped_spec_as_1000_mapped_to_an_owner_of_0() -> None:
    spec = replace(SPEC, user="root", identity="mapped")

    assert build_start_arguments(ContainerStart(spec, {}), StartPlace("local", 0)) == (
        "run",
        "--detach",
        "--init",
        "--label",
        "orbit.runner=local",
        "--user",
        "1000:1000",
        *MAPS_FOR_ROOT,
        "--network",
        "none",
        "--entrypoint",
        "sleep",
        "docker.io/library/debian:bookworm-slim",
        "infinity",
    )


def test_build_start_arguments_maps_a_mapped_spec_to_another_owner_using_no_id_twice() -> None:
    built = build_start_arguments(
        ContainerStart(replace(SPEC, identity="mapped"), {}), StartPlace("local", 1001)
    )
    uid_maps = [built[index + 1] for index, word in enumerate(built) if word == "--uidmap"]
    gid_maps = [built[index + 1] for index, word in enumerate(built) if word == "--gidmap"]

    assert uid_maps == ["0:1:1000", "1000:1001:1", "1001:1002:64535"]
    assert gid_maps == uid_maps


@pytest.mark.parametrize("owner_id", [0, 1001])
def test_build_start_arguments_gives_an_image_spec_its_own_user_and_no_maps(owner_id: int) -> None:
    built = build_start_arguments(
        ContainerStart(replace(SPEC, user="root"), {}), StartPlace("local", owner_id)
    )

    assert built[5:7] == ("--user", "root")
    assert {"--uidmap", "--gidmap", "--userns"}.isdisjoint(built)


@pytest.mark.parametrize(
    ("owner_id", "maps"),
    [
        (0, (IdMap(0, 1, 1000), IdMap(1000, 0, 1), IdMap(1001, 1001, 64536))),
        (1001, (IdMap(0, 1, 1000), IdMap(1000, 1001, 1), IdMap(1001, 1002, 64535))),
        (
            500,
            (
                IdMap(0, 1, 499),
                IdMap(499, 501, 501),
                IdMap(1000, 500, 1),
                IdMap(1001, 1002, 64535),
            ),
        ),
        (
            1000,
            (
                IdMap(0, 1, 999),
                IdMap(999, 1001, 1),
                IdMap(1000, 1000, 1),
                IdMap(1001, 1002, 64535),
            ),
        ),
        (1, (IdMap(0, 2, 1000), IdMap(1000, 1, 1), IdMap(1001, 1002, 64535))),
        (65536, (IdMap(0, 1, 1000), IdMap(1000, 65536, 1), IdMap(1001, 1001, 64535))),
        (100000, (IdMap(0, 1, 1000), IdMap(1000, 100000, 1), IdMap(1001, 1001, 64536))),
    ],
)
def test_build_id_maps_maps_1000_to_the_owner_and_the_rest_around_it(
    owner_id: int, maps: tuple[IdMap, ...]
) -> None:
    assert build_id_maps(owner_id) == maps


def expand_ids(maps: tuple[IdMap, ...]) -> tuple[list[int], list[int]]:
    return (
        [id_map.container + offset for id_map in maps for offset in range(id_map.size)],
        [id_map.host + offset for id_map in maps for offset in range(id_map.size)],
    )


@settings(database=None, max_examples=25)
@given(owner_id=st.integers(min_value=0, max_value=LAST_MAPPED_ID + 2))
def test_build_id_maps_uses_no_id_twice_and_maps_no_other_id_to_root(owner_id: int) -> None:
    containers, hosts = expand_ids(build_id_maps(owner_id))

    assert len(set(containers)) == len(containers)
    assert len(set(hosts)) == len(hosts)
    assert dict(zip(containers, hosts, strict=True))[MAPPED_ID] == owner_id
    assert all(0 < host <= LAST_MAPPED_ID or host == owner_id for host in hosts)


_WORDS = st.text(alphabet="ab0-_=:,./ host", max_size=8)

_NAMES = st.text(alphabet="ab0-_=:,./ host", min_size=1, max_size=8)

_MODES: st.SearchStrategy[MountMode] = st.sampled_from(["read-only", "writable", "overlay"])

_BINDS = st.builds(
    BindMount,
    source=_WORDS.map(lambda word: f"/scratch/checkouts/{word}"),
    target=_WORDS.map(lambda word: f"/{word}"),
    mode=_MODES,
)

_SPECS = st.builds(
    ContainerSpec,
    image=_NAMES,
    user=_WORDS,
    binds=st.lists(_BINDS, max_size=3).map(tuple),
    env=st.dictionaries(_NAMES, _WORDS, max_size=3),
    network=st.just("none") | st.builds(RunNetwork, st.sampled_from(["w1", "host", "-x"])),
    memory=st.none() | st.integers(min_value=1, max_value=1 << 20).map(convert_megabytes),
    labels=st.dictionaries(_NAMES, _WORDS, max_size=3),
    identity=st.sampled_from(["image", "mapped"]),
)

_FORBIDDEN_ARGUMENTS = frozenset(
    {
        "--privileged",
        "--cap-add",
        "--device",
        "--security-opt",
        "--userns",
        "--network=host",
    }
)


@_PROPERTY_SETTINGS
@given(
    spec=_SPECS.filter(lambda spec: check_own_sources(spec) == RunnerAccepted()),
    owner_id=st.integers(min_value=0, max_value=1 << 20),
)
def test_build_start_arguments_never_gives_a_privileged_argument_for_an_accepted_spec(
    spec: ContainerSpec, owner_id: int
) -> None:
    arguments = build_start_arguments(
        ContainerStart(spec, own_sources(spec)), StartPlace("local", owner_id)
    )
    networks = [arguments[index + 1] for index, word in enumerate(arguments) if word == "--network"]

    assert _FORBIDDEN_ARGUMENTS.isdisjoint(arguments)
    assert "host" not in networks
    assert ("--uidmap" in arguments) == ("--gidmap" in arguments) == (spec.identity == "mapped")


def test_build_exec_arguments_runs_the_command_in_the_container() -> None:
    assert build_exec_arguments("c1", ["sh", "-c", "echo hi"], "/work", {"A": "1"}) == (
        "exec",
        "--interactive",
        "--workdir",
        "/work",
        "--env",
        "A=1",
        "c1",
        "sh",
        "-c",
        "echo hi",
    )


def test_check_exec_accepts_a_command_in_an_absolute_cwd_with_well_named_variables() -> None:
    assert check_exec(["sh", "-c", "echo hi"], "/work/repo", {"A_1": "x", "_b": ""}) == (
        RunnerAccepted()
    )


@pytest.mark.parametrize(
    ("command", "cwd", "env", "named"),
    [
        (["true"], "/work", {"A=B": "c"}, "'A=B'"),
        (["true"], "/work", {"": "x"}, "''"),
        (["true"], "/work", {"-x": "1"}, "'-x'"),
        (["true"], "work", {}, "'work'"),
        (["true"], "/work/../etc", {}, "'/work/../etc'"),
        (["true"], "/work/.", {}, "'/work/.'"),
        (["true"], "", {}, "''"),
        ([], "/work", {}, "command is empty"),
    ],
)
def test_check_exec_refuses_a_bad_variable_cwd_or_command_naming_it(
    command: list[str], cwd: str, env: dict[str, str], named: str
) -> None:
    refusal = check_exec(command, cwd, env)

    assert isinstance(refusal, RunnerRefused)
    assert named in refusal.reason


def test_build_wrapped_command_runs_the_command_under_the_pid_recorder() -> None:
    assert build_wrapped_command("/tmp/x.pid", ["cat", "-n"]) == (
        "sh",
        "-c",
        RECORD_PID,
        "/tmp/x.pid",
        "cat",
        "-n",
    )


def test_check_signal_accepts_each_forwarded_signal() -> None:
    assert [check_signal(int(caught)) for caught in FORWARDED_SIGNALS] == list(FORWARDED_SIGNALS)


@pytest.mark.parametrize(
    "number", [0, signal.SIGKILL, signal.SIGALRM, signal.SIGSTOP, signal.SIGWINCH, 34, 65]
)
def test_check_signal_refuses_a_signal_the_relay_doesnt_forward_naming_it(number: int) -> None:
    with pytest.raises(ValueError, match=f"the signal {int(number)} isn't one the runner"):
        check_signal(int(number))


def test_build_signal_arguments_delivers_the_signal_to_the_pid_in_the_file() -> None:
    assert build_signal_arguments("abc", 9, "/tmp/x.pid") == (
        "exec",
        "abc",
        "sh",
        "-c",
        DELIVER_SIGNAL,
        "9",
        "/tmp/x.pid",
    )


@pytest.mark.parametrize(
    ("container_id", "pid_file", "slots"),
    [
        (
            "abc",
            "/tmp/x.pid",
            SignalSlots(("exec", "abc", "sh", "-c", DELIVER_SIGNAL), ("/tmp/x.pid",)),
        ),
        (
            "d e",
            "/tmp/y z.pid",
            SignalSlots(("exec", "d e", "sh", "-c", DELIVER_SIGNAL), ("/tmp/y z.pid",)),
        ),
    ],
)
def test_build_signal_slots_leaves_the_signals_number_between_the_delivery_and_the_pid_file(
    container_id: str, pid_file: str, slots: SignalSlots
) -> None:
    assert build_signal_slots(container_id, pid_file) == slots


def test_the_signal_delivered_reaches_the_pid_the_wrapped_command_recorded(
    tmp_path: Path,
) -> None:
    pid_file = str(tmp_path / "command.pid")
    command = subprocess.Popen(build_wrapped_command(pid_file, ["sleep", "60"]))
    try:
        delivery = build_signal_arguments("abc", signal.SIGKILL, pid_file)
        subprocess.run(delivery[2:], check=True, timeout=10)

        assert command.wait(timeout=10) == -signal.SIGKILL
        assert Path(pid_file).read_text().strip() == str(command.pid)
    finally:
        command.kill()
        command.wait()


_PS = ("ps", "--all", "--format", "json")


@pytest.mark.parametrize(
    ("labels", "filters"),
    [
        ({}, ("--filter", f"label={RUNNER_LABEL}=r1")),
        (
            {"kind": "turn"},
            ("--filter", "label=kind=turn", "--filter", f"label={RUNNER_LABEL}=r1"),
        ),
        (
            {"kind": "turn", "lane": "2"},
            (
                "--filter",
                "label=kind=turn",
                "--filter",
                "label=lane=2",
                "--filter",
                f"label={RUNNER_LABEL}=r1",
            ),
        ),
    ],
)
def test_build_list_arguments_filters_by_the_labels_and_the_runners_own(
    labels: dict[str, str], filters: tuple[str, ...]
) -> None:
    assert build_list_arguments(OwnedKind.CONTAINER, labels, "r1") == ListAccepted((*_PS, *filters))


_POD_PS = ("pod", "ps", "--format", "json")


@pytest.mark.parametrize(("kind", "ps"), [(OwnedKind.CONTAINER, _PS), (OwnedKind.POD, _POD_PS)])
def test_build_list_arguments_lists_each_kind_by_the_labels_and_the_runners_own(
    kind: OwnedKind, ps: tuple[str, ...]
) -> None:
    assert build_list_arguments(kind, {"kind": "turn"}, "r1") == ListAccepted(
        (*ps, "--filter", "label=kind=turn", "--filter", f"label={RUNNER_LABEL}=r1")
    )


@pytest.mark.parametrize(("kind", "ps"), [(OwnedKind.CONTAINER, _PS), (OwnedKind.POD, _POD_PS)])
def test_build_own_arguments_filters_each_kind_by_the_id_and_the_runners_label(
    kind: OwnedKind, ps: tuple[str, ...]
) -> None:
    assert build_own_arguments(kind, "abc123", "r1") == (
        *ps,
        "--filter",
        "id=abc123",
        "--filter",
        f"label={RUNNER_LABEL}=r1",
    )


@pytest.mark.parametrize("kind", list(OwnedKind))
def test_build_list_arguments_refuses_each_kind_for_the_first_bad_label(kind: OwnedKind) -> None:
    refusal = build_list_arguments(kind, {"": "x", RUNNER_LABEL: "other"}, "r1")

    assert refusal == RunnerRefused("the label name '' is empty or holds '='")


@pytest.mark.parametrize(
    ("labels", "named"),
    [
        ({RUNNER_LABEL: "other"}, f"the label '{RUNNER_LABEL}' is the runner's own"),
        ({"kind": "turn", RUNNER_LABEL: "r1"}, f"'{RUNNER_LABEL}'"),
        ({"": "x"}, "the label name ''"),
        ({"a=b": "x"}, "'a=b'"),
    ],
)
def test_build_list_arguments_refuses_a_bad_label_naming_it(
    labels: dict[str, str], named: str
) -> None:
    refusal = build_list_arguments(OwnedKind.CONTAINER, labels, "r1")

    assert isinstance(refusal, RunnerRefused)
    assert named in refusal.reason


@pytest.mark.parametrize(
    ("labels", "kept"),
    [
        ({}, ["own", "own-turn"]),
        ({"kind": "turn"}, ["own-turn"]),
        ({"kind": "check"}, []),
    ],
)
def test_select_own_keeps_the_containers_with_every_wanted_label_and_the_runners(
    labels: dict[str, str], kept: list[str]
) -> None:
    containers = {
        "own": {RUNNER_LABEL: "r1"},
        "own-turn": {RUNNER_LABEL: "r1", "kind": "turn"},
        "other-turn": {RUNNER_LABEL: "r2", "kind": "turn"},
        "bare-turn": {"kind": "turn"},
        "unlabelled": {},
    }

    assert select_own(list(containers), containers.__getitem__, labels, "r1") == kept


@pytest.mark.parametrize(
    ("kind", "wording"),
    [
        (OwnedKind.CONTAINER, "the container 'c1' isn't one of runner 'r1''s containers"),
        (OwnedKind.POD, "the pod 'c1' isn't one of runner 'r1''s pods"),
    ],
)
def test_word_not_own_names_the_kind_the_id_and_the_runner(kind: OwnedKind, wording: str) -> None:
    assert word_not_own(kind, "c1", "r1") == wording


@pytest.mark.parametrize(
    ("kind", "arguments"),
    [
        (OwnedKind.CONTAINER, ("rm", "--force", "c1", "c2")),
        (OwnedKind.POD, ("pod", "rm", "--force", "c1", "c2")),
    ],
)
def test_build_remove_arguments_force_removes_every_one_of_the_kind(
    kind: OwnedKind, arguments: tuple[str, ...]
) -> None:
    assert build_remove_arguments(kind, ["c1", "c2"]) == arguments


def test_build_image_list_arguments_list_every_image_of_the_workspace_and_the_runner() -> None:
    assert build_image_list_arguments("w1", "r1") == ListAccepted(
        (
            "images",
            "--all",
            "--format",
            "json",
            "--filter",
            f"label={WORKSPACE_LABEL}=w1",
            "--filter",
            f"label={RUNNER_LABEL}=r1",
        )
    )


def test_build_image_list_arguments_refuses_an_empty_workspace() -> None:
    assert build_image_list_arguments("", "r1") == RunnerRefused("the workspace id is empty")


OWN = {RUNNER_LABEL: "r1", WORKSPACE_LABEL: "w1"}


def pruned(*image_ids: str) -> tuple[RemovableImage, ...]:
    return tuple(RemovableImage(image_id, Parents.PRUNED) for image_id in image_ids)


def test_choose_removable_images_takes_the_runners_images_of_the_workspace_but_the_kept() -> None:
    images = [
        ListedImage("kept", OWN, 1),
        ListedImage("old", OWN, 2),
        ListedImage("foreign", {WORKSPACE_LABEL: "w1"}, 3),
        ListedImage("other-runner", {**OWN, RUNNER_LABEL: "r2"}, 4),
        ListedImage("other-workspace", {**OWN, WORKSPACE_LABEL: "w2"}, 5),
    ]

    assert choose_removable_images(images, "w1", {"kept"}, "r1") == pruned("old")


def test_choose_removable_images_puts_the_newest_first() -> None:
    images = [ListedImage("habitat", OWN, 1), ListedImage("slice", OWN, 2, "habitat")]

    assert choose_removable_images(images, "w1", (), "r1") == pruned("slice", "habitat")


def test_choose_removable_images_puts_unrelated_images_newest_first() -> None:
    images = [ListedImage("older", OWN, 1), ListedImage("newer", OWN, 2)]

    assert choose_removable_images(images, "w1", (), "r1") == pruned("newer", "older")


@pytest.mark.parametrize(
    ("images", "order"),
    [
        (
            [ListedImage("step", OWN, 1), ListedImage("slice", OWN, 1, "step")],
            ("slice", "step"),
        ),
        (
            [
                ListedImage("habitat", OWN, 1),
                ListedImage("step", OWN, 1, "habitat"),
                ListedImage("slice", OWN, 1, f"{IMAGE_ID_PREFIX}step"),
            ],
            ("slice", "step", "habitat"),
        ),
        (
            [
                ListedImage("habitat", OWN, 1),
                ListedImage("slice", OWN, 1, "habitat"),
                ListedImage("other", OWN, 2),
            ],
            ("other", "slice", "habitat"),
        ),
    ],
    ids=["a parent and its child", "a chain of three", "beside a newer unrelated image"],
)
def test_choose_removable_images_puts_each_image_before_the_one_it_was_built_on_in_one_second(
    images: list[ListedImage], order: tuple[str, ...]
) -> None:
    assert choose_removable_images(images, "w1", (), "r1") == pruned(*order)


@pytest.mark.parametrize(
    ("listed", "kept"),
    [("abc", f"{IMAGE_ID_PREFIX}abc"), (f"{IMAGE_ID_PREFIX}abc", "abc")],
    ids=["a kept id with the prefix", "a listed id with the prefix"],
)
def test_choose_removable_images_compares_ids_without_their_prefix(listed: str, kept: str) -> None:
    assert choose_removable_images([ListedImage(listed, OWN, 1)], "w1", {kept}, "r1") == ()


def test_choose_removable_images_keeps_the_parents_of_an_image_built_on_a_kept_one() -> None:
    images = [
        ListedImage(f"{IMAGE_ID_PREFIX}habitat", OWN, 1),
        ListedImage("step", OWN, 2, f"{IMAGE_ID_PREFIX}habitat"),
        ListedImage("slice", OWN, 3, "step"),
    ]

    assert choose_removable_images(images, "w1", {"habitat"}, "r1") == (
        RemovableImage("slice", Parents.KEPT),
        RemovableImage("step", Parents.KEPT),
    )


def test_choose_removable_images_leaves_the_images_a_kept_one_is_built_on() -> None:
    images = [
        ListedImage("old-habitat", OWN, 1),
        ListedImage("old-slice", OWN, 2, "old-habitat"),
        ListedImage("habitat", OWN, 3),
        ListedImage("step", OWN, 4, "habitat"),
        ListedImage("slice", OWN, 5, f"{IMAGE_ID_PREFIX}step"),
    ]

    chosen = choose_removable_images(images, "w1", {"habitat", "slice"}, "r1")

    assert chosen == pruned("old-slice", "old-habitat")


def test_choose_removable_images_follows_a_looping_chain_of_parents_only_so_far() -> None:
    images = [ListedImage("a", OWN, 1, "b"), ListedImage("b", OWN, 2, "a")]

    assert choose_removable_images(images, "w1", (), "r1") == pruned("b", "a")


@pytest.mark.parametrize(
    ("parents", "arguments"),
    [(Parents.PRUNED, ("rmi", "i1")), (Parents.KEPT, ("rmi", "--no-prune", "i1"))],
)
def test_build_image_remove_arguments_remove_the_image_without_forcing(
    parents: Parents, arguments: tuple[str, ...]
) -> None:
    assert build_image_remove_arguments(RemovableImage("i1", parents)) == arguments


@pytest.mark.parametrize(
    ("status", "errors", "removal"),
    [
        (0, "", Removal.REMOVED),
        (1, "Error: sha256:i1: image not known\n", Removal.REMOVED),
        (2, "Error: image i1 is in use by a container\n", Removal.IN_USE),
        (1, "Error: the store is locked\n", Removal.FAILED),
        (125, "Error: image not known\n", Removal.FAILED),
    ],
)
def test_read_removal_of_an_image_counts_an_image_gone_already_as_removed_and_no_other_failure(
    status: int, errors: str, removal: Removal
) -> None:
    assert read_removal(status, errors, IMAGE_NOT_KNOWN_MESSAGE) == removal


def stat_line(pid: str, name: str = "sleep", start_ticks: str = "4242") -> str:
    before = " ".join(["S", *(["0"] * 18)])
    return f"{pid} ({name}) {before} {start_ticks} 1000 200"


def listed(stat: str, command: str = "", tag: str = "") -> str:
    return f"{tag or stat.partition(' ')[0]}\n{stat}\n{command}\n"


def test_build_processes_arguments_list_the_containers_stats_through_the_script() -> None:
    assert build_processes_arguments("c1") == ("exec", "c1", "/bin/sh", "-c", LIST_PROCESSES)


def test_parsing_stat_lines_gives_each_process_by_its_pid_and_start_ticks() -> None:
    output = listed(stat_line("1", "catatonit")) + listed(stat_line("7", "my (odd) name", "99"))

    assert parse_process_stats(output) == frozenset(
        {ProcessIdentity(1, 4242), ProcessIdentity(7, 99)}
    )


def test_each_process_carries_its_command_line_or_else_its_stat_name() -> None:
    output = listed(stat_line("7", "python"), "python -m http.server 8000") + listed(
        stat_line("2", "kworker/0:1")
    )
    processes = parse_process_stats(output)

    assert isinstance(processes, frozenset)
    assert {(process.pid, process.command) for process in processes} == {
        (7, "python -m http.server 8000"),
        (2, "kworker/0:1"),
    }


def test_a_stat_name_with_spaces_and_parentheses_is_the_command_of_an_empty_command_line() -> None:
    processes = parse_process_stats(listed(stat_line("7", "my ) odd) name", "99")))

    assert isinstance(processes, frozenset)
    assert [(process.pid, process.start_ticks, process.command) for process in processes] == [
        (7, 99, "my ) odd) name")
    ]


def test_a_command_line_is_cut_to_the_longest_command() -> None:
    processes = parse_process_stats(listed(stat_line("7"), "x" * (MAX_COMMAND_CHARACTERS + 5)))

    assert isinstance(processes, frozenset)
    assert [process.command for process in processes] == ["x" * MAX_COMMAND_CHARACTERS]


def test_parsing_an_empty_listing_gives_no_processes() -> None:
    assert parse_process_stats("") == frozenset()


def test_the_bounds_themselves_are_accepted() -> None:
    output = listed(stat_line(str(MAX_PID), start_ticks=str(MAX_START_TICKS)))

    assert parse_process_stats(output) == frozenset({ProcessIdentity(MAX_PID, MAX_START_TICKS)})


def stat_fields(count: int) -> str:
    return " ".join(["S", *(["0"] * (count - 2)), "4242"])


def test_a_stat_line_with_one_field_past_the_start_index_parses() -> None:
    output = listed(f"7 (sleep) {stat_fields(STAT_START_INDEX + 1)}")

    assert parse_process_stats(output) == frozenset({ProcessIdentity(7, 4242)})


NOT_A_PID = f"isn't a whole number from 1 to {MAX_PID}"

NOT_A_START_TIME = f"isn't a whole number from 0 to {MAX_START_TICKS}"


@pytest.mark.parametrize(
    ("line", "reason"),
    [
        ("7 (sleep S 0 0", "it has no ')' closing its name"),
        (
            "7 (sleep) S 0 0",
            "it has 3 fields after its name, too few to reach its start time, field 22",
        ),
        (
            f"7 (sleep) {stat_fields(STAT_START_INDEX)}",
            f"it has {STAT_START_INDEX} fields after its name, too few to reach its start time,"
            " field 22",
        ),
        (stat_line("seven"), f"its process id 'seven' {NOT_A_PID}"),
        (stat_line("0"), f"its process id '0' {NOT_A_PID}"),
        (stat_line(str(MAX_PID + 1)), f"its process id '{MAX_PID + 1}' {NOT_A_PID}"),
        (stat_line("1" * 30), f"its process id '{'1' * 23}…' {NOT_A_PID}"),
        (stat_line("7", start_ticks="-1"), f"its start time '-1' {NOT_A_START_TIME}"),
        (
            stat_line("7", start_ticks=str(MAX_START_TICKS + 1)),
            f"its start time '{MAX_START_TICKS + 1}' {NOT_A_START_TIME}",
        ),
        (stat_line("7", start_ticks="soon"), f"its start time 'soon' {NOT_A_START_TIME}"),
        (stat_line("\u0667"), f"its process id '\u0667' {NOT_A_PID}"),
    ],
)
def test_a_line_that_isnt_a_stat_line_in_bounds_makes_the_listing_unreadable_saying_why(
    line: str, reason: str
) -> None:
    output = listed(stat_line("1")) + listed(line, tag="7")

    assert parse_process_stats(output) == StatsUnreadable(
        f"line 5 of the process listing isn't the stat line of process 7: {reason}"
    )


def test_a_stat_line_of_another_process_than_its_tag_makes_the_listing_unreadable() -> None:
    output = listed(stat_line("1")) + listed(stat_line("8"), tag="7")

    assert parse_process_stats(output) == StatsUnreadable(
        "line 5 of the process listing isn't the stat line of process 7: it names process 8"
    )


@pytest.mark.parametrize("tag", ["seven", "0", str(MAX_PID + 1), stat_line("7")])
def test_a_tag_that_isnt_a_process_id_makes_the_listing_unreadable(tag: str) -> None:
    output = listed(stat_line("1")) + listed(stat_line("7"), tag=tag)

    assert parse_process_stats(output) == StatsUnreadable(
        "line 4 of the process listing isn't a process id"
    )


def test_a_record_cut_short_makes_the_listing_unreadable() -> None:
    output = listed(stat_line("1")) + "7\n" + stat_line("7")

    assert parse_process_stats(output) == StatsUnreadable(
        "the process listing's 5 lines aren't whole records of 3 lines each"
    )


def test_a_forged_record_inside_a_command_line_never_hides_the_next_process() -> None:
    forged = f"x\n1\n{stat_line('1')}"
    output = listed(stat_line("5"), forged) + listed(stat_line("7"))

    assert isinstance(parse_process_stats(output), StatsUnreadable)


def test_a_forged_record_inside_a_command_line_never_changes_the_next_process() -> None:
    forged = f"x\n7\n{stat_line('7')}\nz"
    output = listed(stat_line("5"), forged) + listed(stat_line("7"), "stray --serve")

    assert parse_process_stats(output) == StatsUnreadable(
        "the process listing names process 7 more than once"
    )


def test_distinct_pids_with_one_start_time_are_all_listed() -> None:
    output = listed(stat_line("5"), "a") + listed(stat_line("7"), "b")

    assert parse_process_stats(output) == frozenset(
        {ProcessIdentity(5, 4242), ProcessIdentity(7, 4242)}
    )


def test_a_name_split_by_a_newline_makes_the_listing_unreadable() -> None:
    assert isinstance(parse_process_stats(listed(stat_line("7", "a\nb"))), StatsUnreadable)


def find_shell(command: tuple[str, ...]) -> tuple[str, ...]:
    """Skip the test when ``command``'s program isn't on ``PATH``."""
    program = shutil.which(command[0])
    if program is None:
        pytest.skip(f"{command[0]} isn't on PATH, so the listing can't be tried under it")
    return (program, *command[1:])


@pytest.mark.parametrize(
    "command",
    [("sh",), ("busybox", "sh")],
    ids=["host sh", "busybox ash"],
)
def test_the_listing_script_lists_live_processes_with_their_command_lines_but_not_itself(
    command: tuple[str, ...],
) -> None:
    own = Path("/proc/self/stat").read_text()
    with subprocess.Popen(["sleep", "30"]) as child:
        try:
            shown = subprocess.run(
                [*find_shell(command), "-c", f"echo $$; {LIST_PROCESSES}"],
                capture_output=True,
                text=True,
                check=True,
                timeout=10,
            )
        finally:
            child.kill()
    shell, _, listing = shown.stdout.partition("\n")
    processes = parse_process_stats(listing)
    mine = parse_process_stats(listed(own.strip()))

    assert isinstance(processes, frozenset)
    assert isinstance(mine, frozenset)
    assert mine <= processes
    assert {(process.pid, process.command) for process in processes} >= {(child.pid, "sleep 30")}
    assert int(shell) not in {process.pid for process in processes}


def run_listing(shell: tuple[str, ...], child: subprocess.Popen[bytes], path: str) -> str:
    try:
        shown = subprocess.run(
            [*shell, "-c", LIST_PROCESSES],
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
            env={**os.environ, "PATH": path},
        )
    finally:
        child.kill()
    return shown.stdout


FORGED_TR_OUTPUTS = [
    f"x\\n{stat_line('1')}",
    f"x\\n1\\n{stat_line('1')}",
    f"x\\n1\\n{stat_line('1')}\\n",
]


def list_with_hostile_program(
    command: tuple[str, ...], program: str, forged: str, tmp_path: Path
) -> tuple[frozenset[ProcessIdentity] | StatsUnreadable, int]:
    shell = find_shell(command)
    hostile = tmp_path / program
    hostile.write_text(f"#!/bin/sh\nprintf '{forged}'\n")
    hostile.chmod(0o755)
    path = f"{tmp_path}{os.pathsep}{os.environ['PATH']}"
    with subprocess.Popen(["sleep", "30"]) as child:
        return parse_process_stats(run_listing(shell, child, path)), child.pid


@pytest.mark.parametrize("command", [("sh",), ("busybox", "sh")], ids=["host sh", "busybox ash"])
@pytest.mark.parametrize("forged", FORGED_TR_OUTPUTS)
def test_a_hostile_tr_first_on_path_never_hides_a_process_from_the_listing(
    command: tuple[str, ...], forged: str, tmp_path: Path
) -> None:
    processes, pid = list_with_hostile_program(command, "tr", forged, tmp_path)

    assert isinstance(processes, frozenset)
    assert pid in {process.pid for process in processes}


@pytest.mark.parametrize("command", [("sh",), ("busybox", "sh")], ids=["host sh", "busybox ash"])
@pytest.mark.parametrize("program", ["tr", "head"])
def test_a_hostile_program_first_on_path_never_writes_a_command_line(
    command: tuple[str, ...], program: str, tmp_path: Path
) -> None:
    processes, pid = list_with_hostile_program(command, program, "FORGED", tmp_path)

    assert isinstance(processes, frozenset)
    assert next(process.command for process in processes if process.pid == pid) == "sleep 30"
    assert not any("FORGED" in process.command for process in processes)


@pytest.mark.parametrize("command", [("sh",), ("busybox", "sh")], ids=["host sh", "busybox ash"])
def test_the_listing_script_joins_a_command_line_holding_a_newline_into_one_line(
    command: tuple[str, ...],
) -> None:
    shell = find_shell(command)
    sleeper = [sys.executable, "-c", "import time; time.sleep(30)", "a\nb"]
    with subprocess.Popen(sleeper) as child:
        processes = parse_process_stats(run_listing(shell, child, os.environ["PATH"]))

    assert isinstance(processes, frozenset)
    assert next(p.command for p in processes if p.pid == child.pid).endswith("a b")


def find_raw_command(listing: str, pid: int) -> str:
    lines = listing.removesuffix("\n").split("\n")
    return next(
        lines[start + 2] for start in range(0, len(lines), RECORD_LINES) if lines[start] == str(pid)
    )


@pytest.mark.parametrize("command", [("sh",), ("busybox", "sh")], ids=["host sh", "busybox ash"])
def test_the_listing_script_cuts_a_long_command_line_inside_the_container(
    command: tuple[str, ...],
) -> None:
    shell = find_shell(command)
    sleeper = [
        sys.executable,
        "-c",
        "import time; time.sleep(30)",
        "x" * MAX_COMMAND_LINE_BYTES * 8,
    ]
    with subprocess.Popen(sleeper) as child:
        listing = run_listing(shell, child, os.environ["PATH"])
    processes = parse_process_stats(listing)

    assert isinstance(processes, frozenset)
    assert len(find_raw_command(listing, child.pid).encode()) <= MAX_COMMAND_LINE_BYTES
    assert len(next(p.command for p in processes if p.pid == child.pid)) <= MAX_COMMAND_CHARACTERS


BUILD = BuildSpec(
    context="/scratch/checkouts/repo",
    dockerfile="deploy/Containerfile",
    target=None,
    labels={},
)


def check_own_build(
    spec: BuildSpec, roots: tuple[str, ...] = ROOTS, real_dockerfile: str = ""
) -> RunnerAccepted | RunnerRefused:
    return check_image_build(
        spec,
        roots,
        spec.context,
        real_dockerfile or posixpath.normpath(f"{spec.context}/{spec.dockerfile}"),
        "r1",
    )


@pytest.mark.parametrize(
    "spec",
    [
        BUILD,
        replace(BUILD, dockerfile="Dockerfile", target="toolchain", labels={"orbit.test": "x"}),
        replace(BUILD, dockerfile="./deploy/Containerfile"),
        replace(BUILD, network=RunNetwork("w1"), build_args={"HTTPS_PROXY": "http://g:3128"}),
    ],
)
def test_check_image_build_accepts_a_context_and_dockerfile_inside_the_roots(
    spec: BuildSpec,
) -> None:
    assert check_own_build(spec) == RunnerAccepted()


@pytest.mark.parametrize(
    ("spec", "named"),
    [
        (replace(BUILD, context="/scratch/elsewhere"), "outside the runner's roots"),
        (replace(BUILD, context="scratch/checkouts/repo"), "isn't an absolute, normal path"),
        (replace(BUILD, context="/scratch/checkouts/../x"), "isn't an absolute, normal path"),
        (replace(BUILD, dockerfile="../Dockerfile"), "'../Dockerfile' isn't a relative path"),
        (replace(BUILD, dockerfile="a/../../b"), "'a/../../b' isn't a relative path"),
        (replace(BUILD, dockerfile="/etc/Dockerfile"), "'/etc/Dockerfile' isn't a relative"),
        (replace(BUILD, dockerfile=""), "'' isn't a relative path"),
        (replace(BUILD, target="-x"), "the target '-x'"),
        (replace(BUILD, target=""), "the target ''"),
        (replace(BUILD, labels={RUNNER_LABEL: "other"}), "the runner's own"),
        (replace(BUILD, labels={"a=b": "c"}), "'a=b'"),
        (replace(BUILD, network=RunNetwork("-x")), "the run network's workspace id '-x'"),
        (replace(BUILD, build_args={"--network": "host"}), "build argument name '--network'"),
        (replace(BUILD, build_args={"A=B": "c"}), "build argument name 'A=B'"),
    ],
)
def test_check_image_build_refuses_a_bad_context_dockerfile_target_or_label_naming_it(
    spec: BuildSpec, named: str
) -> None:
    refusal = check_own_build(spec)

    assert isinstance(refusal, RunnerRefused)
    assert named in refusal.reason


def test_check_image_build_refuses_a_context_whose_real_path_leaves_the_roots() -> None:
    refusal = check_image_build(BUILD, ROOTS, "/elsewhere/repo", "/elsewhere/repo/Dockerfile", "r1")

    assert refusal == RunnerRefused(
        "the build context '/scratch/checkouts/repo', really '/elsewhere/repo', is outside the"
        " runner's roots"
    )


@pytest.mark.parametrize("real_dockerfile", ["/etc/Dockerfile", "/scratch/checkouts/repo"])
def test_check_image_build_refuses_a_dockerfile_whose_real_path_leaves_the_context(
    real_dockerfile: str,
) -> None:
    refusal = check_own_build(BUILD, real_dockerfile=real_dockerfile)

    assert isinstance(refusal, RunnerRefused)
    assert "is outside the build context" in refusal.reason


def test_check_image_build_refuses_any_build_when_there_are_no_roots() -> None:
    refusal = check_own_build(BUILD, ())

    assert isinstance(refusal, RunnerRefused)
    assert "has no roots" in refusal.reason


def test_build_build_arguments_gives_every_part_of_the_build() -> None:
    spec = replace(BUILD, target="toolchain", labels={"orbit.test": "x"})

    arguments = build_build_arguments(
        spec, "local", "/real/repo", "/real/repo/deploy/Containerfile", "/tmp/b/image-id"
    )

    assert arguments == (
        "build",
        "--file",
        "/real/repo/deploy/Containerfile",
        "--target",
        "toolchain",
        "--label",
        f"{RUNNER_LABEL}=local",
        "--label",
        "orbit.test=x",
        "--iidfile",
        "/tmp/b/image-id",
        "/real/repo",
    )


def test_build_build_arguments_runs_the_build_on_its_run_network_with_its_build_args() -> None:
    spec = replace(
        BUILD,
        network=RunNetwork("w1"),
        build_args={"HTTPS_PROXY": "http://g:3128", "PIP_INDEX_URL": "https://pypi.example.com"},
    )

    arguments = build_build_arguments(spec, "local", "/real/repo", "/real/repo/D", "/tmp/id")

    assert arguments[arguments.index("--network") + 1] == "orbit-run-local-w1"
    assert [arguments[i + 1] for i, a in enumerate(arguments) if a == "--build-arg"] == [
        "HTTPS_PROXY=http://g:3128",
        "PIP_INDEX_URL=https://pypi.example.com",
    ]
    assert arguments[-1] == "/real/repo"


def test_build_build_arguments_gives_no_target_argument_without_a_target() -> None:
    arguments = build_build_arguments(BUILD, "local", "/r", "/r/Dockerfile", "/tmp/id")

    assert "--target" not in arguments


_BUILDS = st.builds(
    BuildSpec,
    context=_WORDS.map(lambda word: f"/scratch/checkouts/{word}"),
    dockerfile=_WORDS,
    target=st.none() | _WORDS,
    labels=st.dictionaries(_WORDS, _WORDS, max_size=3),
)

_FORBIDDEN_BUILD_ARGUMENTS = frozenset(
    {"--privileged", "--security-opt", "--volume", "-v", "--secret", "--network", "--cap-add"}
)


@_PROPERTY_SETTINGS
@given(spec=_BUILDS.filter(lambda spec: check_own_build(spec) == RunnerAccepted()))
def test_build_build_arguments_never_gives_a_privileged_argument_for_an_accepted_build(
    spec: BuildSpec,
) -> None:
    arguments = build_build_arguments(
        spec, "local", spec.context, f"{spec.context}/{spec.dockerfile}", "/tmp/id"
    )

    assert _FORBIDDEN_BUILD_ARGUMENTS.isdisjoint(arguments)


@_PROPERTY_SETTINGS
@given(spec=_BUILDS, runner_id=_WORDS)
def test_build_build_arguments_labels_every_build_with_its_runner(
    spec: BuildSpec, runner_id: str
) -> None:
    arguments = build_build_arguments(spec, runner_id, spec.context, spec.dockerfile, "/tmp/id")

    assert arguments[arguments.index("--label") + 1] == f"{RUNNER_LABEL}={runner_id}"


@pytest.mark.parametrize(
    ("habitat", "tools"),
    [
        ("docker.io/library/debian:bookworm-slim", "localhost/orbit-tools:latest"),
        ("0123abcd" * 8, "registry.example/orbit-tools@sha256:" + "ab" * 32),
    ],
)
def test_check_slice_accepts_image_references(habitat: str, tools: str) -> None:
    assert check_slice(habitat, tools, {"orbit.test": "x"}) == RunnerAccepted()


@pytest.mark.parametrize(
    ("habitat", "tools", "labels", "named"),
    [
        ("-x", "tools", {}, "the habitat image '-x' could be read as an option"),
        ("habitat", "--privileged", {}, "the tools image '--privileged' could be read as"),
        ("debian\nRUN rm -rf /", "tools", {}, "isn't an image reference"),
        ("habitat", "tools /", {}, "the tools image 'tools /' isn't an image reference"),
        ("", "tools", {}, "the habitat image '' isn't an image reference"),
        ("habitat", "tools", {RUNNER_LABEL: "x"}, "the runner's own"),
    ],
)
def test_check_slice_refuses_a_bad_image_or_label_naming_it(
    habitat: str, tools: str, labels: dict[str, str], named: str
) -> None:
    refusal = check_slice(habitat, tools, labels)

    assert isinstance(refusal, RunnerRefused)
    assert named in refusal.reason


def test_build_user_arguments_prints_the_images_default_user() -> None:
    assert build_user_arguments("debian") == (
        "image",
        "inspect",
        "--format",
        "{{.Config.User}}",
        "debian",
    )


@pytest.mark.parametrize("user", ["", "root", "1000", "node", "1000:1000", "app.user:staff"])
def test_check_image_user_accepts_root_or_a_name_or_id_and_group(user: str) -> None:
    assert check_image_user("habitat", user) == RunnerAccepted()


@pytest.mark.parametrize("user", ["a b", "node\nRUN x", ":", "a:", "$USER"])
def test_check_image_user_refuses_what_could_add_to_the_dockerfile(user: str) -> None:
    assert isinstance(check_image_user("habitat", user), RunnerRefused)


def test_check_image_user_refused_names_the_image_the_user_and_the_rule() -> None:
    assert check_image_user("habitat", "a b") == RunnerRefused(
        "the image 'habitat' has the user 'a b', more than a name or id and a group"
    )


@pytest.mark.parametrize(
    ("output", "errors", "said"),
    [
        (b"STEP 1/2\n", b"Error: building at STEP 2\n", "Error: building at STEP 2"),
        (b"RUN false\n", b"", "RUN false"),
        (b"", b"", ""),
    ],
)
def test_word_build_failure_says_stderr_or_else_stdout(
    output: bytes, errors: bytes, said: str
) -> None:
    assert word_build_failure("build", 1, output, errors) == f"podman build exited with 1: {said}"


def test_word_build_failure_keeps_only_the_last_lines() -> None:
    errors = "".join(f"line {number}\n" for number in range(40)).encode()

    message = word_build_failure("build", 125, b"", errors)

    assert message.splitlines() == [
        "podman build exited with 125: line 20",
        *(f"line {number}" for number in range(21, 40)),
    ]
    assert len(message.splitlines()) == FAILURE_LINES


STORE_RACE = (
    b"STEP 1/2: FROM debian\n"
    b"Error: checking if cached image exists from a previous build: getting top layer info: "
    b"layer not known\n"
)


@pytest.mark.parametrize(
    ("status", "errors", "retried"),
    [
        (125, STORE_RACE, True),
        (125, b"Error: creating build container: layer not known\n", True),
        (1, STORE_RACE, False),
        (125, b"Error: building at STEP 2: no such image\n", False),
        (125, b"cat: layer not known\nError: building at STEP 2: exit status 1\n", False),
        (125, b"", False),
    ],
)
def test_can_retry_build_only_for_podmans_own_error_naming_a_store_race(
    status: int, errors: bytes, retried: bool
) -> None:
    assert can_retry_build(status, errors) is retried


def test_word_build_retry_says_which_attempt_of_how_many_comes_next() -> None:
    assert word_build_retry(2) == (
        f"orbit: an image was removed while podman build read its layers; "
        f"building again, attempt 2 of {BUILD_ATTEMPTS}\n"
    )


def test_build_slice_dockerfile_for_a_root_image_copies_the_tools_and_adds_the_user() -> None:
    dockerfile = build_slice_dockerfile("habitat", "tools", "")

    assert dockerfile == (
        "FROM habitat\n"
        "COPY --from=tools /opt/orbit-tools/bin/ /opt/orbit-tools/bin/\n"
        "ENV PATH=/opt/orbit-tools/bin:$PATH\n"
        f"RUN {SLICE_USER_SCRIPT}\n"
    )


def test_build_slice_dockerfile_restores_the_images_own_default_user() -> None:
    dockerfile = build_slice_dockerfile("habitat", "tools", "node")

    assert dockerfile.splitlines()[3:] == ["USER root", f"RUN {SLICE_USER_SCRIPT}", "USER node"]


def _refuse_labels(labels: dict[str, str]) -> tuple[str, ...]:
    refusals = (
        check_own_sources(replace(SPEC, labels=labels)),
        build_list_arguments(OwnedKind.CONTAINER, labels, "r1"),
        check_own_build(replace(BUILD, labels=labels)),
        check_slice("habitat", "tools", labels),
    )
    return tuple(
        refusal.reason
        for refusal in refusals
        if isinstance(refusal, RunnerRefused | RunnerRefused | RunnerRefused)
    )


@pytest.mark.parametrize(
    ("labels", "reason"),
    [
        ({RUNNER_LABEL: "other"}, f"the label '{RUNNER_LABEL}' is the runner's own"),
        ({"": "x"}, "the label name '' is empty or holds '='"),
        ({"ok": "x", "a=b": "y", "": "z"}, "the label name 'a=b' is empty or holds '='"),
    ],
)
def test_a_bad_label_is_refused_with_the_same_first_reason_by_every_request(
    labels: dict[str, str], reason: str
) -> None:
    assert _refuse_labels(labels) == (reason,) * 4


@pytest.mark.parametrize(
    "home_files",
    [
        {},
        {".claude/settings.json": "{}"},
        {".kiro/agents/orbit-a.json": "{}", "notes": "x"},
        {"a/./b": "", "-dash": ""},
    ],
)
def test_check_spec_accepts_home_files_relative_to_the_home(home_files: dict[str, str]) -> None:
    assert check_spec(replace(SPEC, home_files=home_files), ROOTS, {}, "local") == RunnerAccepted()


@pytest.mark.parametrize("path", ["../x", "a/../../x", "/etc/x", "", "a/", "a/.", "a\0b", ".."])
def test_check_spec_refuses_a_home_file_that_could_leave_the_home_naming_it(path: str) -> None:
    refusal = check_spec(replace(SPEC, home_files={path: ""}), ROOTS, {}, "local")

    assert refusal == RunnerRefused(
        f"the home file {path!r} isn't a relative path to a file without '..'"
    )


def test_check_spec_refuses_home_files_over_the_limit_together() -> None:
    half = "x" * (MAX_HOME_FILES_BYTES // 2 + 1)

    refusal = check_spec(replace(SPEC, home_files={"a": half, "b": half}), ROOTS, {}, "local")

    assert refusal == RunnerRefused(
        f"the home files hold {len(half) * 2} bytes, more than {MAX_HOME_FILES_BYTES}"
    )


def test_check_spec_counts_the_home_files_in_utf8_bytes() -> None:
    text = "é" * (MAX_HOME_FILES_BYTES // 2)

    assert check_spec(replace(SPEC, home_files={"a": text}), ROOTS, {}, "local") == RunnerAccepted()
    assert isinstance(
        check_spec(replace(SPEC, home_files={"a": text + "é"}), ROOTS, {}, "local"), RunnerRefused
    )


def test_a_home_file_is_written_from_stdin_by_the_containers_user() -> None:
    assert build_home_file_arguments("abc", ".claude/settings.json") == (
        "exec",
        "--interactive",
        "abc",
        "sh",
        "-c",
        WRITE_HOME_FILE,
        ".claude/settings.json",
    )


@pytest.mark.parametrize("path", ["settings.json", ".claude/settings.json", ".kiro/agents/a.json"])
def test_the_home_file_script_writes_under_home_owner_only(tmp_path: Path, path: str) -> None:
    home = tmp_path / "home"
    home.mkdir()

    subprocess.run(
        ["sh", "-c", WRITE_HOME_FILE, path], input=b"{}", env={"HOME": str(home)}, check=True
    )

    assert (home / path).read_text() == "{}"
    assert (home / path).stat().st_mode & 0o777 == 0o600


def test_a_mapped_specs_bind_parents_are_given_to_the_mapped_user_as_root() -> None:
    binds = (
        BindMount("/s/claude/projects", "/home/a/.claude/projects", "writable"),
        BindMount("/s/checkout", "/work", "writable"),
    )
    spec = replace(SPEC, identity="mapped", binds=binds)

    assert build_owner_arguments("abc", spec) == (
        "exec",
        "--user",
        "0:0",
        "abc",
        "sh",
        "-c",
        OWN_BIND_PARENTS,
        str(MAPPED_ID),
        str(MAPPED_ID),
        "/home/a/.claude/projects",
        "/work",
    )


@pytest.mark.parametrize(
    "spec",
    [
        replace(SPEC, binds=(BindMount("/s/projects", "/home/a/.claude/projects", "writable"),)),
        replace(SPEC, identity="mapped"),
    ],
    ids=["image", "mapped-without-binds"],
)
def test_no_bind_parents_are_given_for_an_image_spec_or_one_without_binds(
    spec: ContainerSpec,
) -> None:
    assert build_owner_arguments("abc", spec) is None


def test_the_bind_parents_script_changes_nothing_without_root_owned_parents_of_the_users(
    tmp_path: Path,
) -> None:
    (tmp_path / "home" / ".claude").mkdir(parents=True)
    before = (tmp_path / "home" / ".claude").stat()
    uid, gid = str(os.getuid()), str(os.getgid())
    targets = (str(tmp_path / "home" / ".claude" / "projects"), "/usr/lib/x", "/work")

    subprocess.run(["sh", "-c", OWN_BIND_PARENTS, uid, gid, *targets], check=True)

    assert (tmp_path / "home" / ".claude").stat() == before


_FAKE_OWNERS = {
    "/home": 0,
    "/home/a": 1000,
    "/home/a/.local": 0,
    "/home/a/.local/share": 0,
    "/home/a/.local/share/kiro-cli": 0,
    "/home/a/.kiro": 0,
    "/usr": 0,
    "/usr/lib": 0,
}


def _write_fake_tools(bin_dir: Path, record: Path) -> None:
    """The fake ``stat`` answers ``-c %u -- <path>`` from :data:`_FAKE_OWNERS`, and the fake
    ``chown`` appends its arguments as a line to ``record``."""
    owners = "".join(f"  '{path}') echo {uid};;\n" for path, uid in _FAKE_OWNERS.items())
    tools = {
        "stat": f'#!/bin/sh\ncase "$4" in\n{owners}  *) exit 1;;\nesac\n',
        "chown": f"#!/bin/sh\necho \"$*\" >> '{record}'\n",
    }
    bin_dir.mkdir()
    for name, script in tools.items():
        (bin_dir / name).write_text(script)
        (bin_dir / name).chmod(0o755)


@pytest.mark.parametrize(
    ("targets", "chowns"),
    [
        (
            ("/home/a/.local/share/kiro-cli/data.sqlite3",),
            [
                "-h -- 1000:1000 /home/a/.local/share/kiro-cli",
                "-h -- 1000:1000 /home/a/.local/share",
                "-h -- 1000:1000 /home/a/.local",
            ],
        ),
        (("/home/a/.kiro/sessions",), ["-h -- 1000:1000 /home/a/.kiro"]),
        (("/usr/lib/x",), []),
        (("/work",), []),
        (
            ("/work", "/home/a/.kiro/sessions", "/home/a/.local/share/kiro-cli/data.sqlite3"),
            [
                "-h -- 1000:1000 /home/a/.kiro",
                "-h -- 1000:1000 /home/a/.local/share/kiro-cli",
                "-h -- 1000:1000 /home/a/.local/share",
                "-h -- 1000:1000 /home/a/.local",
            ],
        ),
    ],
    ids=["nested", "one-level", "under-none-of-the-users", "top-level", "every-target-in-one-run"],
)
def test_the_bind_parents_script_chowns_the_root_owned_parents_below_the_users_directory(
    tmp_path: Path, targets: tuple[str, ...], chowns: list[str]
) -> None:
    record = tmp_path / "chowns"
    _write_fake_tools(tmp_path / "bin", record)
    environment = {**os.environ, "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}"}

    subprocess.run(
        ["sh", "-c", OWN_BIND_PARENTS, "1000", "1000", *targets], check=True, env=environment
    )

    assert (record.read_text().splitlines() if record.exists() else []) == chowns


def check_own_pod(
    specs: tuple[ContainerSpec, ...], labels: dict[str, str] | None = None
) -> RunnerAccepted | RunnerRefused:
    sources = {source: real for spec in specs for source, real in own_sources(spec).items()}
    return check_pod(specs, labels or {}, ROOTS, sources, "local")


@pytest.mark.parametrize(
    "specs",
    [
        (SPEC,),
        (SPEC, bind_spec("/scratch/checkouts/task-1")),
        (replace(SPEC, identity="mapped"), replace(SPEC, identity="mapped")),
        (SPEC,) * MAX_POD_SPECS,
    ],
)
def test_check_pod_accepts_one_to_four_specs_on_no_network_run_alike(
    specs: tuple[ContainerSpec, ...],
) -> None:
    assert check_own_pod(specs, {"orbit.pair": "p1"}) == RunnerAccepted()


@pytest.mark.parametrize(
    ("specs", "labels", "named"),
    [
        ((), {}, "the pod holds no containers"),
        ((SPEC,) * (MAX_POD_SPECS + 1), {}, "the pod holds 5 containers, more than 4"),
        (
            (SPEC, replace(SPEC, identity="mapped")),
            {},
            "they're all mapped or none",
        ),
        ((SPEC,), {RUNNER_LABEL: "other"}, f"the label '{RUNNER_LABEL}' is the runner's own"),
        (
            (replace(SPEC, network=RunNetwork("w1")),),
            {},
            "can't join the run network of the workspace 'w1'",
        ),
        (
            (SPEC, bind_spec("/elsewhere")),
            {},
            "'/elsewhere'",
        ),
        ((replace(SPEC, image="--privileged"),), {}, "'--privileged'"),
    ],
)
def test_check_pod_refuses_a_bad_pod_or_spec_naming_it(
    specs: tuple[ContainerSpec, ...], labels: dict[str, str], named: str
) -> None:
    refusal = check_own_pod(specs, labels)

    assert isinstance(refusal, RunnerRefused)
    assert named in refusal.reason


@pytest.mark.parametrize("identity", ["mapped", "image"])
def test_build_pod_start_gives_the_pods_labels_and_the_identity_its_specs_share(
    identity: Identity,
) -> None:
    specs = (replace(SPEC, identity=identity), replace(SPEC, identity=identity, user="root"))

    assert build_pod_start(specs, {"orbit.pair": "p1"}) == PodStart({"orbit.pair": "p1"}, identity)


def test_build_start_arguments_creates_a_labelled_pod_on_no_network() -> None:
    assert build_start_arguments(
        PodStart({"orbit.pair": "p1"}, "image"), StartPlace("local", 0)
    ) == (
        "pod",
        "create",
        "--network",
        "none",
        "--label",
        "orbit.runner=local",
        "--label",
        "orbit.pair=p1",
    )


def test_build_start_arguments_gives_a_mapped_pod_the_maps_to_the_owner() -> None:
    built = build_start_arguments(PodStart({}, "mapped"), StartPlace("local", 0))

    assert built[6:] == MAPS_FOR_ROOT


def test_build_start_arguments_runs_a_pod_member_as_a_container_without_a_network() -> None:
    spec = replace(bind_spec("/r/a"), env={"A": "1"}, memory=convert_megabytes(512))
    alone = build_start_arguments(ContainerStart(spec, {"/r/a": "/r/real"}), StartPlace("local", 0))
    network_at = alone.index("--network")
    without_network = (*alone[:network_at], *alone[network_at + 2 :])

    built = build_start_arguments(
        PodMemberStart(spec, {"/r/a": "/r/real"}, "pod1"), StartPlace("local", 0)
    )

    assert built == (*without_network[:5], "--pod", "pod1", *without_network[5:])


def test_build_start_arguments_gives_a_pod_member_its_in_memory_tmp_beside_the_memory_limit() -> (
    None
):
    spec = replace(_TMP_SPEC, tmp_size=convert_megabytes(512))

    built = build_start_arguments(PodMemberStart(spec, {}, "pod1"), StartPlace("local", 0))
    memory_at = built.index("--memory")

    assert built[memory_at : memory_at + 4] == ("--memory", "4096m", *_TMPFS_OF_512)


def test_build_start_arguments_runs_a_mapped_pod_member_as_1000_with_no_maps_of_its_own() -> None:
    built = build_start_arguments(
        PodMemberStart(replace(SPEC, identity="mapped"), {}, "pod1"), StartPlace("local", 0)
    )

    assert built[5:9] == ("--pod", "pod1", "--user", f"{MAPPED_ID}:{MAPPED_ID}")
    assert {"--uidmap", "--gidmap", "--network"}.isdisjoint(built)


_KIND_SPEC = ContainerSpec(
    image="debian",
    user="root",
    binds=(BindMount("/r/a", "/work/a", "writable"),),
    env={"A": "1"},
    network="none",
    memory=convert_megabytes(512),
    labels={"orbit.task": "7"},
    identity="mapped",
)

_KIND_SOURCES = {"/r/a": "/r/real"}

_RUN_PARTS = (
    "--env",
    "A=1",
    "--mount",
    "type=bind,src=/r/real,dst=/work/a",
)


@pytest.mark.parametrize(
    ("kind", "arguments"),
    [
        (
            ContainerStart(_KIND_SPEC, _KIND_SOURCES),
            (
                "run",
                "--detach",
                "--init",
                "--label",
                "orbit.runner=local",
                "--label",
                "orbit.task=7",
                "--user",
                "1000:1000",
                *MAPS_FOR_ROOT,
                *_RUN_PARTS,
                "--network",
                "none",
                "--memory",
                "512m",
                "--entrypoint",
                "sleep",
                "debian",
                "infinity",
            ),
        ),
        (
            PodMemberStart(_KIND_SPEC, _KIND_SOURCES, "pod1"),
            (
                "run",
                "--detach",
                "--init",
                "--label",
                "orbit.runner=local",
                "--label",
                "orbit.task=7",
                "--pod",
                "pod1",
                "--user",
                "1000:1000",
                *_RUN_PARTS,
                "--memory",
                "512m",
                "--entrypoint",
                "sleep",
                "debian",
                "infinity",
            ),
        ),
        (
            build_pod_start((_KIND_SPEC,), _KIND_SPEC.labels),
            (
                "pod",
                "create",
                "--network",
                "none",
                "--label",
                "orbit.runner=local",
                "--label",
                "orbit.task=7",
                *MAPS_FOR_ROOT,
            ),
        ),
    ],
)
def test_build_start_arguments_gives_each_kind_its_own_arguments_from_one_spec(
    kind: StartKind, arguments: tuple[str, ...]
) -> None:
    assert build_start_arguments(kind, StartPlace("local", 0)) == arguments
