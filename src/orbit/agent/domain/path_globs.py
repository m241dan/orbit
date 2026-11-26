"""Globs over repository-relative git paths: whether one matches a path, with ``*`` within one
directory and ``**`` for any number of them, and whether one can match a git path at all."""

import fnmatch
import re
from bisect import bisect_left
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from functools import lru_cache
from itertools import islice, takewhile

ANY_DIRECTORIES = "**"
"""The part of a glob that stands for any number of directories, none included."""

_SEPARATOR = "/"
"""What separates a path's parts, and a glob's."""

_IN_PART = "[^/]"
"""The regular expression for one character of a path's part."""

_GLOB_PIECE = re.compile(r"\[!?+\]?+[^\]]*+\]|.", re.DOTALL)
"""A piece of a glob's part: a ``[...]`` set, read as :func:`~fnmatch.fnmatchcase` reads it, a
``]`` just after the ``[`` or its ``!`` being one of its characters, or else one character."""

_WILDCARDS = frozenset("*?[")
"""The characters that make a glob's part match more than itself."""

_COMPILED_GLOBS = 4096
"""How many globs' regular expressions are kept, compiled: several times the covers of a large
docs bundle and the paths of a project's triggers."""

_GIT_PATH_NON_PARTS = frozenset({"", ".", ".."})
"""The parts, between slashes, that a repository-relative git path never has."""


def matchable(glob: str) -> bool:
    """Whether ``glob`` can match a git path at all: none of its parts, split at its slashes,
    is one a git path never has, as a leading or trailing ``/``, ``//``, ``.`` or ``..`` make."""
    return _GIT_PATH_NON_PARTS.isdisjoint(glob.split("/"))


def unmatchable_glob(glob: str) -> str:
    """Why ``glob``, a glob :func:`matchable` refuses, is refused, and how to write a
    directory instead."""
    return (
        f'"{glob}" can never match a git path, which neither starts nor ends with "/" and has'
        ' no empty, "." or ".." part; write a directory as "dir/**".'
    )


def matches_path(pattern: str, path: str) -> bool:
    """Whether ``path``, a repository-relative git path, matches ``pattern``, a glob matched
    with :func:`~fnmatch.fnmatchcase` directory by directory, so ``*`` stays within one, but for
    a part that's just ``**``, which stands for any number of directories, none included."""
    return compile_glob(pattern).fullmatch(_SEPARATOR + path) is not None


@dataclass(frozen=True)
class SortedPaths:
    """Repository-relative git paths, sorted, each with a ``/`` in front, as ``rooted``, so
    those under a directory are found by bisection, as :func:`sort_paths` sorts them."""

    rooted: tuple[str, ...]


def sort_paths(paths: Iterable[str]) -> SortedPaths:
    """``paths``, each once, sorted for :func:`is_any_matched`."""
    return SortedPaths(tuple(sorted({_SEPARATOR + path for path in paths})))


def is_any_matched(patterns: Iterable[str], paths: SortedPaths) -> bool:
    """Whether one of ``paths`` matches one of the globs ``patterns``, as :func:`matches_path`
    says, each glob tried only on those that start with what comes before its first wildcard."""
    return any(_is_matched_by(pattern, paths) for pattern in patterns)


def _is_matched_by(pattern: str, paths: SortedPaths) -> bool:
    """Whether one of ``paths`` that starts with what comes before ``pattern``'s first
    wildcard matches it."""
    starting = _select_starting_with(paths, _SEPARATOR + _take_literal_lead(pattern))
    return any(map(compile_glob(pattern).fullmatch, starting))


def _take_literal_lead(pattern: str) -> str:
    """What every path ``pattern`` matches starts with: its characters up to its first
    wildcard, but for a ``/`` just before it, as a last ``**`` matches no directory at all."""
    literal = takewhile(lambda character: character not in _WILDCARDS, pattern)
    return "".join(literal).removesuffix(_SEPARATOR)


def _select_starting_with(paths: SortedPaths, prefix: str) -> Iterator[str]:
    """Those of ``paths``, each with a ``/`` in front, that start with ``prefix``, found by
    bisection."""
    first = bisect_left(paths.rooted, prefix)
    return takewhile(lambda path: path.startswith(prefix), islice(paths.rooted, first, None))


@lru_cache(maxsize=_COMPILED_GLOBS)
def compile_glob(pattern: str) -> re.Pattern[str]:
    """The regular expression that :func:`matches_path` matches against a path with a ``/`` put
    in front, as each part of ``pattern``, split at its slashes, is then ``/`` and one part of the
    path, a part that's just ``**`` being any number of them."""
    parts = pattern.split(_SEPARATOR)
    return re.compile("".join(_translate_part(part) for part in parts), re.DOTALL)


def _translate_part(part: str) -> str:
    """The regular expression for ``part`` of a glob: for ``**``, any number of ``/`` and a
    path's part, which is nothing or ``/`` and anything; else ``/`` and one part
    :func:`~fnmatch.fnmatchcase` would match to it."""
    if part == ANY_DIRECTORIES:
        return f"(?:{_SEPARATOR}.*)?"
    return _SEPARATOR + "".join(_translate_pieces(part))


def _translate_pieces(part: str) -> Iterator[str]:
    """The regular expressions for the pieces of ``part``, a glob's part, none of them able to
    match a ``/``: ``*`` and ``?`` within the part, a ``[...]`` set as
    :func:`~fnmatch.fnmatchcase` reads it, and every other character as itself."""
    return (_translate_piece(piece) for piece in _GLOB_PIECE.findall(part))


def _translate_piece(piece: str) -> str:
    """The regular expression for ``piece``, as :data:`_GLOB_PIECE` splits a glob's part."""
    if piece == "*":
        return f"{_IN_PART}*"
    if piece == "?":
        return _IN_PART
    if len(piece) > 1:
        return f"(?!{_SEPARATOR})" + _strip_class_wrapper(fnmatch.translate(piece))
    return re.escape(piece)


def _strip_class_wrapper(translated: str) -> str:
    """The set ``translated``, what :func:`fnmatch.translate` makes of a ``[...]`` glob,
    without the flags and the end of text it wraps it in."""
    return translated.removeprefix("(?s:").removesuffix(r")\z")
