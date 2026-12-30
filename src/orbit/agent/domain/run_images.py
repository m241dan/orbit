from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from enum import Enum, auto
from typing import Literal, assert_never

from orbit.agent.domain.habitats import HabitatRecord, find_proven_slice
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.roles import Role, check_enabled
from orbit.agent.domain.triggers import Trigger, is_review_trigger
from orbit.protocol import HABITAT_BUILDER, PLANNER, WorkspaceLevel
from orbit.protocol.habitats import (
    HABITAT_NOT_READY,
    NOT_A_REPOSITORY,
    WorkRefusal,
    find_work_refusal_code,
    word_work_refusal,
)

EXEMPT_ROLES = frozenset({PLANNER, HABITAT_BUILDER})


def check_habitat_ready(role: str | None, record: HabitatRecord | None) -> WorkRefusal | None:
    if role in EXEMPT_ROLES or find_proven_slice(record) is not None:
        return None
    return HABITAT_NOT_READY


WorkspaceKind = Literal["repository", "directory"]


class DetectionPhase(Enum):
    NOT_STARTED = auto()
    DETECTING = auto()
    DETECTED = auto()


def refuse_workspace_work(
    role: str | None,
    record: HabitatRecord | None,
    workspace: WorkspaceKind,
    phase: DetectionPhase,
) -> WorkRefusal | None:
    if workspace == "directory":
        return NOT_A_REPOSITORY
    return _refuse_repository(role, record, phase)


def _refuse_repository(
    role: str | None, record: HabitatRecord | None, phase: DetectionPhase
) -> WorkRefusal | None:
    if phase is DetectionPhase.NOT_STARTED:
        return None
    return check_habitat_ready(role, record)


def is_exempt_trigger(name: str, trigger: Trigger | None) -> bool:
    if trigger is None or is_review_trigger(name) or trigger.checks is not None:
        return False
    return set(trigger.roles) <= EXEMPT_ROLES


@dataclass(frozen=True)
class BootstrapRun:
    pass


@dataclass(frozen=True)
class RefusedRun:
    reason: WorkRefusal


def choose_run_start(
    role: str, level: WorkspaceLevel, record: HabitatRecord | None
) -> str | BootstrapRun | RefusedRun:
    reason = check_habitat_ready(role, record)
    if reason is not None:
        return RefusedRun(reason)
    if role == HABITAT_BUILDER:
        return BootstrapRun()
    match level:
        case "none" | "read" | "write":
            return BootstrapRun()
        case "shell":
            return _choose_shell_start(record)
        case _:
            assert_never(level)


def _choose_shell_start(record: HabitatRecord | None) -> str | BootstrapRun:
    proven_slice = find_proven_slice(record)
    return BootstrapRun() if proven_slice is None else proven_slice


def choose_kept_images(
    record: HabitatRecord | None,
    bootstrap_slices: Collection[str],
    held: Collection[str],
    recipes: Collection[str],
) -> frozenset[str]:
    """The images an image removal keeps: ``record``'s, the ``bootstrap_slices``, those runs
    ``held`` and those proven for a task's own recipe, ``recipes``."""
    digests = () if record is None else (record.habitat_digest, record.slice_digest)
    return (
        frozenset(digest for digest in digests if digest is not None)
        | frozenset(bootstrap_slices)
        | frozenset(held)
        | frozenset(recipes)
    )


def refuse_work(reason: WorkRefusal) -> Refused:
    return Refused(find_work_refusal_code(reason), word_work_refusal(reason))


def check_role_work(
    roles: Mapping[str, Role], role: str, refuse_work: Callable[[str | None], WorkRefusal | None]
) -> None:
    """Raises :class:`Refused` if ``role`` is disabled among ``roles`` or ``refuse_work`` gives why
    its work may not start."""
    check_enabled(roles, role)
    _raise_if_refused(refuse_work(role))


def _raise_if_refused(reason: WorkRefusal | None) -> None:
    if reason is not None:
        raise refuse_work(reason)
