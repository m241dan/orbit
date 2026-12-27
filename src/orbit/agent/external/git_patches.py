import re
from collections.abc import Sequence
from itertools import pairwise
from typing import Final

from orbit.agent.domain.file_patches import FileChange, FilePatch

PATCH_FLAGS: Final = (
    "--format=",
    "--patch",
    "--text",
    "--no-color",
    "--no-ext-diff",
    "--no-textconv",
    "--no-relative",
    "--no-show-signature",
    "--src-prefix=a/",
    "--dst-prefix=b/",
    "--find-renames",
)

_SECTION_START: Final = "diff "
_GIT_SECTION_START: Final = "diff --git "
_HUNK_START: Final = "@@"
_NO_FILE: Final = "/dev/null"
_OLD_PREFIX: Final = "a/"
_OLD_NAMES: Final = (("rename from ", ""), ("--- ", _OLD_PREFIX))
_NEW_NAMES: Final = (("rename to ", ""), ("+++ ", "b/"))
_CHANGES: Final[tuple[tuple[str, FileChange], ...]] = (
    ("deleted file mode ", "deleted"),
    ("new file mode ", "added"),
)
_QUOTED: Final = re.compile(r'"((?:[^"\\]|\\.)*)"')
_ESCAPE: Final = re.compile(r"\\([0-7]{3}|.)")
_ESCAPES: Final = {"a": "\a", "b": "\b", "t": "\t", "n": "\n", "v": "\v", "f": "\f", "r": "\r"}


def read_file_patches(shown: str) -> list[FilePatch]:
    """The file patches in ``shown``, what ``git show`` printed with :data:`PATCH_FLAGS`, in
    the order shown; a merge's combined diff is left out."""
    lines = shown.split("\n")
    starts = [index for index, line in enumerate(lines) if line.startswith(_SECTION_START)]
    sections = (lines[start:end] for start, end in pairwise([*starts, len(lines)]))
    return [_read_file_patch(section) for section in sections if _is_git_section(section)]


def _is_git_section(section: Sequence[str]) -> bool:
    return section[0].startswith(_GIT_SECTION_START)


def _read_file_patch(section: Sequence[str]) -> FilePatch:
    hunk_start = _find_hunk_start(section)
    headers = section[1:hunk_start]
    hunks = section[hunk_start:]
    same_path = _read_header_path(section[0])
    return FilePatch(
        old_path=_find_named(headers, _OLD_NAMES) or same_path,
        new_path=_find_named(headers, _NEW_NAMES) or same_path,
        change=_find_change(headers),
        removed=_list_changed(hunks, "-"),
        added=_list_changed(hunks, "+"),
    )


def _find_hunk_start(section: Sequence[str]) -> int:
    starts = (index for index, line in enumerate(section) if line.startswith(_HUNK_START))
    return next(starts, len(section))


def _find_change(headers: Sequence[str]) -> FileChange:
    changes = (change for prefix, change in _CHANGES for line in headers if line.startswith(prefix))
    return next(changes, "changed")


def _list_changed(hunks: Sequence[str], sign: str) -> tuple[str, ...]:
    return tuple(line[1:] for line in hunks if line.startswith(sign))


def _read_header_path(header: str) -> str:
    names = header.removeprefix(_GIT_SECTION_START)
    quoted = _QUOTED.match(names)
    if quoted is not None:
        return _decode_quoted(quoted[1]).removeprefix(_OLD_PREFIX)
    return names[len(_OLD_PREFIX) : (len(names) - 1) // 2]


def _find_named(headers: Sequence[str], names: Sequence[tuple[str, str]]) -> str | None:
    named = (
        _read_name(line.removeprefix(name), prefix)
        for name, prefix in names
        for line in headers
        if line.startswith(name)
    )
    return next((path for path in named if path is not None), None)


def _read_name(name: str, prefix: str) -> str | None:
    trimmed = name.removesuffix("\t")
    if trimmed == _NO_FILE:
        return None
    quoted = _QUOTED.fullmatch(trimmed)
    unquoted = trimmed if quoted is None else _decode_quoted(quoted[1])
    return unquoted.removeprefix(prefix)


def _decode_quoted(body: str) -> str:
    parts = _ESCAPE.split(body)
    return b"".join(
        part.encode() if index % 2 == 0 else _read_escape(part) for index, part in enumerate(parts)
    ).decode(errors="replace")


def _read_escape(escape: str) -> bytes:
    if len(escape) == 3:
        return bytes([int(escape, 8)])
    return _ESCAPES.get(escape, escape).encode()
