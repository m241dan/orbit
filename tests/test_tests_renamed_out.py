from orbit.agent.domain.file_patches import FilePatch
from orbit.agent.domain.weakened_tests import WeakenedTests, find_weakened_tests

GLOBS = ("tests/**/test_*.py",)


def rename(old: str, new: str) -> list[FilePatch]:
    return [FilePatch(old, new, "changed")]


def test_a_test_file_renamed_out_of_the_test_globs_is_deleting_tests_at_the_old_path() -> None:
    weakened = find_weakened_tests(rename("tests/test_a.py", "tests/a.py"), GLOBS, None)
    assert weakened == WeakenedTests(deleted=("tests/test_a.py",))


def test_a_nested_test_file_moved_outside_the_test_globs_is_deleting_tests() -> None:
    diff = rename("tests/unit/test_a.py", "old/unit/test_a.py")
    assert find_weakened_tests(diff, GLOBS, None) == WeakenedTests(
        deleted=("tests/unit/test_a.py",)
    )


def test_a_test_file_moved_into_the_spec_folder_is_deleting_tests() -> None:
    diff = rename("tests/test_a.py", "tests/spec/test_a.py")
    assert find_weakened_tests(diff, GLOBS, "tests/spec") == WeakenedTests(
        deleted=("tests/test_a.py",)
    )
