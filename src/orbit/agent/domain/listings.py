from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from orbit.agent.domain.refusals import Refused
from orbit.protocol import INVALID, UNKNOWN, DirectoryEntry, DirectoryListing
from orbit.wording import word_os_error

MAX_ENTRIES = 2000

LOCAL_BROWSING = "A local orbit works on one repository; run orbit serve to browse for others."


@dataclass(frozen=True)
class FoundDirectory:
    name: str
    path: str
    is_repository: bool
    target: str | None = None


def check_listable(path: str, *, absolute: bool) -> None:
    """Raises :class:`Refused`, coded ``invalid``, unless ``path`` is ``absolute``."""
    if not absolute:
        raise Refused(INVALID, f"Can't list {path}: give the absolute path to a directory.")


def check_inside(path: str, root: str | None, *, inside: bool) -> None:
    """Raises :class:`Refused`, coded ``invalid``, when there's a ``root`` and ``path`` isn't
    ``inside`` it."""
    if root is not None and not inside:
        raise Refused(INVALID, f"{path} is outside the browsable root {root}.")


def unreadable(path: str, error: OSError) -> Refused:
    if isinstance(error, FileNotFoundError):
        return Refused(UNKNOWN, f"Can't list {path}: there's nothing there.")
    if isinstance(error, PermissionError):
        return Refused(INVALID, f"Permission denied: {path}")
    if isinstance(error, NotADirectoryError):
        return Refused(INVALID, f"Can't list {path}: it isn't a directory.")
    return Refused(INVALID, f"Can't list {path}: {word_os_error(error)}")


def listing(
    path: str, parent: str | None, found: Sequence[FoundDirectory], served: Mapping[str, str]
) -> DirectoryListing:
    ordered = sorted(found, key=_order)[:MAX_ENTRIES]
    return DirectoryListing(
        path=path,
        parent=parent,
        entries=tuple(_entry(directory, served) for directory in ordered),
        truncated=len(found) > MAX_ENTRIES,
        total=len(found),
    )


def _order(directory: FoundDirectory) -> tuple[bool, str, str]:
    return (not directory.is_repository, directory.name.lstrip(".").casefold(), directory.name)


def _entry(directory: FoundDirectory, served: Mapping[str, str]) -> DirectoryEntry:
    return DirectoryEntry(
        name=directory.name,
        is_repository=directory.is_repository,
        workspace=served.get(directory.path),
        hidden=directory.name.startswith("."),
        target=directory.target,
    )
