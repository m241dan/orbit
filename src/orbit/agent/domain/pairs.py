import difflib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial
from typing import Annotated, Any, Literal, Self, TypeIs
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from orbit.agent.domain.checks import check_relative_paths
from orbit.agent.domain.config_errors import dotted
from orbit.protocol import PairState, PeerMessageKind
from orbit.wording import CUT_MARK, keep_head_bytes

MAX_PEER_MESSAGE_BYTES = 8 * 1024

MAX_CONTRACT_FILES = 64

MAX_CONTRACT_BYTES = 256 * 1024

MAX_CONTRACT_TEXT_BYTES = 64 * 1024

MAX_CONTRACT_SERVICES = 16

MAX_CONTRACT_STEPS = 32

MAX_COMMAND_ARGUMENTS = 64

MAX_ARGUMENT_BYTES = 4 * 1024

MAX_STEP_ENV_ENTRIES = 64

MAX_STEP_ENV_BYTES = 16 * 1024

MAX_READY_URL_BYTES = 2 * 1024

MAX_WORKSPACE_BYTES = 256


PairSideName = Literal["provider", "consumer"]

BOUND_STATES: frozenset[PairState] = frozenset({"working", "integrating", "ready", "landing"})


@dataclass(frozen=True)
class TaskRef:
    """A task's id is its session's own, so another session may hand out the same one."""

    workspace_id: str
    session_id: str
    task_id: str


@dataclass(frozen=True)
class IntegrationService:
    workspace_id: str
    command: tuple[str, ...]
    port: int
    ready: str


@dataclass(frozen=True)
class IntegrationStep:
    workspace_id: str
    command: tuple[str, ...]
    env: Mapping[str, str] = field(hash=False)


@dataclass(frozen=True)
class ContractTerms:
    text: str
    files: Mapping[str, str] = field(hash=False)
    services: tuple[IntegrationService, ...]
    steps: tuple[IntegrationStep, ...]


@dataclass(frozen=True)
class Contract:
    id: str
    pair_id: str
    version: int
    text: str
    files: Mapping[str, str] = field(hash=False)
    services: tuple[IntegrationService, ...]
    steps: tuple[IntegrationStep, ...]


@dataclass(frozen=True)
class TaskPair:
    id: str
    owner_workspace_id: str
    provider: TaskRef
    consumer: TaskRef
    contract_id: str
    state: PairState
    messages_used: int
    revisions_used: int


@dataclass(frozen=True)
class VersionedPair:
    pair: TaskPair
    contract_version: int | None


@dataclass(frozen=True)
class PeerMessage:
    id: str
    pair_id: str
    from_task: TaskRef
    to_task: TaskRef
    kind: PeerMessageKind
    text: str
    sent_at: datetime


@dataclass(frozen=True)
class ContractRefused:
    argument: str
    reason: str


def write_contract_version(pair: TaskPair, version: int, terms: ContractTerms) -> Contract:
    return Contract(
        id=pair.contract_id,
        pair_id=pair.id,
        version=version,
        text=terms.text,
        files=terms.files,
        services=terms.services,
        steps=terms.steps,
    )


def name_side(pair: TaskPair, task: TaskRef) -> PairSideName:
    return "provider" if task == pair.provider else "consumer"


def find_other_side(pair: TaskPair, task: TaskRef) -> TaskRef:
    return pair.consumer if task == pair.provider else pair.provider


def find_owner_side(pair: TaskPair) -> TaskRef:
    return pair.provider if pair.provider.workspace_id == pair.owner_workspace_id else pair.consumer


def is_working(pair: TaskPair | None) -> TypeIs[TaskPair]:
    return pair is not None and pair.state == "working"


def is_bound(pair: TaskPair | None) -> TypeIs[TaskPair]:
    return pair is not None and pair.state in BOUND_STATES


def is_escalated(pair: TaskPair | None) -> TypeIs[TaskPair]:
    return pair is not None and pair.state == "escalated"


def is_spent(pair: TaskPair, contract_revisions: int) -> bool:
    return pair.revisions_used + 1 >= contract_revisions


def choose_landing_order(pair: TaskPair) -> tuple[TaskRef, TaskRef]:
    return (pair.provider, pair.consumer)


def cut_message(text: str) -> str:
    return keep_head_bytes(text, MAX_PEER_MESSAGE_BYTES, CUT_MARK)


def _check_command(command: tuple[str, ...]) -> tuple[str, ...]:
    if len(command) > MAX_COMMAND_ARGUMENTS:
        raise ValueError(f"{len(command)} arguments are more than {MAX_COMMAND_ARGUMENTS}")
    sizes = (len(argument.encode()) for argument in command)
    too_long = next(
        ((number, size) for number, size in enumerate(sizes, start=1) if size > MAX_ARGUMENT_BYTES),
        None,
    )
    if too_long is not None:
        number, size = too_long
        raise ValueError(f"argument {number} has {size} bytes, more than {MAX_ARGUMENT_BYTES}")
    return command


type _Command = Annotated[tuple[str, ...], Field(min_length=1), AfterValidator(_check_command)]


def _check_count(parts: tuple[Any, ...], noun: str, limit: int) -> tuple[Any, ...]:
    if len(parts) > limit:
        raise ValueError(f"{len(parts)} {noun} are more than {limit}")
    return parts


