from collections.abc import Mapping
from pathlib import Path

import pytest

from orbit.agent.application.ports import TreeFailed
from orbit.agent.domain.file_patches import FilePatch
from orbit.agent.domain.weakened_tests import WeakenedTests, find_weakened_tests
from orbit.agent.external.git_patches import read_file_patches
from orbit.agent.external.git_tree import GitCoderTree
from tests.git_repo import git

GLOBS = ("tests/**/test_*.py",)
TWO_TESTS = "def test_one():\n    assert 1\n\n\ndef test_two():\n    assert 2\n"
ONE_TEST = "def test_one():\n    assert 1\n"
HOSTILE_CONFIG = {
    "diff.noprefix": "true",
    "diff.srcPrefix": "old/",
    "diff.dstPrefix": "new/",
    "diff.mnemonicPrefix": "true",
    "diff.renames": "false",
    "diff.relative": "true",
    "diff.external": "false",
    "diff.scramble.textconv": "tr a-z A-Z",
    "color.ui": "always",
    "core.quotePath": "true",
    "core.bigFileThreshold": "1",
    "log.showSignature": "true",
}


def commit_texts(repo: Path, texts: Mapping[str, str | None], message: str) -> str:
    for path, text in texts.items():
        if text is None:
            git(repo, "rm", "-q", path)
            continue
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


def configure(repo: Path, config: Mapping[str, str]) -> None:
    for key, value in config.items():
        git(repo, "config", key, value)


async def read_weakened(repo: Path, commits: list[str]) -> WeakenedTests:
    patches = await GitCoderTree(str(repo)).read_patches(commits)
    return find_weakened_tests(patches, GLOBS, None)


async def test_weakened_tests_read_the_same_whatever_the_diff_config(repo: Path) -> None:
    (repo / ".gitattributes").write_text("*.py diff=scramble\n")
    (repo / "tests").mkdir()
    commit_texts(
        repo,
        {
            "tests/test_a.py": TWO_TESTS,
            "tests/test_b.py": ONE_TEST,
            "tests/test_c.py": TWO_TESTS,
            "tests/test_d.py": TWO_TESTS,
        },
        "Add tests",
    )
    configure(repo, HOSTILE_CONFIG)
    git(repo, "mv", "tests/test_d.py", "tests/test_e.py")
    commit = commit_texts(
        repo,
        {
            "tests/test_a.py": ONE_TEST,
            "tests/test_b.py": f"import pytest\n\n\n@pytest.mark.skip\n{ONE_TEST}",
            "tests/test_c.py": TWO_TESTS.replace("    assert 2\n", "    pass\n"),
        },
        "Weaken tests",
    )

    weakened = await read_weakened(repo / "tests", [commit])

    assert weakened == WeakenedTests(
        deleted=("tests/test_a.py",),
        skipped=("tests/test_b.py",),
        loosened=("tests/test_a.py", "tests/test_c.py"),
    )


async def test_a_pure_rename_within_the_test_globs_reads_as_one_moved_file(repo: Path) -> None:
    configure(repo, {"diff.renames": "false"})
    commit_texts(repo, {"tests/test_d.py": TWO_TESTS}, "Add tests")
    git(repo, "mv", "tests/test_d.py", "tests/test_e.py")
    commit = commit_texts(repo, {}, "Move tests")

    patches = await GitCoderTree(str(repo)).read_patches([commit])

    assert patches == [FilePatch("tests/test_d.py", "tests/test_e.py", "changed")]
    assert find_weakened_tests(patches, GLOBS, None) == WeakenedTests()


async def test_a_deleted_test_is_flagged_when_the_repo_sets_diff_noprefix(repo: Path) -> None:
    configure(repo, {"diff.noprefix": "true"})
    commit_texts(repo, {"tests/test_a.py": TWO_TESTS}, "Add tests")
    commit = commit_texts(repo, {"tests/test_a.py": ONE_TEST}, "Drop a test")
    assert (await read_weakened(repo, [commit])).deleted == ("tests/test_a.py",)


async def test_paths_starting_like_a_prefix_keep_it_when_the_repo_sets_diff_noprefix(
    repo: Path,
) -> None:
    configure(repo, {"diff.noprefix": "true"})
    commit_texts(repo, {"a/x.py": "x\n", "b/y.py": "y\n"}, "Add files")
    commit = commit_texts(repo, {"a/x.py": "x = 1\n", "b/y.py": "y = 1\n"}, "Change files")

    patches = await GitCoderTree(str(repo)).read_patches([commit])

    assert patches == [
        FilePatch("a/x.py", "a/x.py", "changed", removed=("x",), added=("x = 1",)),
        FilePatch("b/y.py", "b/y.py", "changed", removed=("y",), added=("y = 1",)),
    ]


@pytest.mark.parametrize(
    "path",
    [
        "tests/test_café.py",
        "tests/a b/test_a.py",
        "tests/x b/y b/test_a.py",
        'tests/q"t\\x/test_a.py',
    ],
)
@pytest.mark.parametrize("quote_path", [None, "true", "false"])
async def test_a_deleted_test_is_reported_under_its_real_path(
    repo: Path, path: str, quote_path: str | None
) -> None:
    if quote_path is not None:
        configure(repo, {"core.quotePath": quote_path})
    commit_texts(repo, {path: TWO_TESTS}, "Add tests")
    commit = commit_texts(repo, {path: ONE_TEST}, "Drop a test")
    assert (await read_weakened(repo, [commit])).deleted == (path,)


