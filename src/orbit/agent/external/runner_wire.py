import base64
import binascii
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    PlainValidator,
    SerializerFunctionWrapHandler,
    TypeAdapter,
    ValidationError,
    model_serializer,
)

from orbit.agent.application.ports import ContainerInfo
from orbit.agent.domain.cgroup_cpu import MAX_CPU_USAGE_USEC
from orbit.agent.domain.cgroup_memory import MemoryWatch, ProcessEnding
from orbit.agent.domain.containers import (
    BindMount,
    ContainerKind,
    Identity,
    NetworkPolicy,
    RunNetwork,
    TestAccess,
)
from orbit.agent.domain.hosts import HIGHEST_PORT
from orbit.agent.domain.runner_rules import (
    MAX_COMMAND_CHARACTERS,
    MAX_PID,
    MAX_START_TICKS,
    check_signal,
)
from orbit.agent.external.gateway_wire import WireEgress

MAX_LINE_BYTES = 1024 * 1024

CHUNK = 64 * 1024

MAX_WIRE_INTEGER = 2**63 - 1
OLDER_RUNNER_MEMORY_WATCH_REFUSAL = "memory_watch: Extra inputs are not permitted"
OLDER_RUNNER_PARENTS_REFUSAL = "processes.parents: Extra inputs are not permitted"

ProcessParents = Literal["unlisted", "listed"]


def _decode_chunk(value: object) -> bytes:
    if isinstance(value, bytes):
        return value
    if not isinstance(value, str):
        raise ValueError("isn't a base64 string")
    try:
        return base64.b64decode(value, validate=True)
    except binascii.Error:
        raise ValueError("isn't valid base64") from None


def _encode_chunk(value: bytes) -> str:
    return base64.b64encode(value).decode("ascii")


Chunk = Annotated[
    bytes, PlainValidator(_decode_chunk), PlainSerializer(_encode_chunk, return_type=str)
]


def _drop_field(dumped: dict[str, Any], field: str) -> dict[str, Any]:
    return {name: value for name, value in dumped.items() if name != field}


class _Closed(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, allow_inf_nan=False)


class WireSpec(_Closed):
    """The maps of a mapped container are the runner's to choose, so a request can't carry any,
    nor bind the test Podman, nor name a network but none or a workspace's run network."""

    image: str
    user: str
    binds: tuple[BindMount, ...] = ()
    env: dict[str, str] = Field(default_factory=dict)
    network: Literal["none"] | RunNetwork
    memory_mb: int | None = None
    labels: dict[str, str] = Field(default_factory=dict)
    identity: Identity = "image"
    home_files: dict[str, str] = Field(default_factory=dict)
    kind: ContainerKind = "other"
    test_access: TestAccess = "none"
    tmp_mb: int | None = None

    @model_serializer(mode="wrap")
    def _drop_unset_tmp(self, dump: SerializerFunctionWrapHandler) -> dict[str, Any]:
        dumped: dict[str, Any] = dump(self)
        return dumped if self.tmp_mb is not None else _drop_field(dumped, "tmp_mb")


class StartRequest(WireSpec):
    request: Literal["start"]


class StartPodRequest(_Closed):
    request: Literal["start_pod"]
    specs: tuple[WireSpec, ...]
    labels: dict[str, str] = Field(default_factory=dict)


class StopPodRequest(_Closed):
    request: Literal["stop_pod"]
    pod_id: str


class ExecRequest(_Closed):
    """``memory_watch`` is left out when it's ``"unwatched"``, so a runner a version older reads
    the request, and a request without it reads as ``"unwatched"``. A runner a version older
    refuses a ``"watched"`` one, as :func:`is_refused_for_memory_watch` tells."""

    request: Literal["exec"]
    container_id: str
    command: tuple[str, ...]
    cwd: str
    env: dict[str, str] = Field(default_factory=dict)
    memory_watch: MemoryWatch = "unwatched"

    @model_serializer(mode="wrap")
    def _drop_plain_memory_watch(self, dump: SerializerFunctionWrapHandler) -> dict[str, Any]:
        dumped: dict[str, Any] = dump(self)
        return dumped if self.memory_watch != "unwatched" else _drop_field(dumped, "memory_watch")


class StopRequest(_Closed):
    request: Literal["stop"]
    container_id: str


class ListRequest(_Closed):
    request: Literal["list"]
    labels: dict[str, str] = Field(default_factory=dict)


