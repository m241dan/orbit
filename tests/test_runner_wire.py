from dataclasses import fields
from typing import Literal

import pytest
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from orbit.agent.application.ports import ContainerInfo
from orbit.agent.domain.containers import BindMount, RunNetwork
from orbit.agent.domain.runner_rules import MAX_COMMAND_CHARACTERS
from orbit.agent.external.runner_wire import (
    AddSliceRequest,
    BuildRequest,
    BuiltFrame,
    CapacityFrame,
    CapacityRequest,
    ConfigureRegistriesRequest,
    ContainersFrame,
    DoneFrame,
    ExecRequest,
    ExitedFrame,
    GatewayFrame,
    GatewayRequest,
    MemoryUseFrame,
    MemoryUseRequest,
    ProcessesFrame,
    ProcessesRequest,
    RefusedFrame,
    RemovedFrame,
    RemoveImagesRequest,
    RemoveNetworkRequest,
    SignalFrame,
    StartPodRequest,
    StartRequest,
    StdinFrame,
    StdoutFrame,
    WatchingFrame,
    WireProcess,
    WireSpec,
    describe_invalid,
    encode_frame,
    is_refused_for_memory_watch,
    is_refused_for_parents,
    parse_client_frame,
    parse_request,
    parse_runner_frame,
)


def test_a_runner_frame_survives_the_wire() -> None:
    frames = [StdoutFrame(data=b"\x00hi\xff"), ExitedFrame(status=3)]

    assert [parse_runner_frame(encode_frame(frame)) for frame in frames] == frames


def test_an_exited_frame_without_an_ending_reads_as_exited() -> None:
    assert parse_runner_frame(b'{"frame": "exited", "status": 137}') == ExitedFrame(
        status=137, ending="exited"
    )


def test_an_exited_frame_killed_for_memory_survives_the_wire_with_its_ending() -> None:
    frame = ExitedFrame(status=137, ending="killed_for_memory")
    line = encode_frame(frame)

    assert line == b'{"frame":"exited","status":137,"ending":"killed_for_memory"}\n'
    assert parse_runner_frame(line) == frame


def test_a_plain_exited_frame_leaves_its_ending_off_the_wire() -> None:
    assert encode_frame(ExitedFrame(status=0)) == b'{"frame":"exited","status":0}\n'


def test_an_exited_frame_with_an_unknown_ending_is_refused() -> None:
    with pytest.raises(ValidationError):
        parse_runner_frame(b'{"frame": "exited", "status": 9, "ending": "vanished"}')


def test_an_unwatched_exec_request_leaves_its_memory_watch_off_the_wire() -> None:
    request = ExecRequest(request="exec", container_id="c1", command=("true",), cwd="/")

    assert b"memory_watch" not in encode_frame(request)
    assert parse_request(encode_frame(request)) == request


def test_a_watched_exec_request_survives_the_wire_with_its_memory_watch() -> None:
    request = ExecRequest(
        request="exec", container_id="c1", command=("true",), cwd="/", memory_watch="watched"
    )
    line = encode_frame(request)

    assert b'"memory_watch":"watched"' in line
    assert parse_request(line) == request


class OlderExecRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    request: Literal["exec"]
    container_id: str
    command: tuple[str, ...]
    cwd: str
    env: dict[str, str] = Field(default_factory=dict)


def test_a_runner_a_version_older_refuses_a_watched_exec_for_its_memory_watch() -> None:
    request = ExecRequest(
        request="exec", container_id="c1", command=("true",), cwd="/", memory_watch="watched"
    )
    with pytest.raises(ValidationError) as raised:
        OlderExecRequest.model_validate_json(encode_frame(request), strict=False)

    assert is_refused_for_memory_watch(describe_invalid(raised.value))


@pytest.mark.parametrize(
    "reason",
    [
        "memory_watch: Input should be 'watched' or 'unwatched'",
        "env: Extra inputs are not permitted",
        "cwd: the path isn't absolute",
        "",
    ],
)
def test_a_refusal_for_anything_else_isnt_one_for_the_memory_watch(reason: str) -> None:
    assert not is_refused_for_memory_watch(reason)


