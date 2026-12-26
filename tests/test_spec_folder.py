from datetime import UTC, datetime

import pytest

from orbit.agent.domain.proofs import Proof, StoredProof
from orbit.agent.domain.spec_folder import (
    SpecExclusion,
    TrackedFile,
    check_spec_folder,
    choose_spec_exclusion,
    collect_carried_files,
    find_base_files,
    find_carried_files,
    find_folder_files,
    find_inner_path,
    find_spec_exclude,
    is_spec_path,
)

TEST_FILE = "spec/bug-regression/test_parse.py"


def stored(files: dict[str, str], number: int = 1) -> StoredProof:
    proof = Proof(
        session_id="auth",
        review="batch-1",
        finding=f"F{number}",
        commit="c1",
        kind="test",
        files=files,
        command=("uv", "run", "pytest"),
        place=None,
        note="",
        output="",
        at=datetime(2026, 3, 14, tzinfo=UTC),
    )
    return StoredProof(number, proof)


def test_a_later_proof_lies_over_an_earlier_one() -> None:
    proofs = (stored({TEST_FILE: "first\n"}, 1), stored({TEST_FILE: "second\n"}, 2))

    assert collect_carried_files(proofs) == {TEST_FILE: "second\n"}


def test_each_proofs_files_are_carried() -> None:
    proofs = (stored({TEST_FILE: "a\n"}, 1), stored({"spec/lint/flag.py": "b\n"}, 2))

    assert collect_carried_files(proofs) == {TEST_FILE: "a\n", "spec/lint/flag.py": "b\n"}


def test_the_base_keeps_its_files_in_the_folder_but_those_a_proof_carries() -> None:
    kept = TrackedFile("spec/orbit.toml", "file", b"[bug-regression]\n")
    base = (
        TrackedFile(TEST_FILE, "symlink", b"elsewhere"),
        kept,
        TrackedFile("src/app.py", "file", b"x\n"),
    )

    assert find_base_files("spec", base, {TEST_FILE: "new\n"}) == (kept,)


def test_only_the_carried_files_in_the_folder_are_kept() -> None:
    files = {TEST_FILE: "a\n", "src/app.py": "b\n"}

    assert find_carried_files("spec", files) == {TEST_FILE: "a\n"}


def test_a_path_inside_the_folder_is_named_from_inside_it() -> None:
    assert find_inner_path("spec", TEST_FILE) == "bug-regression/test_parse.py"


@pytest.mark.parametrize(
    ("path", "folder", "inside"),
    [
        (TEST_FILE, "spec", True),
        ("spec", "spec", False),
        ("specs/a.py", "spec", False),
        ("src/spec/a.py", "spec", False),
        ("checks/lint/flag.py", "checks", True),
    ],
)
def test_a_spec_path_lies_under_the_folder_at_the_top(path: str, folder: str, inside: bool) -> None:
    assert is_spec_path(path, folder) is inside


def test_the_folders_files_are_named_from_inside_it_and_others_left_out() -> None:
    files = {TEST_FILE: "a\n", "spec/orbit.toml": "b\n", "src/app.py": "c\n"}

    assert find_folder_files("spec", files) == {
        "bug-regression/test_parse.py": "a\n",
        "orbit.toml": "b\n",
    }


def test_git_ignores_the_folder_at_the_top_only() -> None:
    assert find_spec_exclude("orbit-spec") == "/orbit-spec/"


@pytest.mark.parametrize("folder", ["a/b", "", ".", "..", ".git", "/spec"])
def test_a_spec_folder_must_be_one_folder_name(folder: str) -> None:
    with pytest.raises(ValueError, match="isn't one folder name"):
        check_spec_folder(folder)


@pytest.mark.parametrize("folder", ["spec", "orbit-spec", "checks", ".spec"])
def test_a_folder_name_is_kept(folder: str) -> None:
    assert check_spec_folder(folder) == folder


@pytest.mark.parametrize(
    ("tracked", "exclusion"),
    [
        ((TEST_FILE, "src/app.py"), "tracked"),
        (("src/app.py", "spec-old/test_parse.py", "spec"), "excluded"),
        ((), "excluded"),
    ],
    ids=["tracked", "untracked", "absent"],
)
def test_a_spec_folder_is_excluded_exactly_when_the_base_tracks_nothing_under_it(
    tracked: tuple[str, ...], exclusion: SpecExclusion
) -> None:
    assert choose_spec_exclusion(tracked, "spec") == exclusion
