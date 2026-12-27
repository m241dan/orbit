import re
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from itertools import groupby
from operator import attrgetter
from typing import Final

from orbit.agent.domain.path_globs import matches_path
from orbit.agent.domain.proofs import is_spec_path

TEST_DEFINITIONS: Final = (
    re.compile(r"^\s*(?:async\s+)?def\s+test\w*\s*\("),
    re.compile(r"(?<![\w.$])[xf]?(?:it|test)(?:\.\w+)*\s*\("),
    re.compile(r"\b(?:TYPED_)?TEST(?:_[FP]|_CASE(?:_METHOD)?)?\s*\("),
    re.compile(r"\bSCENARIO\s*\("),
)

SKIP_MARKERS: Final = (
    re.compile(r"\bpytest\.mark\.(?:skip|skipif|xfail)\b"),
    re.compile(r"\bpytest\.(?:skip|xfail)\s*\("),
    re.compile(r"\bunittest\.(?:skip|skipIf|skipUnless|expectedFailure)\b"),
    re.compile(r"^\s*@(?:skip|skipIf|skipUnless|expectedFailure)\b"),
    re.compile(r"\bskipTest\s*\("),
    re.compile(
        r"(?<![\w.$])(?:it|test|describe|context|suite)(?:\.\w+)*\.(?:skip|skipIf|todo|only|fixme)\b"
    ),
    re.compile(r"(?<![\w.$])(?:xit|xtest|xdescribe|xcontext|fit|ftest|fdescribe)\s*\("),
    re.compile(r"\bGTEST_SKIP\b"),
    re.compile(r"\bSKIP\s*\("),
    re.compile(r"\bDISABLED_\w"),
)

ASSERTIONS: Final = (
    re.compile(r"\bassert(?:\b|(?:_\w*|[A-Z]\w*)\s*\()"),
    re.compile(r"\bpytest\.(?:raises|warns)\b"),
    re.compile(r"(?<![\w.$])expect(?:TypeOf)?\s*\("),
    re.compile(r"\b(?:REQUIRE|CHECK)(?:_\w+)?\s*\("),
    re.compile(r"\b(?:EXPECT|ASSERT)_\w+\s*\("),
)

_COMMIT_START: Final = re.compile(r"^commit ", re.MULTILINE)
_FILE_START: Final = re.compile(r"^(?=diff )", re.MULTILINE)
_SAME_PATH: Final = re.compile(r"diff --git a/(?P<old>.+) b/(?P<new>(?P=old))")
_TWO_PATHS: Final = re.compile(r"diff --git a/(?P<old>.+?) b/(?P<new>.+)")
_DELETED_FILE: Final = "deleted file mode"
_HUNK_START: Final = "@@"


@dataclass(frozen=True)
class WeakenedTests:
    """The test files a batch deleted tests in, ``deleted``, added skips in, ``skipped``, and
    removed assertions in, ``loosened``, each sorted once."""

    deleted: tuple[str, ...] = ()
    skipped: tuple[str, ...] = ()
    loosened: tuple[str, ...] = ()


@dataclass(frozen=True)
class _FileDiff:
    old_path: str
    path: str
    deleted: bool
    removed: tuple[str, ...]
    added: tuple[str, ...]


def find_weakened_tests(
    diff: str, test_globs: Collection[str], spec_folder: str | None
) -> WeakenedTests:
    """The test files ``diff``, the text of ``git show --stat --patch`` over a batch's commits,
    weakened: those ``test_globs`` match, outside ``spec_folder`` when there is one."""
    tests = [
        test
        for file in _read_file_diffs(diff)
        if (test := _attribute_test_path(file, test_globs, spec_folder)) is not None
    ]
    by_path = _group_by_path(tests)
    return WeakenedTests(
        deleted=_pick_paths(by_path, _is_deleting_tests),
        skipped=_pick_paths(by_path, _is_adding_skips),
        loosened=_pick_paths(by_path, _is_removing_assertions),
    )


def word_weakened_tests(weakened: WeakenedTests) -> tuple[str, ...]:
    worded = (
        ("deleted tests", weakened.deleted),
        ("added skips", weakened.skipped),
        ("removed assertions", weakened.loosened),
    )
    return tuple(f"This batch {what} in: {', '.join(files)}." for what, files in worded if files)


def _is_test(path: str, test_globs: Collection[str], spec_folder: str | None) -> bool:
    is_spec = spec_folder is not None and is_spec_path(path, spec_folder)
    return not is_spec and any(matches_path(glob, path) for glob in test_globs)


def _attribute_test_path(
    file: _FileDiff, test_globs: Collection[str], spec_folder: str | None
) -> _FileDiff | None:
    if _is_test(file.path, test_globs, spec_folder):
        return file
    if _is_test(file.old_path, test_globs, spec_folder):
        return replace(file, path=file.old_path, deleted=True)
    return None


def _group_by_path(files: Iterable[_FileDiff]) -> list[list[_FileDiff]]:
    path = attrgetter("path")
    return [list(grouped) for _, grouped in groupby(sorted(files, key=path), path)]


def _pick_paths(
    by_path: Iterable[Sequence[_FileDiff]], weakens: Callable[[Sequence[_FileDiff]], bool]
) -> tuple[str, ...]:
    return tuple(files[0].path for files in by_path if weakens(files))


def _is_deleting_tests(files: Sequence[_FileDiff]) -> bool:
    return files[-1].deleted or _count_net(files, TEST_DEFINITIONS) < 0


def _is_adding_skips(files: Sequence[_FileDiff]) -> bool:
    return _count_net(files, SKIP_MARKERS) > 0


def _is_removing_assertions(files: Sequence[_FileDiff]) -> bool:
    return _count_net(files, ASSERTIONS) < 0


def _count_net(files: Iterable[_FileDiff], markers: Sequence[re.Pattern[str]]) -> int:
    return sum(
        _count_marked(file.added, markers) - _count_marked(file.removed, markers) for file in files
    )


def _count_marked(lines: Iterable[str], markers: Sequence[re.Pattern[str]]) -> int:
    return sum(1 for line in lines if any(marker.search(line) for marker in markers))


def _read_file_diffs(diff: str) -> list[_FileDiff]:
    sections = (
        section for commit in _COMMIT_START.split(diff) for section in _FILE_START.split(commit)[1:]
    )
    return [file for file in map(_read_file_diff, sections) if file is not None]


def _read_file_diff(section: str) -> _FileDiff | None:
    lines = section.splitlines()
    paths = _SAME_PATH.fullmatch(lines[0]) or _TWO_PATHS.fullmatch(lines[0])
    if paths is None:
        return None
    deleted = any(line.startswith(_DELETED_FILE) for line in lines)
    hunks = _list_hunk_lines(lines)
    return _FileDiff(
        old_path=paths["old"],
        path=paths["old"] if deleted else paths["new"],
        deleted=deleted,
        removed=_list_changed(hunks, "-"),
        added=_list_changed(hunks, "+"),
    )


def _list_hunk_lines(lines: Sequence[str]) -> Sequence[str]:
    starts = (index for index, line in enumerate(lines) if line.startswith(_HUNK_START))
    return lines[next(starts, len(lines)) :]


def _list_changed(hunks: Iterable[str], sign: str) -> tuple[str, ...]:
    return tuple(line[1:] for line in hunks if line.startswith(sign))
