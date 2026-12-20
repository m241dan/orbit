"""Pairs of tasks, two tasks in two workspaces whose changes land together: the pair, its
contract, which each change makes a new version of, and the messages its sides send through
orbit; which side a task is, the other side and whether the pair works; a
``propose_paired_task`` or ``revise_contract`` call's contract read or refused, when
its changes run out, the order its sides land in, how a message is cut, and the diff between
two versions of its contract."""

import difflib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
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

PEER_MESSAGE_BYTES = 8 * 1024
"""The most bytes of a peer message orbit keeps, in UTF-8; longer messages are cut to this."""

CONTRACT_FILES = 64
"""The most files a contract may have."""

CONTRACT_BYTES = 256 * 1024
"""The most bytes a contract's files may hold in all, paths and contents, in UTF-8."""

CONTRACT_TEXT_BYTES = 64 * 1024
"""The most bytes a contract's text may hold, in UTF-8."""

CONTRACT_SERVICES = 16
"""The most services a contract may start."""

CONTRACT_STEPS = 32
"""The most integration steps a contract may have."""

COMMAND_ARGUMENTS = 64
"""The most arguments a service's or step's command may have, its program included."""

ARGUMENT_BYTES = 4 * 1024
"""The most bytes each argument of a command may hold, in UTF-8."""

STEP_ENV_ENTRIES = 64
"""The most environment variables a step may set."""

STEP_ENV_BYTES = 16 * 1024
"""The most bytes a step's environment variables may hold in all, names and values, in
UTF-8."""

READY_URL_BYTES = 2 * 1024
"""The most bytes a service's ``ready`` URL may hold, in UTF-8."""

WORKSPACE_BYTES = 256
"""The most bytes a service's or step's ``workspace`` may hold, in UTF-8."""


PairSideName = Literal["provider", "consumer"]
"""Which side of its pair a task is: the ``provider``, which lands first, or the
``consumer``."""


@dataclass(frozen=True)
class TaskRef:
    """The task ``task_id`` of the session ``session_id`` in the workspace ``workspace_id``; a
    task's id is its session's own, so another session may hand out the same one."""

    workspace_id: str
    session_id: str
    task_id: str


@dataclass(frozen=True)
class IntegrationService:
    """A service a contract's integration check starts before its steps: ``command``, its
    program first, run in the workspace ``workspace_id``'s container, listening on ``port`` and
    ready once its ``ready`` URL answers."""

    workspace_id: str
    command: tuple[str, ...]
    port: int
    ready: str


@dataclass(frozen=True)
class IntegrationStep:
    """A step of a contract's integration check: ``command``, its program first, run in the
    workspace ``workspace_id``'s container with the variables ``env``."""

    workspace_id: str
    command: tuple[str, ...]
    env: Mapping[str, str] = field(hash=False)


@dataclass(frozen=True)
class ContractTerms:
    """What a contract says: its prose, ``text``, its ``files`` (relative path to text), the
    ``services`` its integration check starts and the ``steps`` it then runs, in order."""

    text: str
    files: Mapping[str, str] = field(hash=False)
    services: tuple[IntegrationService, ...]
    steps: tuple[IntegrationStep, ...]


@dataclass(frozen=True)
class Contract:
    """The ``version`` of the contract ``id`` of the pair ``pair_id``, numbered from 1: its
    prose, ``text``, its ``files`` (relative path to text), the ``services`` its integration
    check starts and the ``steps`` it then runs, in order."""

    id: str
    pair_id: str
    version: int
    text: str
    files: Mapping[str, str] = field(hash=False)
    services: tuple[IntegrationService, ...]
    steps: tuple[IntegrationStep, ...]


@dataclass(frozen=True)
class TaskPair:
    """The pair ``id`` of two tasks in two workspaces, owned by the planner of the workspace
    ``owner_workspace_id``: the ``provider``, which lands first, and the ``consumer``, bound by
    the contract ``contract_id``, in ``state``, with the peer messages and contract changes it
    has used, ``messages_used`` and ``revisions_used``."""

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
    """The pair ``pair`` with ``contract_version``, the latest version of its contract kept,
    none if none is."""

    pair: TaskPair
    contract_version: int | None


@dataclass(frozen=True)
class PeerMessage:
    """The message ``id`` of the pair ``pair_id``, from the task ``from_task`` to ``to_task``:
    ``mail`` to the other side, or a ``contract_request`` to the planner that owns the pair,
    saying ``text``, sent at ``sent_at``."""

    id: str
    pair_id: str
    from_task: TaskRef
    to_task: TaskRef
    kind: PeerMessageKind
    text: str
    sent_at: datetime


@dataclass(frozen=True)
class ContractRefused:
    """Why a contract is refused: its ``argument`` at fault, and the ``reason``, saying where
    in it and why."""

    argument: str
    reason: str


