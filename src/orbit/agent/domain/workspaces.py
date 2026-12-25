from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum, auto

from orbit.agent.domain.activity import Activity, doing
from orbit.agent.domain.refusals import Refused, unknown
from orbit.protocol import BUSY, INVALID, UNKNOWN, WRONG_SESSION
from orbit.wording import join_in_words, noun

ATTACH_FIRST = "Attach a session first."


def served_workspace(workspace: str, served: Sequence[str]) -> str:
    """Raises :class:`Refused`, coded ``unknown``, naming the workspaces ``served``, unless
    ``workspace`` is one."""
    if workspace in served:
        return workspace
    if not served:
        raise Refused(UNKNOWN, f"No workspace {workspace!r}; none is served.")
    raise unknown(f"No workspace {workspace!r}", _listing(served), served)


def addressed_workspace(addressed: str | None, attached: str | None, served: Sequence[str]) -> str:
    """Raises :class:`Refused`, coded ``unknown`` for a workspace not served, ``invalid`` before
    the connection is attached, and ``wrong_session`` for one served but not attached."""
    if addressed is not None:
        served_workspace(addressed, served)
    if attached is None:
        raise Refused(INVALID, ATTACH_FIRST)
    if addressed is not None and addressed != attached:
        message = (
            f"Workspace {addressed!r} isn't the one attached; this connection is attached to "
            f"{attached}."
        )
        raise Refused(WRONG_SESSION, message)
    return attached


def _listing(served: Sequence[str]) -> str:
    return f"the {noun(len(served), 'workspace')} served {noun(len(served), 'is', 'are')}"


LOCAL_ONLY = "A local orbit works on one repository; run orbit serve to work on several."


class PathKind(Enum):
    MISSING = auto()
    FILE = auto()
    DIRECTORY = auto()


def check_addable(path: str, *, absolute: bool) -> None:
    """Raises :class:`Refused`, coded ``invalid``, unless ``absolute``."""
    if not absolute:
        raise Refused(INVALID, f"Can't add {path}: give the absolute path to a directory.")


def check_directory(path: str, kind: PathKind) -> None:
    """Raises :class:`Refused` unless ``kind`` is a directory: coded ``unknown`` when there's
    nothing there, ``invalid`` for a file."""
    if kind is PathKind.MISSING:
        raise Refused(UNKNOWN, f"Can't add {path}: there's nothing there.")
    if kind is PathKind.FILE:
        raise Refused(INVALID, f"Can't add {path}: it isn't a directory.")


def word_no_work_tree(path: str) -> str:
    return f"{path} is a bare git repository or a git directory, with no work tree; add a clone."


def word_not_repository(path: str) -> str:
    return (
        f"{path} isn't a git repository, and Orbit runs agents only in git repositories; run git"
        " init there."
    )


def check_removable(workspace: str, activity: Activity, viewed: Sequence[str]) -> None:
    """Raises :class:`Refused`, coded ``busy``, while ``activity`` runs anything or other
    connections view the sessions ``viewed``."""
    work = doing(activity)
    if work is not None:
        raise Refused(BUSY, f"Can't remove {workspace}: {work}.")
    if viewed:
        sessions = noun(len(viewed), "session")
        views = f"another frontend views its {sessions} {join_in_words(viewed)}"
        raise Refused(BUSY, f"Can't remove {workspace}: {views}.")


@dataclass(frozen=True)
class RegisteredWorkspace:
    id: str
    path: str
    served: bool
    managed: bool