def test_a_watching_frame_survives_the_wire() -> None:
    assert parse_runner_frame(encode_frame(WatchingFrame())) == WatchingFrame()


def test_bytes_go_on_the_wire_as_base64() -> None:
    assert encode_frame(StdoutFrame(data=b"hi")) == b'{"frame":"stdout","data":"aGk="}\n'


def test_a_line_that_isnt_a_runner_frame_raises() -> None:
    with pytest.raises(ValidationError):
        parse_runner_frame(b'{"frame": "started"}')


def test_a_start_request_fills_in_what_it_leaves_out() -> None:
    line = b'{"request": "start", "image": "debian", "user": "root", "network": "none"}'

    assert parse_request(line) == StartRequest(
        request="start", image="debian", user="root", network="none"
    )


def test_a_start_request_names_a_run_network_by_its_workspace() -> None:
    line = b'{"request": "start", "image": "d", "user": "r", "network": {"workspace_id": "w1"}}'

    request = parse_request(line)

    assert isinstance(request, StartRequest)
    assert request.network == RunNetwork("w1")


START_LINE = (
    b'{"image":"d","user":"r",'
    b'"binds":[{"source":"/s","target":"/t","mode":"writable"}],"env":{},'
    b'"network":{"workspace_id":"w1"},"memory_mb":null,"labels":{},"identity":"image",'
    b'"home_files":{},"kind":"other","test_access":"none","request":"start"}\n'
)


def test_a_start_request_without_an_in_memory_tmp_encodes_no_tmp_key() -> None:
    request = StartRequest(
        request="start",
        image="d",
        user="r",
        binds=(BindMount("/s", "/t", "writable"),),
        network=RunNetwork("w1"),
        tmp_mb=None,
    )

    assert encode_frame(request) == START_LINE


def test_a_start_pod_request_encodes_no_tmp_key_for_a_member_without_one() -> None:
    request = StartPodRequest(
        request="start_pod", specs=(WireSpec(image="d", user="r", network="none"),)
    )

    assert b"tmp_mb" not in encode_frame(request)


def test_a_start_request_with_an_in_memory_tmp_encodes_it_and_reads_it_back() -> None:
    request = StartRequest(
        request="start", image="d", user="r", network="none", kind="check", tmp_mb=512
    )

    line = encode_frame(request)

    assert b'"tmp_mb":512' in line
    assert parse_request(line) == request


CONTAINERS_LINE = (
    b'{"frame":"containers","containers":'
    b'[{"id":"c1","image":"debian","labels":{"orbit.runner":"r1"},"state":"running"}]}\n'
)


def test_a_start_with_binds_and_a_run_network_encodes_to_the_wire_json_and_back() -> None:
    request = StartRequest(
        request="start",
        image="d",
        user="r",
        binds=(BindMount("/s", "/t", "writable"),),
        network=RunNetwork("w1"),
    )

    assert encode_frame(request) == START_LINE
    assert parse_request(START_LINE) == request


def test_a_container_listing_encodes_to_the_wire_json_and_back() -> None:
    frame = ContainersFrame(
        containers=(ContainerInfo("c1", "debian", {"orbit.runner": "r1"}, "running"),)
    )

    assert encode_frame(frame) == CONTAINERS_LINE
    assert parse_runner_frame(CONTAINERS_LINE) == frame


@pytest.mark.parametrize(
    "value",
    [
        b'{"source": "/s", "target": "/t", "mode": "writable", "privileged": true}',
        b'{"source": "/s", "target": "/t", "mode": 1}',
        b'{"source": "/s", "target": 2, "mode": "writable"}',
        b'{"source": "/s", "target": "/t"}',
    ],
)
def test_a_start_with_a_bad_bind_is_refused(value: bytes) -> None:
    line = b'{"request": "start", "image": "d", "user": "r", "network": "none", "binds": [%s]}'

    refused = parse_request(line % value)

    assert isinstance(refused, RefusedFrame)
    assert refused.reason.startswith("start.binds.0")


