import fnmatch
import re
from bisect import bisect_left
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from functools import lru_cache
from itertools import islice, takewhile

ANY_DIRECTORIES = "**"

_SEPARATOR = "/"

_IN_PART = "[^/]"

_GLOB_PIECE = re.compile(r"\[!?+\]?+[^\]]*+\]|.", re.DOTALL)

_WILDCARDS = frozenset("*?[")

_COMPILED_GLOBS = 4096

_GIT_PATH_NON_PARTS = frozenset({"", ".", ".."})


def matchable(glob: str) -> bool:
    return _GIT_PATH_NON_PARTS.isdisjoint(glob.split("/"))


def unmatchable_glob(glob: str) -> str:
    return (
        f'"{glob}" can never match a git path, which neither starts nor ends with "/" and has'
        ' no empty, "." or ".." part; write a directory as "dir/**".'
    )


def matches_path(pattern: str, path: str) -> bool:
    return compile_glob(pattern).fullmatch(_SEPARATOR + path) is not None


@dataclass(frozen=True)
class SortedPaths:
    """Paths each with a ``/`` in front, sorted for bisection, as :func:`sort_paths` makes
    them."""

    rooted: tuple[str, ...]


def sort_paths(paths: Iterable[str]) -> SortedPaths:
    return SortedPaths(tuple(sorted({_SEPARATOR + path for path in paths})))


def is_any_matched(patterns: Iterable[str], paths: SortedPaths) -> bool:
    return any(_is_matched_by(pattern, paths) for pattern in patterns)


def _is_matched_by(pattern: str, paths: SortedPaths) -> bool:
    starting = _select_starting_with(paths, _SEPARATOR + _take_literal_lead(pattern))
    return any(map(compile_glob(pattern).fullmatch, starting))


def _take_literal_lead(pattern: str) -> str:
    literal = takewhile(lambda character: character not in _WILDCARDS, pattern)
    return "".join(literal).removesuffix(_SEPARATOR)


def _select_starting_with(paths: SortedPaths, prefix: str) -> Iterator[str]:
    first = bisect_left(paths.rooted, prefix)
    return takewhile(lambda path: path.startswith(prefix), islice(paths.rooted, first, None))


@lru_cache(maxsize=_COMPILED_GLOBS)
def compile_glob(pattern: str) -> re.Pattern[str]:
    parts = pattern.split(_SEPARATOR)
    return re.compile("".join(_translate_part(part) for part in parts), re.DOTALL)


def _translate_part(part: str) -> str:
    if part == ANY_DIRECTORIES:
        return f"(?:{_SEPARATOR}.*)?"
    return _SEPARATOR + "".join(_translate_pieces(part))


def _translate_pieces(part: str) -> Iterator[str]:
    return (_translate_piece(piece) for piece in _GLOB_PIECE.findall(part))


def _translate_piece(piece: str) -> str:
    if piece == "*":
        return f"{_IN_PART}*"
    if piece == "?":
        return _IN_PART
    if len(piece) > 1:
        return f"(?!{_SEPARATOR})" + _strip_class_wrapper(fnmatch.translate(piece))
    return re.escape(piece)


def _strip_class_wrapper(translated: str) -> str:
    return translated.removeprefix("(?s:").removesuffix(r")\z")
