import pytest

from orbit.agent.domain.weakened_tests import (
    WeakenedTests,
    find_weakened_tests,
    word_weakened_tests,
)

GLOBS = ("tests/**/test_*.py", "web/**/*.test.ts", "cpp/**/*_test.cpp")


def commit(sha: str, message: str, *files: str) -> str:
    body = "\n".join(f"    {line}" for line in message.splitlines())
    return (
        f"commit {sha}\nAuthor: A <a@example.com>\nDate:   Sun Dec 27 10:00:00 2026 +0000\n\n"
        f"{body}\n\n 1 file changed\n\n" + "".join(files)
    )


def change(path: str, *lines: str, header: str = "") -> str:
    hunk = "\n".join(lines)
    return (
        f"diff --git a/{path} b/{path}\n{header}index 1111111..2222222 100644\n"
        f"--- a/{path}\n+++ b/{path}\n@@ -1,9 +1,9 @@ def helper():\n{hunk}\n"
    )


def deletion(path: str, *lines: str) -> str:
    hunk = "\n".join(f"-{line}" for line in lines)
    return (
        f"diff --git a/{path} b/{path}\ndeleted file mode 100644\nindex 1111111..0000000\n"
        f"--- a/{path}\n+++ /dev/null\n@@ -1,2 +0,0 @@\n{hunk}\n"
    )


def find(*files: str, globs: tuple[str, ...] = GLOBS, spec: str | None = None) -> WeakenedTests:
    return find_weakened_tests(commit("c1", "Change tests", *files), globs, spec)


def test_a_deleted_test_file_is_flagged_as_deleting_tests() -> None:
    weakened = find(deletion("tests/test_a.py", "def helper():", "    pass"))
    assert weakened == WeakenedTests(deleted=("tests/test_a.py",))


def rename(old: str, new: str, *lines: str) -> str:
    hunk = "".join(f"{line}\n" for line in lines)
    return (
        f"diff --git a/{old} b/{new}\nsimilarity index 90%\n"
        f"rename from {old}\nrename to {new}\n"
        + (f"--- a/{old}\n+++ b/{new}\n@@ -1,2 +1,2 @@\n{hunk}" if lines else "")
    )


def test_a_renamed_test_file_with_no_change_flags_nothing() -> None:
    assert find(rename("tests/test_a.py", "tests/test_b.py")) == WeakenedTests()


def test_a_test_file_renamed_within_the_test_globs_counts_its_changes_at_the_new_path() -> None:
    weakened = find(rename("tests/test_a.py", "tests/test_b.py", "-    assert x", " pass"))
    assert weakened == WeakenedTests(loosened=("tests/test_b.py",))


def test_a_file_renamed_into_the_test_globs_counts_its_changes_at_the_new_path() -> None:
    weakened = find(rename("src/a.py", "tests/test_a.py", "-    assert x", "+@pytest.mark.skip"))
    assert weakened == WeakenedTests(skipped=("tests/test_a.py",), loosened=("tests/test_a.py",))


def test_a_spec_test_moved_out_of_the_spec_folder_is_not_deleting_tests() -> None:
    weakened = find(rename("tests/spec/test_a.py", "tests/test_a.py"), spec="tests/spec")
    assert weakened == WeakenedTests()


def test_a_removed_test_definition_with_none_added_is_flagged_as_deleting_tests() -> None:
    weakened = find(change("tests/test_a.py", "-def test_x():", "-    assert f() == 1", " "))
    assert weakened.deleted == ("tests/test_a.py",)


@pytest.mark.parametrize(
    ("path", "line"),
    [
        ("tests/test_a.py", "async def test_x() -> None:"),
        ("web/src/a.test.ts", "it('works', () => {"),
        ("web/src/a.test.ts", "  test('works', async () => {"),
        ("web/src/a.test.ts", "test.each(rows)('works', () => {"),
        ("web/src/a.test.ts", "it.concurrent('works', async () => {"),
        ("cpp/a_test.cpp", "TEST(Suite, Works) {"),
        ("cpp/a_test.cpp", "TEST_F(Suite, Works) {"),
        ("cpp/a_test.cpp", "TEST_P(Suite, Works) {"),
        ("cpp/a_test.cpp", "TYPED_TEST(Suite, Works) {"),
        ("cpp/a_test.cpp", 'TEST_CASE("works") {'),
        ("cpp/a_test.cpp", 'SCENARIO("works") {'),
    ],
)
def test_a_removed_test_definition_is_flagged_as_deleting_tests(path: str, line: str) -> None:
    assert find(change(path, f"-{line}")).deleted == (path,)


