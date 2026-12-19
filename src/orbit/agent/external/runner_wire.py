"""The runner's wire, one JSON object a line, which its server and its client both import: the
requests, the frames of an ``exec`` session from either side, the output of a build, and the
runner's answers. Every
model is closed, so a field it doesn't know, such as ``privileged``, makes the line a refusal,
and byte chunks are base64-encoded."""

import base64
import binascii
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    PlainValidator,
    TypeAdapter,
    ValidationError,
)

from orbit.agent.domain.containers import (
    ContainerKind,
    Identity,
    MountMode,
    NetworkPolicy,
    TestAccess,
)
from orbit.agent.domain.hosts import HIGHEST_PORT
from orbit.agent.domain.runner_rules import MAX_PID, MAX_START_TICKS, check_signal
from orbit.agent.external.gateway_wire import WireEgress

MAX_LINE = 1024 * 1024
"""The most bytes a line may hold, its newline left out; a longer one is refused."""

CHUNK = 64 * 1024
"""The most bytes of a command's output one frame carries, so a frame stays far below
``MAX_LINE`` once encoded."""


def _decode_chunk(value: object) -> bytes:
    """The bytes the base64 string ``value`` encodes, or ``value`` itself when it's bytes.

    Raises ``ValueError`` when it's neither bytes nor a base64 string.
    """
    if isinstance(value, bytes):
        return value
    if not isinstance(value, str):
        raise ValueError("isn't a base64 string")
    try:
        return base64.b64decode(value, validate=True)
    except binascii.Error:
        raise ValueError("isn't valid base64") from None


def _encode_chunk(value: bytes) -> str:
    """``value`` encoded as base64."""
    return base64.b64encode(value).decode("ascii")


Chunk = Annotated[
    bytes, PlainValidator(_decode_chunk), PlainSerializer(_encode_chunk, return_type=str)
]
"""Bytes carried on the wire as a base64 string."""


class _Closed(BaseModel):
    """A wire model refusing fields it doesn't know, coercing nothing, and refusing NaN and
    infinity."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, allow_inf_nan=False)


class WireBind(_Closed):
    """A host directory ``source`` mounted at ``target`` in the container, as ``mode`` says."""

    source: str
    target: str
    mode: MountMode


class WireRunNetwork(_Closed):
    """The run network of the workspace ``workspace_id``."""

    workspace_id: str


class WireSpec(_Closed):
    """A container from ``image`` as ``user``, with ``binds``, the variables ``env``, the
    ``network``, Podman's default one, none, or a workspace's run network alone, at most
    ``memory_mb`` megabytes of memory and ``cpus`` CPUs when given, ``labels`` beside the
    runner's own, and the ``identity`` it runs as, with ``home_files`` written into its user's
    home before it's answered, its ``kind`` saying what it's for and ``test_access`` what of the
    runner's test Podman it asks for; the maps of a mapped one are the runner's to choose, so a
    request can't carry any, nor binds of the test Podman, and no other network can be
    named."""

    image: str
    user: str
    binds: tuple[WireBind, ...] = ()
    env: dict[str, str] = Field(default_factory=dict)
    network: NetworkPolicy | WireRunNetwork
    memory_mb: int | None = None
    cpus: float | None = None
    labels: dict[str, str] = Field(default_factory=dict)
    identity: Identity = "image"
    home_files: dict[str, str] = Field(default_factory=dict)
    kind: ContainerKind = "other"
    test_access: TestAccess = "none"


class StartRequest(WireSpec):
    """Start the container the spec's fields describe."""

    request: Literal["start"]


class StartPodRequest(_Closed):
    """Start a pod on no network, labelled ``labels`` beside the runner's own, holding a
    container from each of ``specs``, each asking for no network."""

    request: Literal["start_pod"]
    specs: tuple[WireSpec, ...]
    labels: dict[str, str] = Field(default_factory=dict)


class StopPodRequest(_Closed):
    """Remove the pod ``pod_id`` and its containers, killing what runs in them."""

    request: Literal["stop_pod"]
    pod_id: str


class ExecRequest(_Closed):
    """Run ``command`` in the container ``container_id``, in ``cwd`` with the variables ``env``,
    keeping the connection for the session."""

    request: Literal["exec"]
    container_id: str
    command: tuple[str, ...]
    cwd: str
    env: dict[str, str] = Field(default_factory=dict)


class StopRequest(_Closed):
    """Remove the container ``container_id``, killing what runs in it."""

    request: Literal["stop"]
    container_id: str


