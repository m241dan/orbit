from orbit.agent.domain.file_patches import FilePatch
from orbit.agent.domain.weakened_tests import WeakenedTests, find_weakened_tests
from orbit.agent.external.git_patches import read_file_patches

GLOBS = ("tests/**/test_*.py",)


def rename(old: str, new: str) -> list[FilePatch]:
    return read_file_patches(
        "commit c1\nAuthor: A <a@example.com>\nDate:   Sun Dec 27 10:00:00 2026 +0000\n\n"
        "    Move tests\n\n 1 file changed\n\n"
        f"diff --git a/{old} b/{new}\nsimilarity index 100%\n"
        f"rename from {old}\nrename to {new}\n"
    )


def test_a_test_file_renamed_out_of_the_test_globs_is_flagged_as_deleting_tests() -> None:
    weakened = find_weakened_tests(rename("tests/test_a.py", "tests/a.py"), GLOBS, None)
    assert weakened == WeakenedTests(deleted=("tests/test_a.py",))