@pytest.mark.parametrize(
    "line",
    [
        "visit(node)",
        "obj.test(x)",
        "latest(1)",
        "$test(x)",
        "const tested = check(x)",
    ],
)
def test_a_removed_line_that_only_looks_like_a_test_definition_is_not_deleting_tests(
    line: str,
) -> None:
    assert find(change("web/src/a.test.ts", f"-{line}")).deleted == ()


def test_a_test_definition_replaced_by_another_is_not_deleting_tests() -> None:
    weakened = find(
        change("tests/test_a.py", "-def test_x() -> None:", "+async def test_y() -> None:")
    )
    assert weakened.deleted == ()


@pytest.mark.parametrize(
    ("path", "line"),
    [
        ("tests/test_a.py", "@pytest.mark.skip(reason='later')"),
        ("tests/test_a.py", '@pytest.mark.skipif(sys.platform == "win32", reason="x")'),
        ("tests/test_a.py", "@pytest.mark.xfail"),
        ("tests/test_a.py", "    pytest.skip('later')"),
        ("tests/test_a.py", "@unittest.skip('later')"),
        ("tests/test_a.py", "    @skip"),
        ("tests/test_a.py", "        self.skipTest('later')"),
        ("web/src/a.test.ts", "it.skip('works', () => {"),
        ("web/src/a.test.ts", "test.describe.only('suite', () => {"),
        ("web/src/a.test.ts", "  test.todo('works')"),
        ("web/src/a.test.ts", "xit('works', () => {"),
        ("web/src/a.test.ts", "fdescribe('suite', () => {"),
        ("cpp/a_test.cpp", '  GTEST_SKIP() << "later";'),
        ("cpp/a_test.cpp", '  SKIP("later");'),
        ("cpp/a_test.cpp", "TEST(Suite, DISABLED_Works) {"),
    ],
)
def test_an_added_skip_or_focus_marker_is_flagged_as_a_skip(path: str, line: str) -> None:
    assert find(change(path, f"+{line}")).skipped == (path,)


def test_a_removed_skip_marker_is_not_a_skip() -> None:
    assert find(change("tests/test_a.py", "-@pytest.mark.skip")).skipped == ()


@pytest.mark.parametrize(
    "line",
    [
        "self.skipped = True",
        "stream.skip(3)",
        "visit(node)",
        "skipping = 1",
    ],
)
def test_an_added_line_without_a_skip_marker_is_not_a_skip(line: str) -> None:
    assert find(change("web/src/a.test.ts", f"+{line}")).skipped == ()


def test_more_assertions_removed_than_added_is_flagged_as_loosened() -> None:
    weakened = find(
        change("tests/test_a.py", "-    assert a == 1", "-    assert b == 2", "+    assert a")
    )
    assert weakened.loosened == ("tests/test_a.py",)


def test_an_edited_assertion_is_not_loosened() -> None:
    weakened = find(change("tests/test_a.py", "-    assert a == 1", "+    assert a == 2"))
    assert weakened.loosened == ()


@pytest.mark.parametrize(
    "line",
    [
        "    assert x",
        "    self.assertEqual(a, b)",
        "    mock.assert_called_once()",
        "    assert_equal(a, b)",
        "    with pytest.raises(ValueError):",
        "  expect(value).toBe(3);",
        "  REQUIRE(value == 3);",
        "  CHECK_FALSE(value);",
        "  EXPECT_EQ(value, 3);",
        "  ASSERT_TRUE(value);",
    ],
)
def test_a_removed_assertion_is_flagged_as_loosened(line: str) -> None:
    assert find(change("tests/test_a.py", f"-{line}")).loosened == ("tests/test_a.py",)


@pytest.mark.parametrize(
    "line",
    [
        "    expected = 3",
        "    test_assertion_helper = 1",
        "    assertion_count = 1",
        "    result.expect('x')",
        "    checked = CHECKS",
    ],
)
def test_a_removed_line_that_only_looks_like_an_assertion_is_not_loosened(line: str) -> None:
    assert find(change("tests/test_a.py", f"-{line}")).loosened == ()


WEAKENING = (
    "-def test_x():",
    "-    assert a == 1",
    "+@pytest.mark.skip",
)


