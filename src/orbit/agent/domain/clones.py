import itertools
import re
from collections.abc import Iterator, Sequence
from urllib.parse import unquote, urlsplit

from orbit.agent.domain.refusals import Refused
from orbit.protocol import (
    INVALID,
    WorkspaceCloning,
    clone_failure_message,
    clone_name,
    looks_like_url,
)

AUTH_HINT = (
    "The server's account needs access to this repository: an SSH key or a git credential helper."
)

_PROGRESS = re.compile(
    r"(?:remote: )?(?P<phase>[A-Z][a-z]+(?: [a-z]+)*): +(?:(?P<percent>\d{1,3})% )?\(?\d"
)
_AUTH = re.compile(
    r"permission denied|authentication failed|could not read (?:username|password)"
    r"|terminal prompts disabled|host key verification failed",
    re.IGNORECASE,
)
_LAST_LINES = 5


def added_url(path: str | None, url: str | None) -> str | None:
    """The ``url`` an ``AddWorkspace`` given ``path`` or ``url`` clones; none when it adds
    ``path``. Raises :class:`Refused` unless exactly one is given and ``url`` is a URL or an
    absolute path."""
    if (path is None) == (url is None):
        raise Refused(INVALID, "Give AddWorkspace a path or a URL, one of them.")
    if url is not None and not (looks_like_url(url) or url.startswith("/")):
        raise Refused(
            INVALID,
            f"Can't clone {url}: give an https://, ssh:// or file:// URL, user@host:path or an"
            " absolute path.",
        )
    return url


def local_clone_source(url: str) -> str | None:
    if url.startswith("/"):
        return url
    if url.startswith("file://"):
        return unquote(urlsplit(url).path)
    return None


def clone_names(name: str) -> Iterator[str]:
    yield name
    yield from (f"{name}-{number}" for number in itertools.count(2))


def clone_progress(url: str, line: str) -> WorkspaceCloning | None:
    found = _PROGRESS.match(line)
    if found is None:
        return None
    percent = found["percent"]
    return WorkspaceCloning(
        url=url,
        name=clone_name(url),
        phase=found["phase"],
        percent=None if percent is None else int(percent),
    )


def clone_served(url: str, workspace: str) -> WorkspaceCloning:
    return WorkspaceCloning(
        url=url, name=clone_name(url), phase="Done", percent=100, workspace=workspace
    )


def clone_failure(url: str, said: Sequence[str]) -> str:
    message = "\n".join(said[-_LAST_LINES:]) or "git said nothing."
    failure = clone_failure_message(url, message)
    if _AUTH.search(message):
        return f"{failure}\n{AUTH_HINT}"
    return failure