class ListRequest(_Closed):
    """List the runner's containers carrying every one of ``labels``."""

    request: Literal["list"]
    labels: dict[str, str] = Field(default_factory=dict)


class ProcessesRequest(_Closed):
    """List every process in the runner's container ``container_id``."""

    request: Literal["processes"]
    container_id: str


class PruneRequest(_Closed):
    """Remove every one of the runner's containers carrying every one of ``labels``."""

    request: Literal["prune"]
    labels: dict[str, str] = Field(default_factory=dict)


class BuildRequest(_Closed):
    """Build an image from the directory ``context`` with the Dockerfile at ``dockerfile``,
    relative to it, up to the stage ``target`` when given, with ``labels`` beside the runner's
    own, its steps run on ``network``, Podman's default one, none, or a workspace's run network,
    with the build arguments ``build_args``, streaming the build's output."""

    request: Literal["build"]
    context: str
    dockerfile: str
    target: str | None = None
    labels: dict[str, str] = Field(default_factory=dict)
    network: NetworkPolicy | WireRunNetwork = "open"
    build_args: dict[str, str] = Field(default_factory=dict)


class AddSliceRequest(_Closed):
    """Build the agent slice from ``tools_image`` onto ``habitat_image``, with ``labels``
    beside the runner's own, streaming the build's output."""

    request: Literal["add_slice"]
    habitat_image: str
    tools_image: str
    labels: dict[str, str] = Field(default_factory=dict)


class RemoveImagesRequest(_Closed):
    """Remove the runner's images of the workspace ``workspace_id``, but those whose ids are
    among ``keep``."""

    request: Literal["remove_images"]
    workspace_id: str
    keep: tuple[str, ...] = ()


class RemoveNetworkRequest(_Closed):
    """Remove the run network of the workspace ``workspace_id``, having disconnected the
    runner's gateway from it, unless another container is on it."""

    request: Literal["remove_network"]
    workspace_id: str


class GatewayRequest(_Closed):
    """Have the runner's gateway relay to ``orbit serve`` at ``upstream_host`` on
    ``upstream_port`` from the run network of the workspace ``workspace_id``, its proxy letting
    that network's runs reach what ``allowed`` says, the ``mirrors`` among them at a private
    address too, and reporting refusals with ``report_token``, none when empty, and answer the
    MCP URL runs reach it at."""

    request: Literal["gateway"]
    upstream_host: str
    upstream_port: Annotated[int, Field(ge=1, le=HIGHEST_PORT)]
    workspace_id: str
    allowed: WireEgress
    mirrors: tuple[str, ...] = ()
    report_token: str


class CapacityRequest(_Closed):
    """Answer the memory, in MB, the runner can give containers."""

    request: Literal["capacity"]


class ConfigureRegistriesRequest(_Closed):
    """Render the runner's Podman's ``registries.conf.d`` drop-in from the ``mirrors`` of each
    public registry, in order, and the registries ``blocked``, replacing the one there."""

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
    | ConfigureRegistriesRequest,
    Field(discriminator="request"),
]
"""A request, the first line of a connection."""


class StdinFrame(_Closed):
    """The bytes ``data`` for the command's stdin."""

    frame: Literal["stdin"]
    data: Chunk


class CloseStdinFrame(_Closed):
    """The end of the command's stdin."""

    frame: Literal["close_stdin"]


class SignalFrame(_Closed):
    """The signal numbered ``number`` for the command, one of those the relay forwards, so
    none acts on the relay itself."""

    frame: Literal["signal"]
    number: Annotated[int, AfterValidator(check_signal)]


ClientFrame = Annotated[StdinFrame | CloseStdinFrame | SignalFrame, Field(discriminator="frame")]
"""What a client sends during an ``exec`` session."""


class WireContainer(_Closed):
    """The container ``id``, started from ``image``, carrying ``labels``, in ``state``."""

    id: str
    image: str
    labels: dict[str, str]
    state: str


class StartedFrame(_Closed):
    """The container ``container_id`` was started, at ``address`` on its workspace's run
    network, none on any other network."""

    frame: Literal["started"] = "started"
    container_id: str
    address: str | None = None


class StartedPodFrame(_Closed):
    """The pod ``pod_id`` was started, holding the containers ``container_ids`` in the order of
    the specs they were started from."""

    frame: Literal["started_pod"] = "started_pod"
    pod_id: str
    container_ids: tuple[str, ...]