@pytest.mark.parametrize(
    "network",
    [b'{"workspace_id": "w1", "name": "host"}', b'{"workspace_id": 1}', b"{}"],
)
def test_a_start_with_a_bad_run_network_is_refused(network: bytes) -> None:
    line = b'{"request": "start", "image": "d", "user": "r", "network": %s}' % network

    refused = parse_request(line)

    assert isinstance(refused, RefusedFrame)
    assert refused.reason.startswith("start.network")


@pytest.mark.parametrize(
    "network",
    [b'{"workspace_id": "w1", "name": "host"}', b'{"workspace_id": 1}', b"{}"],
)
def test_a_build_with_a_bad_run_network_is_refused(network: bytes) -> None:
    line = b'{"request": "build", "context": "/c", "dockerfile": "D", "network": %s}' % network

    refused = parse_request(line)

    assert isinstance(refused, RefusedFrame)
    assert refused.reason.startswith("build.network")


@pytest.mark.parametrize(
    "container",
    [
        b'{"id": "c1", "image": "d", "labels": {}, "state": "running", "extra": "x"}',
        b'{"id": "c1", "image": "d", "labels": {"a": 1}, "state": "running"}',
        b'{"id": "c1", "image": "d", "labels": [], "state": "running"}',
        b'{"id": "c1", "image": "d", "labels": {}}',
    ],
)
def test_a_container_listing_with_a_bad_container_raises(container: bytes) -> None:
    with pytest.raises(ValidationError):
        parse_runner_frame(b'{"frame": "containers", "containers": [%s]}' % container)


def test_the_wire_dataclasses_have_exactly_the_fields_a_client_may_set() -> None:
    kinds = (BindMount, RunNetwork, ContainerInfo)

    assert [tuple(field.name for field in fields(kind)) for kind in kinds] == [
        ("source", "target", "mode"),
        ("workspace_id",),
        ("id", "image", "labels", "state"),
    ]


@pytest.mark.parametrize("network", [b'"open"', b'"host"', b'"orbit-run-w1"', b'{"name": "w1"}'])
def test_a_start_request_naming_any_other_network_is_refused(network: bytes) -> None:
    line = b'{"request": "start", "image": "d", "user": "r", "network": %s}' % network

    refused = parse_request(line)

    assert isinstance(refused, RefusedFrame)
    assert refused.reason.startswith("start.network")


def test_a_gateway_request_and_its_answer_survive_the_wire() -> None:
    request = GatewayRequest(
        request="gateway",
        upstream_host="orbit",
        upstream_port=18779,
        workspace_id="w1",
        allowed=("api.anthropic.com",),
        report_token="token",
    )
    answer = GatewayFrame(url="http://orbit-gateway-local:8080/mcp")

    assert parse_request(encode_frame(request)) == request
    assert parse_runner_frame(encode_frame(answer)) == answer


def test_a_start_request_carries_its_identity_and_defaults_to_the_images() -> None:
    line = b'{"request": "start", "image": "d", "user": "r", "network": "none", "identity": "%s"}'

    mapped = parse_request(line % b"mapped")
    image = parse_request(b'{"request": "start", "image": "d", "user": "r", "network": "none"}')

    assert isinstance(mapped, StartRequest)
    assert mapped.identity == "mapped"
    assert isinstance(image, StartRequest)
    assert image.identity == "image"


def test_a_start_request_carries_its_home_files_and_defaults_to_none() -> None:
    line = (
        b'{"request": "start", "image": "d", "user": "r", "network": "none",'
        b' "home_files": {".claude/settings.json": "{}"}}'
    )

    given = parse_request(line)
    absent = parse_request(b'{"request": "start", "image": "d", "user": "r", "network": "none"}')

    assert isinstance(given, StartRequest)
    assert given.home_files == {".claude/settings.json": "{}"}
    assert isinstance(absent, StartRequest)
    assert absent.home_files == {}


