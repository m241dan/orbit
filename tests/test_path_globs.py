"""Globs over git paths: ``*`` stays within one directory, and ``**`` crosses any number of
them, none included."""

from collections.abc import Sequence
from fnmatch import fnmatchcase

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from orbit.agent.domain.path_globs import is_any_matched, matches_path, sort_paths

_GLOB_PARTS = st.one_of(st.just("**"), st.text(alphabet="ab0/*?[]!-.\\", max_size=6))
"""Parts of a glob, a ``/`` among their characters making empty parts and more of them."""

_GLOBS = st.lists(_GLOB_PARTS, min_size=1, max_size=4).map("/".join)
"""Globs over :data:`_GLOB_PARTS`."""

_PATHS = st.lists(st.text(alphabet="ab0.-[]", min_size=1, max_size=4), min_size=1, max_size=4).map(
    "/".join
)
"""Repository-relative git paths: non-empty parts joined by ``/``."""

_PROPERTY_SETTINGS = settings(database=None)
"""Hypothesis' default example count, with no saved examples carried between runs."""


def match_by_parts(pattern: str, path: str) -> bool:
    """Whether ``path`` matches ``pattern`` as the reference reads globs: split both at ``/``,
    a part that's exactly ``**`` matches any number of path parts, and every other part one path
    part by :func:`fnmatchcase`."""
    return _match_part_lists(pattern.split("/"), path.split("/"))


def _match_part_lists(patterns: Sequence[str], parts: Sequence[str]) -> bool:
    """Whether the path ``parts`` match the glob ``patterns``, part by part."""
    if not patterns:
        return not parts
    if patterns[0] == "**":
        return any(_match_part_lists(patterns[1:], parts[skip:]) for skip in range(len(parts) + 1))
    return (
        bool(parts)
        and fnmatchcase(parts[0], patterns[0])
        and _match_part_lists(patterns[1:], parts[1:])
    )


@pytest.mark.parametrize(
    ("pattern", "path", "matched"),
    [
        ("pyproject.toml", "pyproject.toml", True),
        ("pyproject.toml", "sub/pyproject.toml", False),
        ("*.md", "README.md", True),
        ("*.md", "docs/plan.md", False),
        ("src/*.py", "src/a.py", True),
        ("src/*.py", "src/pkg/a.py", False),
        ("**/git.py", "git.py", True),
        ("**/git.py", "src/orbit/git.py", True),
        ("**/git.py", "src/orbit/git.pyc", False),
        ("src/**/external/*.py", "src/external/git.py", True),
        ("src/**/external/*.py", "src/orbit/agent/external/git.py", True),
        ("src/**/external/*.py", "src/orbit/external/sub/git.py", False),
        ("src/**/external/*.py", "tests/external/git.py", False),
        ("src/**", "src/orbit/agent/external/git.py", True),
        ("src/**", "tests/test_git.py", False),
        ("src/**/external/**", "src/orbit/agent/external/git.py", True),
        ("src/**/external/**", "src/orbit/agent/domain/git.py", False),
        ("**", "src/orbit/git.py", True),
        ("**/**", "git.py", True),
        ("**/*.py", "src/orbit/git.py", True),
        ("**/src/*.py", "lib/src/a.py", True),
        ("**/src/*.py", "src/a.py", True),
        ("**/src/*.py", "lib/src/sub/a.py", False),
        ("src/**/git.py", "src/git.py", True),
        ("src/**/git.py", "src/a/b/c/git.py", True),
        ("src/**/git.py", "srcx/git.py", False),
        ("src/**/**/git.py", "src/git.py", True),
        ("src/**", "src", True),
        ("src/**", "srcx/a.py", False),
        ("src/a*", "src/a/b", False),
        ("src/*", "src/a/b", False),
        ("*", "a/b", False),
        ("src/?", "src//", False),
        ("a?b", "a/b", False),
        ("a[!x]b", "a/b", False),
        ("a[!x]b", "ayb", True),
        ("a[/]b", "a/b", False),
        ("a[a-c]", "ab", True),
        ("a[a-c]", "ad", False),
        ("[]]x", "]x", True),
        ("[!]]x", "ax", True),
        ("[!]x", "[!]x", True),
        ("[x", "[x", True),
        ("a.b+(c)", "a.b+(c)", True),
        ("a.b", "axb", False),
        ("Src/*.py", "src/a.py", False),
    ],
)
def test_a_path_matches_a_glob_whose_star_stays_in_a_directory_and_double_star_crosses_them(
    pattern: str, path: str, matched: bool
) -> None:
    assert matches_path(pattern, path) is matched


@_PROPERTY_SETTINGS
@given(_GLOBS, _PATHS)
def test_a_path_matches_a_glob_as_fnmatchcase_matches_it_part_by_part(
    pattern: str, path: str
) -> None:
    assert matches_path(pattern, path) is match_by_parts(pattern, path)


@pytest.mark.parametrize(
    ("patterns", "paths", "matched"),
    [
        (["src/a.py"], ["src/a.py"], True),
        (["src/a.py"], ["src/a.pyc", "src/a"], False),
        (["src/*.py"], ["docs/a.md", "src/sub/a.py", "src/a.py"], True),
        (["src/*.py"], ["docs/a.md", "src/sub/a.py"], False),
        (["src/**"], ["src"], True),
        (["src/**"], ["srcx/a.py"], False),
        (["tests/test_a*.py"], ["tests/test_b.py", "tests/test_ab.py"], True),
        (["tests/test_a*.py"], ["tests/test_b.py", "tests/test_a/x.py"], False),
        (["src/**/x/*.py"], ["a.py", "src/deep/er/x/b.py", "z.py"], True),
        (["**/git.py"], ["a/b/git.py", "z.py"], True),
        (["**/git.py"], ["git.py"], True),
        (["**/git.py"], ["a/b/gitx.py"], False),
        (["[ab]/x"], ["b/x"], True),
        (["docs/*.md"], ["src/a.py", "tests/b.py"], False),
        (["src/**"], [], False),
        ([], ["src/a.py"], False),
        (["docs/*.md", "src/*.py"], ["src/a.py"], True),
    ],
)
def test_any_of_the_globs_matches_any_of_the_paths_as_each_would_alone(
    patterns: list[str], paths: list[str], matched: bool
) -> None:
    assert is_any_matched(patterns, sort_paths(paths)) is matched


@_PROPERTY_SETTINGS
@given(_GLOBS, st.lists(_PATHS, max_size=6))
def test_a_glob_matches_one_of_the_sorted_paths_as_it_matches_one_of_them_part_by_part(
    pattern: str, paths: list[str]
) -> None:
    expected = any(match_by_parts(pattern, path) for path in paths)
    assert is_any_matched([pattern], sort_paths(paths)) is expected
