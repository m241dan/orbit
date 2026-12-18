"""Pairs of tasks, two tasks in two workspaces whose changes land together: the pair, its
contract, which each change makes a new version of, and the messages its sides send through
orbit; a ``propose_paired_task`` or ``revise_contract`` call's contract read or refused, when
its changes run out, the order its sides land in, how a message is cut, and the diff between
two versions of its contract."""

import difflib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from orbit.agent.domain.checks import check_relative_paths
from orbit.agent.domain.config_errors import dotted
from orbit.protocol import PairState, PeerMessageKind

PEER_MESSAGE_BYTES = 8 * 1024
"""The most bytes of a peer message orbit keeps, in UTF-8; longer messages are cut to this."""

CONTRACT_FILES = 64
"""The most files a contract may have."""

CONTRACT_BYTES = 256 * 1024
"""The most bytes a contract's files may hold in all, in UTF-8."""

_CUT = "\n[… cut]"


@dataclass(frozen=True)
class TaskRef:
    """The task ``task_id`` of the session ``session_id`` in the workspace ``workspace_id``; a
    task's id is its session's own, so another session may hand out the same one."""

    workspace_id: str
    session_id: str
    task_id: str


@dataclass(frozen=True)
class ServiceSide:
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
    services: tuple[ServiceSide, ...]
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
    services: tuple[ServiceSide, ...]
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
class PeerMessage:
    """The message ``id`` of the pair ``pair_id``, from the task ``from_task`` to ``to_task``:
    ``mail`` to the other side, or a ``contract_request`` to the planner that owns the pair,
    saying ``text``."""

    id: str
    pair_id: str
    from_task: TaskRef
    to_task: TaskRef
    kind: PeerMessageKind
    text: str


@dataclass(frozen=True)
class ContractRefused:
    """Why a contract is refused: its ``argument`` at fault, and the ``reason``, saying where
    in it and why."""

    argument: str
    reason: str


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
    encoded = text.encode()
    if len(encoded) <= PEER_MESSAGE_BYTES:
        return text
    kept = encoded[: PEER_MESSAGE_BYTES - len(_CUT.encode())]
    return kept.decode(errors="ignore") + _CUT


class _Service(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    workspace: str
    command: tuple[str, ...] = Field(min_length=1)
    port: int = Field(ge=1, le=65535)
    ready: str

    @model_validator(mode="after")
    def _check_ready(self) -> Self:
        if not _is_ready_url(self.ready, self.port):
            raise ValueError(
                f"{self.ready!r} isn't an http://localhost:{self.port}/ URL for the service"
            )
        return self


class _Step(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    workspace: str
    command: tuple[str, ...] = Field(min_length=1)
    env: dict[str, str] = Field(default_factory=dict)


class _Contract(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str
    files: dict[str, str] = Field(default_factory=dict)
    services: tuple[_Service, ...] = ()
    steps: tuple[_Step, ...] = ()

    @field_validator("files")
    @classmethod
    def _check_files(cls, files: dict[str, str]) -> dict[str, str]:
        check_relative_paths(tuple(files))
        if len(files) > CONTRACT_FILES:
            raise ValueError(f"{len(files)} files are more than {CONTRACT_FILES}")
        size = sum(len(text.encode()) for text in files.values())
        if size > CONTRACT_BYTES:
            raise ValueError(f"{size} bytes are more than {CONTRACT_BYTES}")
        return files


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
    why it's refused, naming the first argument at fault: more than :data:`CONTRACT_FILES`
    files or :data:`CONTRACT_BYTES` bytes, a path that isn't relative inside the repository, a
    port outside 1–65535, a ``ready`` URL that isn't ``http://localhost`` on the service's
    port, or a service or step in a workspace other than the two."""
    try:
        contract = _Contract.model_validate(dict(arguments))
    except ValidationError as exc:
        return _refuse(exc)
    terms = ContractTerms(
        text=contract.text,
        files=dict(contract.files),
        services=tuple(
            ServiceSide(service.workspace, service.command, service.port, service.ready)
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
    sides: Sequence[tuple[str, Sequence[ServiceSide | IntegrationStep]]] = (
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
