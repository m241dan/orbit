from datetime import UTC, datetime

import pytest

from orbit.agent.domain.proofs import Proof, StoredProof
from orbit.agent.domain.spec_folder import (
    build_spec_copy,
    check_spec_folder,
    find_folder_files,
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


def test_a_carried_proofs_file_lies_over_the_bases_and_the_bases_others_stay() -> None:
    base = {TEST_FILE: "old\n", "spec/orbit.toml": "[bug-regression]\n"}

    copy = build_spec_copy(base, (stored({TEST_FILE: "new\n"}),))

    assert copy == {TEST_FILE: "new\n", "spec/orbit.toml": "[bug-regression]\n"}


def test_a_later_proof_lies_over_an_earlier_one() -> None:
    proofs = (stored({TEST_FILE: "first\n"}, 1), stored({TEST_FILE: "second\n"}, 2))

    assert build_spec_copy({}, proofs) == {TEST_FILE: "second\n"}


def test_without_proofs_the_copy_is_the_bases() -> None:
    assert build_spec_copy({TEST_FILE: "old\n"}, ()) == {TEST_FILE: "old\n"}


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