def _check_bytes(text: str, limit: int) -> str:
    size = len(text.encode())
    if size > limit:
        raise ValueError(f"{size} bytes are more than {limit}")
    return text


def _cap_bytes(limit: int) -> AfterValidator:
    return AfterValidator(partial(_check_bytes, limit=limit))


def _cap_count(noun: str, limit: int) -> AfterValidator:
    return AfterValidator(partial(_check_count, noun=noun, limit=limit))


type _Workspace = Annotated[str, _cap_bytes(MAX_WORKSPACE_BYTES)]


class _Service(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    workspace: _Workspace
    command: _Command
    port: int = Field(ge=1, le=65535)
    ready: Annotated[str, _cap_bytes(MAX_READY_URL_BYTES)]

    @model_validator(mode="after")
    def _check_ready(self) -> Self:
        if not _is_ready_url(self.ready, self.port):
            raise ValueError(
                f"{self.ready!r} isn't an http://localhost:{self.port}/ URL for the service"
            )
        return self


class _Step(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    workspace: _Workspace
    command: _Command
    env: dict[str, str] = Field(default_factory=dict)

    @field_validator("env")
    @classmethod
    def _check_env(cls, env: dict[str, str]) -> dict[str, str]:
        if len(env) > MAX_STEP_ENV_ENTRIES:
            raise ValueError(f"{len(env)} entries are more than {MAX_STEP_ENV_ENTRIES}")
        _check_bytes("".join(f"{name}{value}" for name, value in env.items()), MAX_STEP_ENV_BYTES)
        return env


class _Contract(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    text: Annotated[str, _cap_bytes(MAX_CONTRACT_TEXT_BYTES)]
    files: dict[str, str] = Field(default_factory=dict)
    services: Annotated[tuple[_Service, ...], _cap_count("services", MAX_CONTRACT_SERVICES)] = ()
    steps: Annotated[tuple[_Step, ...], _cap_count("steps", MAX_CONTRACT_STEPS)] = ()

    @field_validator("files")
    @classmethod
    def _check_files(cls, files: dict[str, str]) -> dict[str, str]:
        _check_bytes("".join(f"{path}{text}" for path, text in files.items()), MAX_CONTRACT_BYTES)
        check_relative_paths(tuple(files))
        if len(files) > MAX_CONTRACT_FILES:
            raise ValueError(f"{len(files)} files are more than {MAX_CONTRACT_FILES}")
        return files


def _is_ready_url(url: str, port: int) -> bool:
    parts = urlsplit(url)
    try:
        found = parts.port
    except ValueError:
        return False
    return parts.scheme == "http" and parts.hostname == "localhost" and found == port


def read_contract(
    arguments: Mapping[str, Any], workspaces: tuple[str, str]
) -> ContractTerms | ContractRefused:
    """The path check is lexical only: whoever writes the contract's files into a worktree must
    still resolve symlinks there and confirm each path stays inside it."""
    try:
        contract = _Contract.model_validate(dict(arguments))
    except ValidationError as exc:
        return _refuse(exc)
    terms = ContractTerms(
        text=contract.text,
        files=dict(contract.files),
        services=tuple(
            IntegrationService(service.workspace, service.command, service.port, service.ready)
            for service in contract.services
        ),
        steps=tuple(
            IntegrationStep(step.workspace, step.command, dict(step.env)) for step in contract.steps
        ),
    )
    return _check_workspaces(terms, workspaces) or terms


def _refuse(error: ValidationError) -> ContractRefused:
    problem = error.errors()[0]
    location = problem["loc"]
    return ContractRefused(str(location[0]), f"{dotted(location)}: {problem['msg']}")


def _check_workspaces(terms: ContractTerms, workspaces: tuple[str, str]) -> ContractRefused | None:
    sides: Sequence[tuple[str, Sequence[IntegrationService | IntegrationStep]]] = (
        ("services", terms.services),
        ("steps", terms.steps),
    )
    found = (
        (argument, number, part.workspace_id)
        for argument, parts in sides
        for number, part in enumerate(parts, start=1)
        if part.workspace_id not in workspaces
    )
    first = next(found, None)
    if first is None:
        return None
    argument, number, workspace = first
    return ContractRefused(
        argument,
        f"{argument}.{number}.workspace: {workspace!r} isn't either workspace of the pair",
    )


def diff_contracts(old: Contract, new: Contract) -> str:
    text = _diff_text(old.text, new.text, f"contract v{old.version}", f"contract v{new.version}")
    files = (
        _diff_file(path, old, new)
        for path in sorted(old.files.keys() | new.files.keys())
        if old.files.get(path) != new.files.get(path)
    )
    return "".join((text, *files))


def _diff_file(path: str, old: Contract, new: Contract) -> str:
    return _diff_text(
        old.files.get(path, ""),
        new.files.get(path, ""),
        f"v{old.version}/{path}" if path in old.files else "/dev/null",
        f"v{new.version}/{path}" if path in new.files else "/dev/null",
    )


def _diff_text(old: str, new: str, old_name: str, new_name: str) -> str:
    lines = difflib.unified_diff(
        _split_lines(old), _split_lines(new), fromfile=old_name, tofile=new_name
    )
    return "".join(lines)


def _split_lines(text: str) -> list[str]:
    return [line if line.endswith("\n") else f"{line}\n" for line in text.splitlines(True)]
