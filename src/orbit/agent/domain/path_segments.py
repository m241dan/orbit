"""Path segments: the names, such as workspace ids, that may be one segment of a path."""

import re

_SEGMENT = re.compile(r"[A-Za-z0-9._-]+")


def is_path_segment(name: str) -> bool:
    """Whether ``name``, such as a workspace id or a checkout's name, can be one segment of a
    path and of a git ref: letters, digits, ``.``, ``_`` and ``-`` only, and not ``.`` or
    ``..``."""
    return _SEGMENT.fullmatch(name) is not None and name not in (".", "..")