class ProcessesRequest(_Closed):
    """``parents`` is left out when it's ``"unlisted"``, so a runner a version older reads the
    request, and a request without it reads as ``"unlisted"``, answered without parent pids. A
    runner a version older refuses a ``"listed"`` one, as :func:`is_refused_for_parents` tells."""

    request: Literal["processes"]
    container_id: str
    parents: ProcessParents = "unlisted"

    @model_serializer(mode="wrap")
    def _drop_unlisted_parents(self, dump: SerializerFunctionWrapHandler) -> dict[str, Any]:
        dumped: dict[str, Any] = dump(self)
        return dumped if self.parents != "unlisted" else _drop_field(dumped, "parents")


class PruneRequest(_Closed):
    request: Literal["prune"]
    labels: dict[str, str] = Field(default_factory=dict)


class BuildRequest(_Closed):
    request: Literal["build"]
    context: str
    dockerfile: str
    target: str | None = None
    labels: dict[str, str] = Field(default_factory=dict)
    network: NetworkPolicy | RunNetwork = "open"
    build_args: dict[str, str] = Field(default_factory=dict)


class AddSliceRequest(_Closed):
    request: Literal["add_slice"]
    habitat_image: str
    tools_image: str
    labels: dict[str, str] = Field(default_factory=dict)


class RemoveImagesRequest(_Closed):
    request: Literal["remove_images"]
    workspace_id: str
    keep: tuple[str, ...] = ()


class RemoveNetworkRequest(_Closed):
    request: Literal["remove_network"]
    workspace_id: str


class GatewayRequest(_Closed):
    request: Literal["gateway"]
    upstream_host: str
    upstream_port: Annotated[int, Field(ge=1, le=HIGHEST_PORT)]
    workspace_id: str
    allowed: WireEgress
    mirrors: tuple[str, ...] = ()
    report_token: str


class CapacityRequest(_Closed):
    request: Literal["capacity"]


class MemoryUseRequest(_Closed):
    request: Literal["memory_use"]
    container_id: str


class CpuUseRequest(_Closed):
    """Asked only by a client that reads CPU use; a runner a version older refuses it, as it
    knows no such request."""

    request: Literal["cpu_use"]
    container_id: str


class ConfigureRegistriesRequest(_Closed):
    request: Literal["configure_registries"]
    mirrors: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    blocked: tuple[str, ...] = ()


Request = Annotated[
    StartRequest
    | StartPodRequest
    | StopPodRequest
    | ExecRequest
    | StopRequest
    | ListRequest
    | ProcessesRequest
    | PruneRequest
    | BuildRequest
    | AddSliceRequest
    | RemoveImagesRequest
    | RemoveNetworkRequest
    | GatewayRequest
    | CapacityRequest
    | MemoryUseRequest
    | CpuUseRequest
    | ConfigureRegistriesRequest,
    Field(discriminator="request"),
]


class StdinFrame(_Closed):
    frame: Literal["stdin"]
    data: Chunk


class CloseStdinFrame(_Closed):
    frame: Literal["close_stdin"]


class SignalFrame(_Closed):
    frame: Literal["signal"]
    number: Annotated[int, AfterValidator(check_signal)]


ClientFrame = Annotated[StdinFrame | CloseStdinFrame | SignalFrame, Field(discriminator="frame")]


class StartedFrame(_Closed):
    frame: Literal["started"] = "started"
    container_id: str
    address: str | None = None


class StartedPodFrame(_Closed):
    frame: Literal["started_pod"] = "started_pod"
    pod_id: str
    container_ids: tuple[str, ...]


class ContainersFrame(_Closed):
    frame: Literal["containers"] = "containers"
    containers: tuple[ContainerInfo, ...]


class WireProcess(_Closed):
    """``parent_pid`` is left out when it isn't known or wasn't asked for, so a client a version
    older reads the frame, and a process without it reads as one whose parent isn't known."""

    pid: Annotated[int, Field(ge=1, le=MAX_PID)]
    start_ticks: Annotated[int, Field(ge=0, le=MAX_START_TICKS)]
    command: Annotated[str, Field(max_length=MAX_COMMAND_CHARACTERS)] = ""
    parent_pid: Annotated[int, Field(ge=0, le=MAX_PID)] | None = None

    @model_serializer(mode="wrap")
    def _drop_unknown_parent(self, dump: SerializerFunctionWrapHandler) -> dict[str, Any]:
        dumped: dict[str, Any] = dump(self)
        return dumped if self.parent_pid is not None else _drop_field(dumped, "parent_pid")


class ProcessesFrame(_Closed):
    frame: Literal["processes"] = "processes"
    processes: tuple[WireProcess, ...]


class DoneFrame(_Closed):
    frame: Literal["done"] = "done"


class BuiltFrame(_Closed):
    frame: Literal["built"] = "built"
    image_id: str


