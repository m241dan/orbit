import re

_URL = re.compile(r"(?:https|ssh|file)://\S+|[^@/:\s]+@[^@/:\s]+:\S+")
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


def looks_like_url(text: str) -> bool:
    return _URL.fullmatch(text) is not None


def clone_name(url: str) -> str:
    last = re.split(r"[/:]", url.rstrip("/"))[-1]
    name = _UNSAFE.sub("-", last.removesuffix(".git")).strip(".-")
    return name or "repository"


def clone_failure_message(url: str, detail: str) -> str:
    return f"Couldn't clone {url}: {detail}"