class ContainersFrame(_Closed):
    """The runner's ``containers`` a ``list`` asked for."""

    frame: Literal["containers"] = "containers"
    containers: tuple[WireContainer, ...]


class WireProcess(_Closed):
    """A process in a container: its ``pid``, and the clock ticks since boot it started at,
    ``start_ticks``."""

    pid: Annotated[int, Field(ge=1, le=MAX_PID)]
    start_ticks: Annotated[int, Field(ge=0, le=MAX_START_TICKS)]


class ProcessesFrame(_Closed):
    """Every process in the container a ``processes`` asked about, ``processes``."""

    frame: Literal["processes"] = "processes"
    processes: tuple[WireProcess, ...]


class DoneFrame(_Closed):
    """A ``stop``, ``stop_pod``, ``prune``, ``remove_network`` or ``configure_registries`` was
    done."""

    frame: Literal["done"] = "done"


class BuiltFrame(_Closed):
    """A ``build`` or ``add_slice`` built the image ``image_id``."""

    frame: Literal["built"] = "built"
    image_id: str


class RemovedFrame(_Closed):
    """A ``remove_images`` removed the images ``image_ids``."""

    frame: Literal["removed"] = "removed"
    image_ids: tuple[str, ...]


class GatewayFrame(_Closed):
    """A ``gateway`` readied the gateway, which runs reach orbit through at ``url``."""

    frame: Literal["gateway"] = "gateway"
    url: str


class CapacityFrame(_Closed):
    """A ``capacity`` found the runner can give containers ``memory_mb`` MB of memory."""

    frame: Literal["capacity"] = "capacity"
    memory_mb: Annotated[int, Field(ge=1)]


class StdoutFrame(_Closed):
    """The bytes ``data`` the command or build wrote to its stdout."""

    frame: Literal["stdout"] = "stdout"
    data: Chunk


class StderrFrame(_Closed):
    """The bytes ``data`` the command or build wrote to its stderr."""

    frame: Literal["stderr"] = "stderr"
    data: Chunk


class ExitedFrame(_Closed):
    """The command exited with ``status``."""

    frame: Literal["exited"] = "exited"
    status: int


class RefusedFrame(_Closed):
    """The runner refused the request, for ``reason``."""

    frame: Literal["refused"] = "refused"
    reason: str


class FailedFrame(_Closed):
    """The request failed, as ``message``, Podman's or the runner's, says."""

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
    | StdoutFrame
    | StderrFrame
    | ExitedFrame
    | RefusedFrame
    | FailedFrame,
    Field(discriminator="frame"),
]
"""What the runner sends: a request's outcome, or a chunk of an ``exec``'s or a build's
output."""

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
    | ExitedFrame
    | RefusedFrame
    | FailedFrame
)
"""The one frame that ends a connection's request."""

_REQUEST: TypeAdapter[Request] = TypeAdapter(Request)
_CLIENT_FRAME: TypeAdapter[ClientFrame] = TypeAdapter(ClientFrame)
_RUNNER_FRAME: TypeAdapter[RunnerFrame] = TypeAdapter(RunnerFrame)


def parse_request(line: bytes) -> Request | RefusedFrame:
    """The request ``line`` holds, or its refusal naming the field at fault."""
    try:
        return _REQUEST.validate_json(line)
    except ValidationError as error:
        return RefusedFrame(reason=describe_invalid(error))


def parse_client_frame(line: bytes) -> ClientFrame | RefusedFrame:
    """The ``exec`` session frame ``line`` holds, or its refusal naming the field at fault."""
    try:
        return _CLIENT_FRAME.validate_json(line)
    except ValidationError as error:
        return RefusedFrame(reason=describe_invalid(error))


def parse_runner_frame(line: bytes) -> RunnerFrame:
    """The runner's frame ``line`` holds.

    Raises ``ValidationError`` when it holds none.
    """
    return _RUNNER_FRAME.validate_json(line)


def describe_invalid(error: ValidationError) -> str:
    """Why a line was refused, from ``error``'s first problem, naming the field at fault and
    leaving out what the line held."""
    first = error.errors(include_url=False, include_input=False)[0]
    where = ".".join(str(part) for part in first["loc"])
    return f"{where}: {first['msg']}" if where else first["msg"]


def encode_frame(frame: BaseModel) -> bytes:
    """``frame`` as one line of the wire."""
    return frame.model_dump_json().encode() + b"\n"


def word_too_long() -> str:
    """Why a line longer than ``MAX_LINE`` is refused."""
    return f"the line is longer than {MAX_LINE} bytes"