def test_a_start_request_carries_its_kind_and_test_access_and_defaults_to_neither() -> None:
    line = (
        b'{"request": "start", "image": "d", "user": "r", "network": "none",'
        b' "kind": "check", "test_access": "test-podman"}'
    )

    given = parse_request(line)
    absent = parse_request(b'{"request": "start", "image": "d", "user": "r", "network": "none"}')

    assert isinstance(given, StartRequest)
    assert (given.kind, given.test_access) == ("check", "test-podman")
    assert isinstance(absent, StartRequest)
    assert (absent.kind, absent.test_access) == ("other", "none")


@pytest.mark.parametrize(
    ("line", "named"),
    [
        (
            b'{"request": "start", "image": "d", "user": "r", "network": "none", "cpus": 1.5}',
            "cpus",
        ),
        (
            b'{"request": "start", "image": "d", "user": "r", "network": "none", "memory_mb": "1"}',
            "memory_mb",
        ),
        (b'{"request": "stop", "container_id": "a", "binds": []}', "binds"),
        (b'{"request": "processes", "container_id": "a", "labels": {}}', "labels"),
        (
            b'{"request": "start", "image": "d", "user": "r", "network": "none",'
            b' "identity": "mapped", "uidmap": ["0:0:1"]}',
            "uidmap",
        ),
    ],
)
def test_a_request_with_a_field_out_of_bounds_is_refused_naming_it(line: bytes, named: str) -> None:
    refused = parse_request(line)

    assert isinstance(refused, RefusedFrame)
    assert named in refused.reason


def test_a_stdin_frame_carries_its_bytes() -> None:
    assert parse_client_frame(b'{"frame": "stdin", "data": "aGk="}') == StdinFrame(
        frame="stdin", data=b"hi"
    )


def test_a_stdin_frame_whose_data_isnt_a_string_is_refused() -> None:
    refused = parse_client_frame(b'{"frame": "stdin", "data": 1}')

    assert refused == RefusedFrame(reason="stdin.data: Value error, isn't a base64 string")


def test_a_signal_frame_carries_a_forwarded_signal() -> None:
    assert parse_client_frame(b'{"frame": "signal", "number": 15}') == SignalFrame(
        frame="signal", number=15
    )


def test_a_signal_frame_for_a_signal_the_relay_doesnt_forward_is_refused_naming_it() -> None:
    refused = parse_client_frame(b'{"frame": "signal", "number": 19}')

    assert refused == RefusedFrame(
        reason="signal.number: Value error,"
        " the signal 19 isn't one the runner forwards (1, 2, 3, 10, 12, 15)"
    )


def test_a_built_frame_survives_the_wire() -> None:
    frame = BuiltFrame(image_id="abc123")

    assert parse_runner_frame(encode_frame(frame)) == frame


def test_build_and_add_slice_requests_fill_in_what_they_leave_out() -> None:
    build = b'{"request": "build", "context": "/c", "dockerfile": "Dockerfile"}'
    add_slice = b'{"request": "add_slice", "habitat_image": "h", "tools_image": "t"}'

    assert (parse_request(build), parse_request(add_slice)) == (
        BuildRequest(request="build", context="/c", dockerfile="Dockerfile"),
        AddSliceRequest(request="add_slice", habitat_image="h", tools_image="t"),
    )


def test_a_processes_request_names_its_container() -> None:
    request = parse_request(b'{"request": "processes", "container_id": "c1"}')

    assert request == ProcessesRequest(request="processes", container_id="c1", parents="unlisted")


class OlderProcessesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    request: Literal["processes"]
    container_id: str


def test_a_processes_request_without_parents_leaves_them_off_for_a_runner_a_version_older() -> None:
    line = encode_frame(ProcessesRequest(request="processes", container_id="c1"))

    assert b"parents" not in line
    assert OlderProcessesRequest.model_validate_json(line, strict=False).container_id == "c1"


