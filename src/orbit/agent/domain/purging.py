"""Purging a workspace: what deleting a clone orbit made, or the coder's checkout, would lose,
what keeps it from being purged and what purging it deleted."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from orbit.agent.domain.ownership import WorkspaceOwner
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.workspaces import RegisteredWorkspace
from orbit.protocol import INVALID
from orbit.wording import counted, join_in_words

type LandedIn = Literal["repository", "mirror"]
"""What the coder's checkout's commits are counted against: the main repository, or, once
that's gone, the workspace's mirror."""
CHECKOUT = "in the coder's checkout"
"""Where the losses :func:`word_checkout_losses` words are."""


class PurgeRefused(Refused):
    """A workspace isn't purged, for the reason the message gives, refused as ``code``, having
    deleted nothing."""

    def __init__(self, message: str, code: str = INVALID) -> None:
        super().__init__(code, message)


@dataclass(frozen=True)
class Purged:
    """What purging the ``workspace`` deleted: its ``sessions``, its ``fallback_files``, the
    files in its ``uploads`` directory and, for a clone orbit made, the ``clone`` directory."""

    workspace: RegisteredWorkspace
    sessions: int
    fallback_files: int
    uploads: int
    clone: str | None


def word_forgotten(purged: Purged) -> str:
    """What's said once ``purged`` is purged: what was deleted, naming its sessions and fallback
    files always, its uploads only when there were some and, for a clone, its directory last."""
    uploads = [counted(purged.uploads, "upload")] if purged.uploads else []
    clone = [f"its clone {purged.clone}"] if purged.clone is not None else []
    deleted = [
        counted(purged.sessions, "session"),
        counted(purged.fallback_files, "fallback file"),
        *uploads,
        *clone,
    ]
    return f"Forgot {purged.workspace.path}: deleted {join_in_words(deleted)}."


def word_clone_losses(
    changed: int, stashes: int, unpushed: Sequence[tuple[str, int]], detached: int
) -> list[str]:
    """What deleting a clone would lose, a short line each: its ``changed`` files not committed,
    its ``stashes``, for each branch in ``unpushed``, by name, the commits on it its remote
    doesn't have and the ``detached`` commits on its HEAD that neither a branch nor its remote
    has; none when it would lose nothing."""
    return [
        *([f"uncommitted changes to {counted(changed, 'file')}"] if changed else []),
        *([counted(stashes, "stash", "stashes")] if stashes else []),
        *(
            f"{counted(count, 'commit')} on {branch} not on its remote"
            for branch, count in unpushed
            if count
        ),
        *(
            [f"{counted(detached, 'commit')} on a detached HEAD not on its remote"]
            if detached
            else []
        ),
    ]


def word_unchecked_clone(problem: str) -> list[str]:
    """What deleting a clone whose work can't be checked, for the ``problem`` given, would lose,
    as far as anyone can tell: perhaps anything."""
    return [f"whatever it holds, which can't be checked: {problem}"]


def word_checkout_losses(
    changed: int, stashes: int, branch: str, unlanded: int, landed_in: LandedIn
) -> list[str]:
    """What deleting the coder's checkout would lose, a short line each: its ``changed`` files
    not committed, its ``stashes`` and the ``unlanded`` commits on its ``branch`` that what it's
    ``landed_in`` doesn't have; none when it would lose nothing."""
    missing_from = "the repository" if landed_in == "repository" else "its mirror"
    return [
        *([f"uncommitted changes to {counted(changed, 'file')} {CHECKOUT}"] if changed else []),
        *([f"{counted(stashes, 'stash', 'stashes')} {CHECKOUT}"] if stashes else []),
        *(
            [f"{counted(unlanded, 'commit')} on {branch} {CHECKOUT} not in {missing_from}"]
            if unlanded
            else []
        ),
    ]


def word_unchecked_checkout(problem: str) -> list[str]:
    """What deleting the coder's checkout, whose work can't be checked for the ``problem``
    given, would lose, as far as anyone can tell: perhaps anything."""
    return [f"whatever the coder's checkout holds, which can't be checked: {problem}"]


@dataclass(frozen=True)
class PurgeLosses:
    """What purging a workspace would lose, a short line each: what deleting the directory of a
    clone orbit made would lose, its ``clone`` lines, and what deleting its checkouts would
    lose, its ``checkouts`` lines; none of either when it would lose nothing."""

    clone: tuple[str, ...] = ()
    checkouts: tuple[str, ...] = ()


def word_purge_refusal(workspace: RegisteredWorkspace, losses: PurgeLosses) -> str:
    """Why ``workspace`` isn't purged: deleting its clone would lose the ``losses``' clone
    lines, and deleting its checkouts their checkout lines, naming each part that has some,
    the clone first."""
    parts = [
        f"deleting its {deleted} would lose {'; '.join(lines)}"
        for deleted, lines in (("clone", losses.clone), ("checkouts", losses.checkouts))
        if lines
    ]
    return f"Can't purge {workspace.path}: {'; '.join(parts)}."


def check_purgeable(workspace: RegisteredWorkspace, losses: PurgeLosses) -> None:
    """Refuse purging ``workspace`` as ``invalid`` if deleting its clone or its checkouts would
    lose anything, listing the ``losses``."""
    if losses.clone or losses.checkouts:
        raise PurgeRefused(word_purge_refusal(workspace, losses))


def word_unregistered(key: str) -> str:
    """Why the workspace whose path or id is ``key`` isn't purged: none is registered so."""
    return f"No workspace is registered at {key}."


def word_owned_refusal(workspace: str, owner: WorkspaceOwner) -> str:
    """Why the workspace ``workspace`` isn't purged: another orbit, the ``owner``, owns its
    repository."""
    return f"Can't purge {workspace}: {owner.described} owns its repository."


def word_locked_refusal(workspace: str, owner: WorkspaceOwner) -> str:
    """Why the workspace ``workspace`` isn't forgotten: another orbit, the ``owner``, holds its
    workspace lock."""
    return f"Can't forget {workspace}: {owner.described} holds its lock."


def word_served_refusal(workspace: str, url: str) -> str:
    """Why the workspace ``workspace`` isn't forgotten: the ``orbit serve`` running at ``url``
    serves it."""
    return (
        f"Can't forget {workspace}: the orbit serve at {url} serves it; remove it there with its"
        " sessions, or stop that server first."
    )
