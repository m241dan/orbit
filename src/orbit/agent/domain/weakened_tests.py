import re
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from itertools import groupby
from operator import attrgetter
from typing import Final

from orbit.agent.domain.file_patches import FileChange, FilePatch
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


@dataclass(frozen=True)
class WeakenedTests:
    """The test files a batch deleted tests in, ``deleted``, added skips in, ``skipped``, and
    removed assertions in, ``loosened``, each sorted once."""

    deleted: tuple[str, ...] = ()
    skipped: tuple[str, ...] = ()
    loosened: tuple[str, ...] = ()


@dataclass(frozen=True)
class _TestFile:
    path: str
    change: FileChange
    removed: tuple[str, ...]
    added: tuple[str, ...]


def find_weakened_tests(
    patches: Iterable[FilePatch], test_globs: Collection[str], spec_folder: str | None
) -> WeakenedTests:
    """The test files ``patches``, a batch's commits' file patches oldest first, weakened: those
    ``test_globs`` match, outside ``spec_folder`` when there is one."""
    tests = [
        test
        for patch in patches
        if (test := _attribute_test_path(patch, test_globs, spec_folder)) is not None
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
    patch: FilePatch, test_globs: Collection[str], spec_folder: str | None
) -> _TestFile | None:
    if patch.change != "deleted" and _is_test(patch.new_path, test_globs, spec_folder):
        return _TestFile(patch.new_path, patch.change, patch.removed, patch.added)
    if _is_test(patch.old_path, test_globs, spec_folder):
        return _TestFile(patch.old_path, "deleted", patch.removed, patch.added)
    return None


def _group_by_path(files: Iterable[_TestFile]) -> list[list[_TestFile]]:
    path = attrgetter("path")
    return [list(grouped) for _, grouped in groupby(sorted(files, key=path), path)]


def _pick_paths(
    by_path: Iterable[Sequence[_TestFile]], weakens: Callable[[Sequence[_TestFile]], bool]
) -> tuple[str, ...]:
    return tuple(files[0].path for files in by_path if weakens(files))


def _is_deleting_tests(files: Sequence[_TestFile]) -> bool:
    return files[-1].change == "deleted" or _count_net(files, TEST_DEFINITIONS) < 0


def _is_adding_skips(files: Sequence[_TestFile]) -> bool:
    return _count_net(files, SKIP_MARKERS) > 0


def _is_removing_assertions(files: Sequence[_TestFile]) -> bool:
    return _count_net(files, ASSERTIONS) < 0


def _count_net(files: Iterable[_TestFile], markers: Sequence[re.Pattern[str]]) -> int:
    return sum(
        _count_marked(file.added, markers) - _count_marked(file.removed, markers) for file in files
    )


def _count_marked(lines: Iterable[str], markers: Sequence[re.Pattern[str]]) -> int:
    return sum(1 for line in lines if any(marker.search(line) for marker in markers))
