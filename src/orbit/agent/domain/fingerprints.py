import re
from collections.abc import Sequence
from urllib.parse import urlsplit

_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*://", re.IGNORECASE)
_SCP = re.compile(r"^(?:[^@/]+@)?([^:/]+):(.*)$")
_HASH = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


def normalise_origin(url: str) -> str:
    host, path = _host_and_path(url.strip())
    path = path.strip("/").removesuffix(".git").strip("/")
    return "/".join(part for part in (host.lower(), path) if part)


def _host_and_path(url: str) -> tuple[str, str]:
    if _SCHEME.match(url):
        parts = urlsplit(url)
        return parts.hostname or "", parts.path
    scp = _SCP.match(url)
    return ("", url) if scp is None else (scp[1], scp[2])


def fingerprints_match(a: str, b: str) -> bool:
    roots_a, origin_a = _parsed(a)
    roots_b, origin_b = _parsed(b)
    if not roots_a or roots_a != roots_b:
        return False
    return not origin_a or not origin_b or normalise_origin(origin_a) == normalise_origin(origin_b)


def _parsed(fingerprint: str) -> tuple[frozenset[str], str]:
    *fields, last = fingerprint.split(" ")
    count = 0
    while count < len(fields) and _HASH.fullmatch(fields[count]):
        count += 1
    return frozenset(fields[:count]), " ".join([*fields[count:], last])


def reattached_note(old: str, new: str) -> str:
    return f"Re-attached the sessions of {old}, which moved to {new}."


def lookalikes_note(new: str, olds: Sequence[str]) -> str:
    return f"{new} looks like {', '.join(olds)}; started it as a new workspace."