def test_a_processes_request_asking_for_parents_survives_the_wire() -> None:
    request = ProcessesRequest(request="processes", container_id="c1", parents="listed")
    line = encode_frame(request)

    assert b'"parents":"listed"' in line
    assert parse_request(line) == request


@pytest.mark.parametrize(
    "reason",
    [
        "processes.parents: Input should be 'unlisted' or 'listed'",
        "memory_watch: Extra inputs are not permitted",
        "processes.container_id: Field required",
        "",
    ],
)
def test_a_refusal_for_anything_else_isnt_one_for_the_parents(reason: str) -> None:
    assert not is_refused_for_parents(reason)


def test_a_processes_frame_survives_the_wire() -> None:
    frame = ProcessesFrame(
        processes=(WireProcess(pid=1, start_ticks=500, command="python -m http.server 8000"),)
    )

    assert parse_runner_frame(encode_frame(frame)) == frame


def test_a_process_without_a_command_reads_as_having_an_empty_one() -> None:
    frame = parse_runner_frame(
        b'{"frame": "processes", "processes": [{"pid": 1, "start_ticks": 5}]}'
    )

    assert frame == ProcessesFrame(processes=(WireProcess(pid=1, start_ticks=5, command=""),))


def test_a_process_without_a_parent_pid_from_an_older_runner_reads_as_its_parent_unknown() -> None:
    frame = parse_runner_frame(
        b'{"frame": "processes", "processes": [{"pid": 1, "start_ticks": 5, "command": "sh"}]}'
    )

    assert frame == ProcessesFrame(processes=(WireProcess(pid=1, start_ticks=5, command="sh"),))
    assert isinstance(frame, ProcessesFrame) and frame.processes[0].parent_pid is None


def test_a_process_carries_its_parent_pid_and_leaves_an_unknown_one_off_the_wire() -> None:
    known = WireProcess(pid=9, start_ticks=5, parent_pid=0)
    unknown = WireProcess(pid=10, start_ticks=6)
    line = encode_frame(ProcessesFrame(processes=(known, unknown)))

    assert parse_runner_frame(line) == ProcessesFrame(processes=(known, unknown))
    assert b'"parent_pid":0' in line
    assert line.count(b"parent_pid") == 1


def test_a_command_of_the_longest_length_is_accepted() -> None:
    process = WireProcess(pid=1, start_ticks=5, command="x" * MAX_COMMAND_CHARACTERS)

    assert parse_runner_frame(encode_frame(ProcessesFrame(processes=(process,)))) == (
        ProcessesFrame(processes=(process,))
    )


@pytest.mark.parametrize(
    "process",
    [
        b'{"pid": 0, "start_ticks": 1}',
        b'{"pid": 4194305, "start_ticks": 1}',
        b'{"pid": 1, "start_ticks": -1}',
        b'{"pid": 1, "start_ticks": 9223372036854775808}',
        b'{"pid": "1", "start_ticks": 1}',
        b'{"pid": 1, "start_ticks": 1, "command": "' + b"x" * 1025 + b'"}',
        b'{"pid": 1, "start_ticks": 1, "parent_pid": -1}',
        b'{"pid": 1, "start_ticks": 1, "parent_pid": 4194305}',
    ],
)
def test_a_processes_frame_with_a_process_out_of_bounds_raises(process: bytes) -> None:
    with pytest.raises(ValidationError):
        parse_runner_frame(b'{"frame": "processes", "processes": [' + process + b"]}")


def test_a_remove_images_request_keeps_nothing_unless_it_says() -> None:
    line = b'{"request": "remove_images", "workspace_id": "w1"}'

    assert parse_request(line) == RemoveImagesRequest(
        request="remove_images", workspace_id="w1", keep=()
    )


def test_a_remove_network_request_names_its_workspace_alone() -> None:
    line = b'{"request": "remove_network", "workspace_id": "w1"}'

    assert parse_request(line) == RemoveNetworkRequest(request="remove_network", workspace_id="w1")
    refused = parse_request(b'{"request": "remove_network", "workspace_id": "w1", "force": true}')
    assert isinstance(refused, RefusedFrame) and "force" in refused.reason


