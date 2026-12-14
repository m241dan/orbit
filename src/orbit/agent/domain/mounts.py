"""What a run's container mounts, before anything is made for it: checkouts of the workspace's
mirror, an identity's runtime state, and the planner's uploads, chosen from its role's
workspace."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from orbit.agent.domain.containers import MountMode
from orbit.agent.domain.roles import Workspace

UPLOADS_TARGET = "/work/.orbit-uploads"
"""Where the planner's container mounts the repository's uploads folder."""

CODER = "coder"
"""The target of the coder's own checkout, kept between tasks; every other checkout is a run's
own, made for it and dropped after it."""

MountsFor = Literal["conversational-planner", "other-run"]
"""Whose run the mounts are for: the planner's conversation, which also reads the uploads, or
any other."""

_CHECKOUT_MODES: Mapping[Workspace, MountMode] = {
    "worktree": "writable",
    "snapshot": "read-only",
    "copy": "writable",
    "checkout": "read-only",
}
"""How each kind of workspace with a checkout mounts it; ``none`` has none."""


@dataclass(frozen=True)
class CheckoutMount:
    """A checkout of the workspace ``workspace_id``'s mirror at ``commit``, mounted as ``mode``
    says: the coder's own when ``target`` is :data:`CODER`, else a run's own, named for
    ``target``, the workspace kind it's made for."""

    workspace_id: str
    commit: str
    target: str
    mode: MountMode


@dataclass(frozen=True)
class RuntimeStateMount:
    """The state the runtime ``runtime`` keeps for the identity ``identity``."""

    identity: str
    runtime: str


@dataclass(frozen=True)
class UploadsMount:
    """The workspace ``workspace_id``'s uploads folder, mounted read-only at ``target``."""

    workspace_id: str
    target: str


Mount = CheckoutMount | RuntimeStateMount | UploadsMount
"""Something a run's container mounts."""


def choose_mounts(
    kind: Workspace, commit: str, workspace_id: str, conversational_planner: MountsFor
) -> tuple[Mount, ...]:
    """The mounts of a run whose role works in ``kind``, in the workspace ``workspace_id`` at
    ``commit``: the coder's checkout writable for ``worktree``; a checkout at ``commit``
    read-only for ``snapshot`` and ``checkout``, and writable, thrown away after the run, for
    ``copy``; none for ``none``. The planner's conversation also gets the uploads folder at
    :data:`UPLOADS_TARGET`."""
    checkouts = _choose_checkouts(kind, commit, workspace_id)
    uploads = (
        (UploadsMount(workspace_id, UPLOADS_TARGET),)
        if conversational_planner == "conversational-planner"
        else ()
    )
    return (*checkouts, *uploads)


def _choose_checkouts(kind: Workspace, commit: str, workspace_id: str) -> tuple[Mount, ...]:
    """The checkout a run whose role works in ``kind`` mounts, as :func:`choose_mounts` says."""
    mode = _CHECKOUT_MODES.get(kind)
    if mode is None:
        return ()
    target = CODER if kind == "worktree" else kind
    return (CheckoutMount(workspace_id, commit, target, mode),)
