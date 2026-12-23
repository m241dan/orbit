from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from orbit.agent.domain.ownership import WorkspaceOwner
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.workspaces import RegisteredWorkspace
from orbit.protocol import INVALID
from orbit.wording import counted, join_in_words

type LandedIn = Literal["repository", "mirror"]
CHECKOUT = "in the coder's checkout"


class PurgeRefused(Refused):
    def __init__(self, message: str, code: str = INVALID) -> None:
        super().__init__(code, message)


@dataclass(frozen=True)
class Purged:
    workspace: RegisteredWorkspace
    sessions: int
    fallback_files: int
    uploads: int
    clone: str | None


def word_forgotten(purged: Purged) -> str:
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
    return [f"whatever it holds, which can't be checked: {problem}"]


def word_checkout_losses(
    changed: int, stashes: int, branch: str, unlanded: int, landed_in: LandedIn
) -> list[str]:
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
    return [f"whatever the coder's checkout holds, which can't be checked: {problem}"]


@dataclass(frozen=True)
class PurgeLosses:
    clone: tuple[str, ...] = ()
    checkouts: tuple[str, ...] = ()


def word_purge_refusal(workspace: RegisteredWorkspace, losses: PurgeLosses) -> str:
    parts = [
        f"deleting its {deleted} would lose {'; '.join(lines)}"
        for deleted, lines in (("clone", losses.clone), ("checkouts", losses.checkouts))
        if lines
    ]
    return f"Can't purge {workspace.path}: {'; '.join(parts)}."


def check_purgeable(workspace: RegisteredWorkspace, losses: PurgeLosses) -> None:
    """Raises :class:`PurgeRefused` when purging ``workspace`` would lose any of ``losses``."""
    if losses.clone or losses.checkouts:
        raise PurgeRefused(word_purge_refusal(workspace, losses))


def word_unregistered(key: str) -> str:
    return f"No workspace is registered at {key}."


def word_owned_refusal(workspace: str, owner: WorkspaceOwner) -> str:
    return f"Can't purge {workspace}: {owner.described} owns its repository."


def word_locked_refusal(workspace: str, owner: WorkspaceOwner) -> str:
    return f"Can't forget {workspace}: {owner.described} holds its lock."


def word_served_refusal(workspace: str, url: str) -> str:
    return (
        f"Can't forget {workspace}: the orbit serve at {url} serves it; remove it there with its"
        " sessions, or stop that server first."
    )