def test_a_configure_registries_request_round_trips_its_mirrors_and_blocked_in_order() -> None:
    request = ConfigureRegistriesRequest(
        request="configure_registries",
        mirrors={"quay.io": ("m.example.com",), "docker.io": ("m2:5000/docker", "m3")},
        blocked=("ghcr.io", "gcr.io"),
    )

    parsed = parse_request(request.model_dump_json().encode())

    assert parsed == request
    assert isinstance(parsed, ConfigureRegistriesRequest)
    assert list(parsed.mirrors) == ["quay.io", "docker.io"]


@pytest.mark.parametrize(
    "fields",
    [
        '"text": "insecure = true"',
        '"insecure": true',
        '"aliases": {"x": "docker.io/x"}',
        '"credential_helpers": ["evil"]',
        '"mirrors": {"docker.io": [{"location": "m", "insecure": true}]}',
        '"mirrors": {"docker.io": "m"}',
        '"blocked": [{"location": "docker.io", "blocked": false}]',
    ],
)
def test_a_configure_registries_request_carries_nothing_but_mirrors_and_blocked(
    fields: str,
) -> None:
    refused = parse_request(f'{{"request": "configure_registries", {fields}}}'.encode())

    assert isinstance(refused, RefusedFrame)


def test_a_capacity_request_carries_nothing_more() -> None:
    assert parse_request(b'{"request": "capacity"}') == CapacityRequest(request="capacity")
    refused = parse_request(b'{"request": "capacity", "memory_mb": 1}')
    assert isinstance(refused, RefusedFrame) and "memory_mb" in refused.reason


def test_a_capacity_frame_survives_the_wire() -> None:
    frame = CapacityFrame(memory_mb=6000)

    assert parse_runner_frame(encode_frame(frame)) == frame


def test_a_capacity_frame_of_no_memory_raises() -> None:
    with pytest.raises(ValidationError):
        parse_runner_frame(b'{"frame": "capacity", "memory_mb": 0}')


def test_a_removed_frame_survives_the_wire() -> None:
    frame = RemovedFrame(image_ids=("old-habitat", "old-slice"))

    assert parse_runner_frame(encode_frame(frame)) == frame


def test_removals_go_on_the_wire_as_the_removed_image_ids_and_a_done_network() -> None:
    images = encode_frame(RemovedFrame(image_ids=("old-habitat", "old-slice")))

    assert images == b'{"frame":"removed","image_ids":["old-habitat","old-slice"]}\n'
    assert encode_frame(DoneFrame()) == b'{"frame":"done"}\n'


def test_a_memory_use_request_names_its_container() -> None:
    request = parse_request(b'{"request": "memory_use", "container_id": "c1"}')

    assert request == MemoryUseRequest(request="memory_use", container_id="c1")


def test_a_memory_use_frame_survives_the_wire() -> None:
    frame = MemoryUseFrame(
        highest_anon_bytes=209715200, highest_swap_bytes=1048576, times_at_limit=3
    )

    assert parse_runner_frame(encode_frame(frame)) == frame


@pytest.mark.parametrize(
    "figures",
    [
        b'"highest_anon_bytes": -1, "highest_swap_bytes": 0, "times_at_limit": 0',
        b'"highest_anon_bytes": 0, "highest_swap_bytes": 9223372036854775808, "times_at_limit": 0',
        b'"highest_anon_bytes": 0, "highest_swap_bytes": 0, "times_at_limit": -2',
        b'"highest_anon_bytes": "1", "highest_swap_bytes": 0, "times_at_limit": 0',
        b'"highest_anon_bytes": 0, "highest_swap_bytes": 0',
    ],
)
def test_a_memory_use_frame_out_of_bounds_raises(figures: bytes) -> None:
    with pytest.raises(ValidationError):
        parse_runner_frame(b'{"frame": "memory_use", ' + figures + b"}")
