"""The runner's wire, one JSON object a line, which its server and its client both import: the
requests, the frames of an ``exec`` session from either side, and the runner's answers. Every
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

from orbit.agent.domain.containers import MountMode, NetworkPolicy
from orbit.agent.domain.runner_rules import check_signal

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


class StartRequest(_Closed):
    """Start a container from ``image`` as ``user``, with ``binds``, the variables ``env``, the
    ``network``, at most ``memory_mb`` megabytes of memory and ``cpus`` CPUs when given, and
    ``labels`` beside the runner's own."""

    request: Literal["start"]
    image: str
    user: str
    binds: tuple[WireBind, ...] = ()
    env: dict[str, str] = Field(default_factory=dict)
    network: NetworkPolicy
    memory_mb: int | None = None
    cpus: float | None = None
    labels: dict[str, str] = Field(default_factory=dict)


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


class PruneRequest(_Closed):
    """Remove every one of the runner's containers carrying every one of ``labels``."""

    request: Literal["prune"]
    labels: dict[str, str] = Field(default_factory=dict)


Request = Annotated[
    StartRequest | ExecRequest | StopRequest | ListRequest | PruneRequest,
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
    """The container ``container_id`` was started."""

    frame: Literal["started"] = "started"
    container_id: str


class ContainersFrame(_Closed):
    """The runner's ``containers`` a ``list`` asked for."""

    frame: Literal["containers"] = "containers"
    containers: tuple[WireContainer, ...]


class DoneFrame(_Closed):
    """A ``stop`` or ``prune`` was done."""

    frame: Literal["done"] = "done"


class StdoutFrame(_Closed):
    """The bytes ``data`` the command wrote to its stdout."""

    frame: Literal["stdout"] = "stdout"
    data: Chunk


class StderrFrame(_Closed):
    """The bytes ``data`` the command wrote to its stderr."""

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
    | ContainersFrame
    | DoneFrame
    | StdoutFrame
    | StderrFrame
    | ExitedFrame
    | RefusedFrame
    | FailedFrame,
    Field(discriminator="frame"),
]
"""What the runner sends: a request's outcome, or a chunk of an ``exec``'s output."""

Outcome = StartedFrame | ContainersFrame | DoneFrame | ExitedFrame | RefusedFrame | FailedFrame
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