@pytest.mark.parametrize("path", ["tests/test_café.py", "tests/a b/test_a.py"])
async def test_a_deleted_or_emptied_test_file_is_reported_under_its_real_path(
    repo: Path, path: str
) -> None:
    configure(repo, {"core.quotePath": "true"})
    commit_texts(repo, {path: TWO_TESTS, "tests/test_empty.py": ""}, "Add tests")
    commit = commit_texts(repo, {path: None, "tests/test_empty.py": None}, "Drop the tests")
    assert (await read_weakened(repo, [commit])).deleted == tuple(
        sorted((path, "tests/test_empty.py"))
    )


async def test_patches_of_several_commits_come_in_the_order_given(repo: Path) -> None:
    first = commit_texts(repo, {"tests/test_a.py": ONE_TEST}, "Add a test")
    second = commit_texts(repo, {"tests/test_a.py": None}, "Drop it")

    patches = await GitCoderTree(str(repo)).read_patches([first, second])

    assert patches == [
        FilePatch(
            "tests/test_a.py", "tests/test_a.py", "added", added=tuple(ONE_TEST.split("\n")[:-1])
        ),
        FilePatch(
            "tests/test_a.py",
            "tests/test_a.py",
            "deleted",
            removed=tuple(ONE_TEST.split("\n")[:-1]),
        ),
    ]


async def test_a_merge_commits_combined_diff_is_left_out(repo: Path) -> None:
    git(repo, "checkout", "-q", "-b", "side")
    commit_texts(repo, {"a.txt": "side\n"}, "Side")
    git(repo, "checkout", "-q", "main")
    commit_texts(repo, {"a.txt": "main\n"}, "Main")
    git(repo, "merge", "-q", "side", "-s", "ours", "-m", "Merge")
    merge = git(repo, "rev-parse", "HEAD")
    assert await GitCoderTree(str(repo)).read_patches([merge]) == []


async def test_reading_no_commits_gives_no_patches(repo: Path) -> None:
    assert await GitCoderTree(str(repo)).read_patches([]) == []


async def test_reading_an_unknown_commit_fails_with_gits_message(repo: Path) -> None:
    with pytest.raises(TreeFailed, match="git show failed"):
        await GitCoderTree(str(repo)).read_patches(["0" * 40])


def test_a_line_is_split_at_newlines_alone() -> None:
    shown = (
        "diff --git a/t.py b/t.py\nindex 1..2 100644\n--- a/t.py\n+++ b/t.py\n@@ -1 +1 @@\n"
        "-x = '\u2028+@pytest.mark.skip\u0085-assert y'\r\n+x = 1\n"
    )
    [patch] = read_file_patches(shown)
    assert patch.removed == ("x = '\u2028+@pytest.mark.skip\u0085-assert y'\r",)
    assert patch.added == ("x = 1",)


def test_header_lines_before_the_first_hunk_are_not_changed_lines() -> None:
    shown = (
        "diff --git a/t.py b/t.py\nindex 1..2 100644\n--- a/t.py\n+++ b/t.py\n"
        "@@ -1,2 +1,2 @@\n--- a/t.py\n++++ b/t.py\n"
    )
    [patch] = read_file_patches(shown)
    assert (patch.removed, patch.added) == (("-- a/t.py",), ("+++ b/t.py",))


def test_a_rename_reads_its_paths_from_the_rename_lines() -> None:
    shown = (
        'diff --git "a/a/x b/\\303\\251.py" b/b/y.py\nsimilarity index 90%\n'
        'rename from "a/x b/\\303\\251.py"\nrename to b/y.py\n'
        '--- "a/a/x b/\\303\\251.py"\n+++ b/b/y.py\n@@ -1 +1 @@\n-x\n+y\n'
    )
    assert read_file_patches(shown) == [
        FilePatch("a/x b/é.py", "b/y.py", "changed", removed=("x",), added=("y",))
    ]


def test_a_name_with_a_space_loses_the_tab_git_ends_it_with() -> None:
    shown = (
        "diff --git a/a b.py b/a b.py\nnew file mode 100644\nindex 0..1\n"
        "--- /dev/null\n+++ b/a b.py\t\n@@ -0,0 +1 @@\n+x\n"
    )
    assert read_file_patches(shown) == [FilePatch("a b.py", "a b.py", "added", added=("x",))]


def test_a_quoted_name_unescapes_every_escape() -> None:
    quoted = '\\a\\b\\t\\n\\v\\f\\r\\"\\\\\\101'
    shown = f'diff --git "a/{quoted}" "b/{quoted}"\nold mode 100644\nnew mode 100755\n'
    path = '\a\b\t\n\v\f\r"\\A'
    assert read_file_patches(shown) == [FilePatch(path, path, "changed")]


def test_a_combined_diff_is_not_read() -> None:
    shown = (
        "diff --cc tests/test_a.py\nindex 1,2..3\n@@@ -1,1 -1,1 +1,1 @@@\n- assert x\n"
        "diff --git a/b.py b/b.py\nindex 1..2 100644\n--- a/b.py\n+++ b/b.py\n@@ -1 +1 @@\n-y\n"
    )
    assert read_file_patches(shown) == [FilePatch("b.py", "b.py", "changed", removed=("y",))]