class RemovedFrame(_Closed):
    frame: Literal["removed"] = "removed"
    image_ids: tuple[str, ...]


class GatewayFrame(_Closed):
    frame: Literal["gateway"] = "gateway"
    url: str


class CapacityFrame(_Closed):
    frame: Literal["capacity"] = "capacity"
    memory_mb: Annotated[int, Field(ge=1)]


class MemoryUseFrame(_Closed):
    frame: Literal["memory_use"] = "memory_use"
    highest_anon_bytes: Annotated[int, Field(ge=0, le=MAX_WIRE_INTEGER)]
    highest_swap_bytes: Annotated[int, Field(ge=0, le=MAX_WIRE_INTEGER)]
    times_at_limit: Annotated[int, Field(ge=0, le=MAX_WIRE_INTEGER)]


class CpuUseFrame(_Closed):
    frame: Literal["cpu_use"] = "cpu_use"
    usage_usec: Annotated[int, Field(ge=0, le=MAX_CPU_USAGE_USEC)]


class StdoutFrame(_Closed):
    frame: Literal["stdout"] = "stdout"
    data: Chunk


class StderrFrame(_Closed):
    frame: Literal["stderr"] = "stderr"
    data: Chunk


class WatchingFrame(_Closed):
    frame: Literal["watching"] = "watching"


class ExitedFrame(_Closed):
    """``ending`` is left out when it's ``"exited"``, so a peer a version older reads the frame,
    and a frame without it reads as ``"exited"``."""

    frame: Literal["exited"] = "exited"
    status: int
    ending: ProcessEnding = "exited"

    @model_serializer(mode="wrap")
    def _drop_plain_ending(self, dump: SerializerFunctionWrapHandler) -> dict[str, Any]:
        dumped: dict[str, Any] = dump(self)
        return dumped if self.ending != "exited" else _drop_field(dumped, "ending")


class RefusedFrame(_Closed):
    frame: Literal["refused"] = "refused"
    reason: str


class FailedFrame(_Closed):
    frame: Literal["failed"] = "failed"
    message: str


RunnerFrame = Annotated[
    StartedFrame
    | StartedPodFrame
    | ContainersFrame
    | ProcessesFrame
    | DoneFrame
    | BuiltFrame
    | RemovedFrame
    | GatewayFrame
    | CapacityFrame
    | MemoryUseFrame
    | CpuUseFrame
    | StdoutFrame
    | StderrFrame
    | WatchingFrame
    | ExitedFrame
    | RefusedFrame
    | FailedFrame,
    Field(discriminator="frame"),
]

Outcome = (
    StartedFrame
    | StartedPodFrame
    | ContainersFrame
    | ProcessesFrame
    | DoneFrame
    | BuiltFrame
    | RemovedFrame
    | GatewayFrame
    | CapacityFrame
    | MemoryUseFrame
    | CpuUseFrame
    | WatchingFrame
    | ExitedFrame
    | RefusedFrame
    | FailedFrame
)

_REQUEST: TypeAdapter[Request] = TypeAdapter(Request)
_CLIENT_FRAME: TypeAdapter[ClientFrame] = TypeAdapter(ClientFrame)
_RUNNER_FRAME: TypeAdapter[RunnerFrame] = TypeAdapter(RunnerFrame)


def parse_request(line: bytes) -> Request | RefusedFrame:
    try:
        return _REQUEST.validate_json(line)
    except ValidationError as error:
        return RefusedFrame(reason=describe_invalid(error))


def parse_client_frame(line: bytes) -> ClientFrame | RefusedFrame:
    try:
        return _CLIENT_FRAME.validate_json(line)
    except ValidationError as error:
        return RefusedFrame(reason=describe_invalid(error))


def parse_runner_frame(line: bytes) -> RunnerFrame:
    """Raises ``ValidationError`` when ``line`` holds no frame of the runner's."""
    return _RUNNER_FRAME.validate_json(line)


def describe_invalid(error: ValidationError) -> str:
    first = error.errors(include_url=False, include_input=False)[0]
    where = ".".join(str(part) for part in first["loc"])
    return f"{where}: {first['msg']}" if where else first["msg"]


def is_refused_for_memory_watch(reason: str) -> bool:
    return reason == OLDER_RUNNER_MEMORY_WATCH_REFUSAL


def is_refused_for_parents(reason: str) -> bool:
    return reason == OLDER_RUNNER_PARENTS_REFUSAL


def encode_frame(frame: BaseModel) -> bytes:
    return frame.model_dump_json().encode() + b"\n"


def word_too_long() -> str:
    return f"the line is longer than {MAX_LINE_BYTES} bytes"