def write_contract_version(pair: TaskPair, version: int, terms: ContractTerms) -> Contract:
    """The ``version`` of ``pair``'s contract, saying ``terms``."""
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
    """Which side of ``pair`` ``task`` is: the ``provider`` if it's the pair's provider, else
    the ``consumer``."""
    return "provider" if task == pair.provider else "consumer"


def find_other_side(pair: TaskPair, task: TaskRef) -> TaskRef:
    """The side of ``pair`` that isn't ``task``."""
    return pair.consumer if task == pair.provider else pair.provider


def find_owner_side(pair: TaskPair) -> TaskRef:
    """The side of ``pair`` in the workspace that owns it."""
    return pair.provider if pair.provider.workspace_id == pair.owner_workspace_id else pair.consumer


def is_working(pair: TaskPair | None) -> TypeIs[TaskPair]:
    """Whether there's ``pair`` and it works, so its sides may mail each other and ask for
    changes to its contract."""
    return pair is not None and pair.state == "working"


def is_escalated(pair: TaskPair | None) -> TypeIs[TaskPair]:
    """Whether there's ``pair`` and it's escalated, so no fix of a side's task may run, as it
    would run unpaired, and its contract may no longer be revised."""
    return pair is not None and pair.state == "escalated"


def is_spent(pair: TaskPair, contract_revisions: int) -> bool:
    """Whether ``pair``'s contract changes have run out at the limit ``contract_revisions``:
    the change that would reach it escalates the pair rather than being applied."""
    return pair.revisions_used + 1 >= contract_revisions


def choose_landing_order(pair: TaskPair) -> tuple[TaskRef, TaskRef]:
    """``pair``'s two tasks in the order they land: its provider first, then its consumer."""
    return (pair.provider, pair.consumer)


def cut_message(text: str) -> str:
    """``text`` whole if it's within :data:`PEER_MESSAGE_BYTES` in UTF-8, else its start and
    then a mark that it was cut, that many bytes in all, never splitting a character."""
    return keep_head_bytes(text, PEER_MESSAGE_BYTES, CUT_MARK)


def _check_command(command: tuple[str, ...]) -> tuple[str, ...]:
    """``command``, if it has at most :data:`COMMAND_ARGUMENTS` arguments of at most
    :data:`ARGUMENT_BYTES` bytes each.

    Raises ``ValueError`` naming the count, or the first argument that's too long.
    """
    if len(command) > COMMAND_ARGUMENTS:
        raise ValueError(f"{len(command)} arguments are more than {COMMAND_ARGUMENTS}")
    sizes = (len(argument.encode()) for argument in command)
    too_long = next(
        ((number, size) for number, size in enumerate(sizes, start=1) if size > ARGUMENT_BYTES),
        None,
    )
    if too_long is not None:
        number, size = too_long
        raise ValueError(f"argument {number} has {size} bytes, more than {ARGUMENT_BYTES}")
    return command


type _Command = Annotated[tuple[str, ...], Field(min_length=1), AfterValidator(_check_command)]


def _check_count(parts: tuple[Any, ...], noun: str, limit: int) -> tuple[Any, ...]:
    """``parts``, if there are at most ``limit`` of them; raises ``ValueError`` naming them by
    ``noun`` if there are more."""
    if len(parts) > limit:
        raise ValueError(f"{len(parts)} {noun} are more than {limit}")
    return parts


def _check_bytes(text: str, limit: int) -> str:
    """``text``, if it holds at most ``limit`` bytes in UTF-8; raises ``ValueError`` if it holds
    more."""
    size = len(text.encode())
    if size > limit:
        raise ValueError(f"{size} bytes are more than {limit}")
    return text


def _check_workspace(workspace: str) -> str:
    """``workspace``, if it holds at most :data:`WORKSPACE_BYTES` bytes; raises ``ValueError``
    if it holds more."""
    return _check_bytes(workspace, WORKSPACE_BYTES)


def _check_ready_bytes(ready: str) -> str:
    """``ready``, if it holds at most :data:`READY_URL_BYTES` bytes; raises ``ValueError`` if
    it holds more."""
    return _check_bytes(ready, READY_URL_BYTES)


type _Workspace = Annotated[str, AfterValidator(_check_workspace)]