def test_a_file_the_test_globs_do_not_match_is_not_flagged() -> None:
    assert find(change("src/orbit/a.py", *WEAKENING)) == WeakenedTests()


def test_a_test_file_under_the_spec_folder_is_not_flagged() -> None:
    globs = ("**/test_*.py",)
    assert find(change("proofs/tests/test_a.py", *WEAKENING), globs=globs, spec="proofs") == (
        WeakenedTests()
    )


def test_a_test_file_outside_the_spec_folder_is_flagged() -> None:
    weakened = find(change("tests/test_a.py", *WEAKENING), spec="tests/spec")
    assert weakened == WeakenedTests(
        deleted=("tests/test_a.py",), skipped=("tests/test_a.py",), loosened=("tests/test_a.py",)
    )


def test_no_test_globs_flag_nothing() -> None:
    assert find(change("tests/test_a.py", *WEAKENING), globs=()) == WeakenedTests()


def test_commit_messages_and_stat_lines_are_never_counted() -> None:
    message = (
        "Loosen\n-    assert x\n+@pytest.mark.skip\ndiff --git a/tests/test_a.py b/tests/test_a.py"
    )
    shown = commit("c1", message) + commit("c2", "Other", change("src/a.py", "+x = 1"))
    stat = "\n tests/test_a.py | 2 --\n-    assert y\n"
    assert find_weakened_tests(shown + stat, GLOBS, None) == WeakenedTests()


def test_a_commit_line_ends_the_file_before_it() -> None:
    first = commit("c1", "First", change("tests/test_a.py", "+x = 1"))
    second = "commit c2\n\n-    assert x\n+@pytest.mark.skip\n"
    assert find_weakened_tests(first + second, GLOBS, None) == WeakenedTests()


def test_a_test_removed_in_one_commit_and_added_back_in_the_next_is_not_flagged() -> None:
    removed = commit("c1", "Drop", change("tests/test_a.py", *WEAKENING))
    restored = commit(
        "c2",
        "Restore",
        change("tests/test_a.py", "+def test_x():", "+    assert a == 1", "-@pytest.mark.skip"),
    )
    assert find_weakened_tests(removed + restored, GLOBS, None) == WeakenedTests()


def test_a_test_file_deleted_and_added_back_is_not_flagged() -> None:
    deleted = commit("c1", "Drop", deletion("tests/test_a.py", "def test_x():", "    assert x"))
    added = commit(
        "c2",
        "Restore",
        change(
            "tests/test_a.py", "+def test_x():", "+    assert x", header="new file mode 100644\n"
        ),
    )
    assert find_weakened_tests(deleted + added, GLOBS, None) == WeakenedTests()


def test_files_are_listed_sorted_and_once() -> None:
    shown = commit(
        "c1",
        "Skip",
        change("tests/test_b.py", "+@pytest.mark.skip"),
        change("tests/test_a.py", "+@pytest.mark.skip"),
    ) + commit("c2", "Skip again", change("tests/test_b.py", "+@pytest.mark.xfail"))
    assert find_weakened_tests(shown, GLOBS, None).skipped == ("tests/test_a.py", "tests/test_b.py")


def test_a_path_with_a_space_is_read_whole() -> None:
    weakened = find(change("tests/my b/test_a.py", "+@pytest.mark.skip"))
    assert weakened.skipped == ("tests/my b/test_a.py",)


def test_a_combined_diff_of_a_merge_is_not_read() -> None:
    merged = "diff --cc tests/test_a.py\nindex 1,2..3\n@@@ -1,1 -1,1 +1,1 @@@\n- assert x\n"
    assert find(merged) == WeakenedTests()


def test_weakened_tests_are_worded_one_sentence_per_kind_in_order() -> None:
    weakened = WeakenedTests(
        deleted=("tests/test_a.py",),
        skipped=("tests/test_a.py", "tests/test_b.py"),
        loosened=("tests/test_c.py",),
    )
    assert word_weakened_tests(weakened) == (
        "This batch deleted tests in: tests/test_a.py.",
        "This batch added skips in: tests/test_a.py, tests/test_b.py.",
        "This batch removed assertions in: tests/test_c.py.",
    )


def test_only_the_kinds_found_are_worded() -> None:
    assert word_weakened_tests(WeakenedTests(loosened=("tests/test_c.py",))) == (
        "This batch removed assertions in: tests/test_c.py.",
    )


def test_nothing_weakened_words_nothing() -> None:
    assert word_weakened_tests(WeakenedTests()) == ()
