import re

_SEGMENT = re.compile(r"[A-Za-z0-9._-]+")


def is_path_segment(name: str) -> bool:
    return _SEGMENT.fullmatch(name) is not None and name not in (".", "..")
