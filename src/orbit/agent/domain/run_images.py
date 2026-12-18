"""The image each role's run starts from while habitats are on: the habitat builder's, and the
planner's until its repository's habitat is proven, the bootstrap image with the agent slice
added; every other role's, the slice its repository's habitat was last proven on, or none, its
work refused, while there's none."""

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass

from orbit.agent.domain.habitats import HabitatRecord, find_proven_slice
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.roles import Role, check_enabled
from orbit.agent.domain.triggers import Trigger, is_review_trigger
from orbit.protocol import HABITAT_BUILDER, PLANNER
from orbit.protocol.habitats import (
    HABITAT_NOT_READY,
    find_work_refusal_code,
    word_work_refusal,
)

EXEMPT_ROLES = frozenset({PLANNER, HABITAT_BUILDER})
"""The roles whose work starts before their repository's habitat is proven."""


@dataclass(frozen=True)
class HabitatNotReady:
    """A role's run that can't start, as its repository has no proven habitat yet."""


def check_habitat_ready(role: str | None, record: HabitatRecord | None) -> HabitatNotReady | None:
    """Why work of ``role``, or of any role but the :data:`EXEMPT_ROLES` when none is named,
    can't start with the habitat ``record`` keeps, ``None`` if none is detected yet: it has no
    slice proven, while rebuilt or stale even; none if it can."""
    if role in EXEMPT_ROLES or find_proven_slice(record) is not None:
        return None
    return HabitatNotReady()


def is_exempt_trigger(name: str, trigger: Trigger | None) -> bool:
    """Whether the trigger ``name``, ``trigger``, none if there's no such trigger, starts only
    the :data:`EXEMPT_ROLES`' work, which needs no proven habitat: it queues tasks for none but
    them, and is neither a review's nor one that runs checks."""
    if trigger is None or is_review_trigger(name) or trigger.checks is not None:
        return False
    return set(trigger.roles) <= EXEMPT_ROLES


@dataclass(frozen=True)
class BootstrapRun:
    """A role's run that starts from the bootstrap slice."""


def choose_run_start(
    role: str, record: HabitatRecord | None
) -> str | BootstrapRun | HabitatNotReady:
    """What a run of ``role`` starts from with the habitat ``record`` keeps, ``None`` if none is
    detected yet: the bootstrap slice for the habitat builder; else the slice the habitat was last
    proven on, while rebuilt or stale even; else the bootstrap slice for the planner, and for any
    other role, the run refused."""
    if role == HABITAT_BUILDER:
        return BootstrapRun()
    proven_slice = find_proven_slice(record)
    if proven_slice is not None:
        return proven_slice
    return check_habitat_ready(role, record) or BootstrapRun()


def choose_kept_images(
    record: HabitatRecord | None, bootstrap_slices: Collection[str], held: Collection[str]
) -> frozenset[str]:
    """The ids of the images removing a workspace's own keeps, with the habitat ``record``
    keeps, ``None`` if none is detected yet, the ``bootstrap_slices`` remembered and the digests
    runs ``held`` now: the record's image and slice, its last proven ones while it's rebuilt,
    broken or stale, as runs start from that slice, as :func:`choose_run_start` says; every
    bootstrap slice; and every digest a run still starts its containers from, superseded or
    not."""
    digests = () if record is None else (record.habitat_digest, record.slice_digest)
    return (
        frozenset(digest for digest in digests if digest is not None)
        | frozenset(bootstrap_slices)
        | frozenset(held)
    )


def refuse_unready() -> Refused:
    """The refusal of a command that would start a role's work before its repository's habitat
    is proven, coded and worded as :mod:`orbit.protocol.habitats` says."""
    return Refused(find_work_refusal_code(HABITAT_NOT_READY), word_work_refusal(HABITAT_NOT_READY))


def check_role_work(
    roles: Mapping[str, Role], role: str, ready: Callable[[str | None], bool]
) -> None:
    """Refuse work of ``role``, such as its draft accepted, if it's disabled among ``roles``,
    as :func:`~orbit.agent.domain.roles.check_enabled` says, or ``ready`` says its
    repository's habitat isn't ready for it, as :func:`refuse_unready` words it."""
    check_enabled(roles, role)
    if not ready(role):
        raise refuse_unready()