class _Service(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    workspace: _Workspace
    command: _Command
    port: int = Field(ge=1, le=65535)
    ready: Annotated[str, AfterValidator(_check_ready_bytes)]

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
        if len(env) > STEP_ENV_ENTRIES:
            raise ValueError(f"{len(env)} entries are more than {STEP_ENV_ENTRIES}")
        _check_bytes("".join(f"{name}{value}" for name, value in env.items()), STEP_ENV_BYTES)
        return env


class _Contract(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str
    files: dict[str, str] = Field(default_factory=dict)
    services: tuple[_Service, ...] = ()
    steps: tuple[_Step, ...] = ()

    @field_validator("text")
    @classmethod
    def _check_text(cls, text: str) -> str:
        return _check_bytes(text, CONTRACT_TEXT_BYTES)

    @field_validator("files")
    @classmethod
    def _check_files(cls, files: dict[str, str]) -> dict[str, str]:
        # Sized before the path check, so its refusal never quotes an over-long path.
        _check_bytes("".join(f"{path}{text}" for path, text in files.items()), CONTRACT_BYTES)
        # Lexical only: whoever writes these files into a worktree resolves symlinks there.
        check_relative_paths(tuple(files))
        if len(files) > CONTRACT_FILES:
            raise ValueError(f"{len(files)} files are more than {CONTRACT_FILES}")
        return files

    @field_validator("services")
    @classmethod
    def _check_services(cls, services: tuple[_Service, ...]) -> tuple[_Service, ...]:
        return _check_count(services, "services", CONTRACT_SERVICES)

    @field_validator("steps")
    @classmethod
    def _check_steps(cls, steps: tuple[_Step, ...]) -> tuple[_Step, ...]:
        return _check_count(steps, "steps", CONTRACT_STEPS)


def _is_ready_url(url: str, port: int) -> bool:
    """Whether ``url`` is an ``http://localhost`` URL on ``port``."""
    parts = urlsplit(url)
    try:
        found = parts.port
    except ValueError:
        return False
    return parts.scheme == "http" and parts.hostname == "localhost" and found == port


def read_contract(
    arguments: Mapping[str, Any], workspaces: tuple[str, str]
) -> ContractTerms | ContractRefused:
    """The contract a call's ``arguments`` make for a pair of the two ``workspaces``, by id; or
    why it's refused, naming the first argument at fault and where in it: a text of more than
    :data:`CONTRACT_TEXT_BYTES` bytes; more than :data:`CONTRACT_FILES` files or
    :data:`CONTRACT_BYTES` bytes of paths and contents; a file path that's empty, absolute or
    has a ``..`` part; more than :data:`CONTRACT_SERVICES` services or :data:`CONTRACT_STEPS`
    steps; a command of more than :data:`COMMAND_ARGUMENTS` arguments or one of more than
    :data:`ARGUMENT_BYTES` bytes; a step's ``env`` of more than :data:`STEP_ENV_ENTRIES`
    entries or :data:`STEP_ENV_BYTES` bytes; a port outside 1–65535; a ``ready`` URL of more
    than :data:`READY_URL_BYTES` bytes or that isn't ``http://localhost`` on the service's port;
    a ``workspace`` of more than :data:`WORKSPACE_BYTES` bytes; or a service or step in a
    workspace other than the two.

    The path check is lexical only: whoever writes the contract's files into a worktree must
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
    """The refusal naming ``error``'s first problem: its argument, where in it, and why."""
    problem = error.errors()[0]
    location = problem["loc"]
    return ContractRefused(str(location[0]), f"{dotted(location)}: {problem['msg']}")


def _check_workspaces(terms: ContractTerms, workspaces: tuple[str, str]) -> ContractRefused | None:
    """Why ``terms`` are refused if a service or step is in a workspace other than the two
    ``workspaces``; none if each is in one of them."""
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
    """The unified diff from ``old`` to ``new``: of their text, then of each file that
    changed, by path, one added or removed diffed against ``/dev/null``."""
    text = _diff_text(old.text, new.text, f"contract v{old.version}", f"contract v{new.version}")
    files = (
        _diff_file(path, old, new)
        for path in sorted(old.files.keys() | new.files.keys())
        if old.files.get(path) != new.files.get(path)
    )
    return "".join((text, *files))


def _diff_file(path: str, old: Contract, new: Contract) -> str:
    """The unified diff of the file ``path`` from ``old`` to ``new``, either of which may lack
    it."""
    return _diff_text(
        old.files.get(path, ""),
        new.files.get(path, ""),
        f"v{old.version}/{path}" if path in old.files else "/dev/null",
        f"v{new.version}/{path}" if path in new.files else "/dev/null",
    )


def _diff_text(old: str, new: str, old_name: str, new_name: str) -> str:
    """The unified diff from ``old``, named ``old_name``, to ``new``, named ``new_name``, each
    line ending in a newline; empty if they're the same."""
    lines = difflib.unified_diff(
        _split_lines(old), _split_lines(new), fromfile=old_name, tofile=new_name
    )
    return "".join(lines)


def _split_lines(text: str) -> list[str]:
    """``text``'s lines, each ending in a newline, the last given one if it lacks it."""
    return [line if line.endswith("\n") else f"{line}\n" for line in text.splitlines(True)]
