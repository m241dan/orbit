from pathlib import Path
from typing import Literal

from orbit.agent.external.git import GitResult, GitUnavailable, git, git_sync

ORBIT_DIR = "orbit"
_COMMON_DIR = ("rev-parse", "--path-format=absolute", "--git-common-dir")


def _answer(result: GitResult) -> str | None:
    return result.text if result.ok else None


def _git_query(path: str, *args: str) -> str | None:
    try:
        return _answer(git_sync(path, *args, stderr=False))
    except GitUnavailable:
        return None


def read_origin_url(path: str) -> str | None:
    return _git_query(path, "remote", "get-url", "origin")


def in_git_work_tree(path: str) -> bool:
    return _git_query(path, "rev-parse", "--is-inside-work-tree") == "true"


type GitPlace = Literal["work-tree", "git-directory", "outside"]

_PLACES: dict[str | None, GitPlace] = {"true": "work-tree", "false": "git-directory"}


def find_git_place(path: str) -> GitPlace:
    """Where the directory ``path`` stands to git. Raises :class:`GitUnavailable` when git can't
    be started, so its caller can tell that from a directory outside a repository."""
    answer = _answer(git_sync(path, "rev-parse", "--is-inside-work-tree", stderr=False))
    return _PLACES.get(answer, "outside")


def git_top_level(path: str) -> str | None:
    return _git_query(path, "rev-parse", "--show-toplevel")


def list_tracked_files(path: str) -> frozenset[str] | None:
    try:
        result = git_sync(path, "ls-files", "-z", stderr=False)
    except GitUnavailable:
        return None
    if not result.ok:
        return None
    names = result.output.decode(errors="surrogateescape").split("\0")
    return frozenset(name for name in names if name)


async def find_git_common_dir(path: str) -> str | None:
    try:
        return _answer(await git(path, *_COMMON_DIR, stderr=False))
    except GitUnavailable:
        return None


def has_git_identity(path: str) -> bool:
    idents = ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT")
    return all(_git_query(path, "var", ident) is not None for ident in idents)


class RepositoryUnreadable(OSError):
    pass


def orbit_dir(workspace: str) -> Path:
    """Raises :class:`RepositoryUnreadable` when a ``.git`` puts ``workspace`` in a repository
    but git can't find its shared git directory or can't be run."""
    try:
        result = git_sync(workspace, *_COMMON_DIR)
    except GitUnavailable as exc:
        return _outside_repository(Path(workspace), str(exc))
    if result.ok:
        return Path(result.text) / ORBIT_DIR
    return _outside_repository(Path(workspace), result.message)


def _outside_repository(workspace: Path, problem: str) -> Path:
    if any((place / ".git").exists() for place in (workspace, *workspace.absolute().parents)):
        raise RepositoryUnreadable(f"Git can't find the repository {workspace} is in: {problem}")
    return workspace / ".orbit"


def workspace_fingerprint(path: str) -> str | None:
    roots = _git_query(path, "rev-list", "--max-parents=0", "HEAD")
    if not roots:
        return None
    origin = _git_query(path, "remote", "get-url", "origin") or ""
    return " ".join([*sorted(roots.split()), origin])
