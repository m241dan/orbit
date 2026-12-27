from collections.abc import Sequence
from datetime import UTC, datetime

import pytest

from orbit.agent.application.ports import TreeFailed
from orbit.agent.application.spec_change import (
    CarriedSpec,
    ComparedWork,
    SpecFolderAt,
    judge_spec_change,
    read_base_spec_copy,
    read_spec_change,
    read_spec_folder,
)
from orbit.agent.domain.changed_files import ChangedFiles
from orbit.agent.domain.proofs import (
    OfferedCommand,
    Proof,
    ProofsUnread,
    StoredProof,
    list_offered_commands,
)
from orbit.agent.domain.spec_folder import (
    SpecChange,
    TrackedFile,
    build_spec_copy,
    refuse_spec_change,
    word_spec_refusal,
)
from tests.agent_fakes import FakeTree

TEST_FILE = "spec/bug-regression/test_parse.py"
MARKER = "spec/orbit.toml"


def stored(
    files: dict[str, str], number: int = 1, folder_command: tuple[str, ...] | None = None
) -> StoredProof:
    proof = Proof(
        session_id="auth",
        batch="batch-1",
        finding=f"F{number}",
        commit="c1",
        kind="test",
        files=files,
        command=("uv", "run", "pytest"),
        place=None,
        note="",
        output="",
        at=datetime(2026, 3, 14, tzinfo=UTC),
        folder_command=folder_command,
    )
    return StoredProof(number, proof)


class SessionReader:
    def __init__(self, answer: Sequence[OfferedCommand] | ProofsUnread) -> None:
        self.answer = answer
        self.calls = 0

    async def __call__(self) -> Sequence[OfferedCommand] | ProofsUnread:
        self.calls += 1
        return self.answer


def spec_change(files: dict[str, str | None]) -> SpecChange:
    return SpecChange(ChangedFiles(tuple(files)), listed=(MARKER,), work=files, base={})


async def test_a_change_without_spec_work_reads_no_session_proofs() -> None:
    reader = SessionReader(ProofsUnread("unread"))

    reason = await judge_spec_change(
        SpecChange(ChangedFiles(("src/app.py",))), None, (stored({TEST_FILE: "a"}),), reader, {}
    )

    assert (reason, reader.calls) == (None, 0)


async def test_a_change_carrying_no_proofs_reads_no_session_proofs() -> None:
    reader = SessionReader(ProofsUnread("unread"))

    reason = await judge_spec_change(spec_change({TEST_FILE: "a\n"}), None, (), reader, {})

    assert (reason, reader.calls) == (word_spec_refusal(TEST_FILE), 0)


async def test_session_proofs_that_cant_be_read_refuse_with_the_readers_reason() -> None:
    reader = SessionReader(ProofsUnread("couldn't read the session's proofs"))
    proofs = (stored({TEST_FILE: "a"}),)

    reason = await judge_spec_change(spec_change({TEST_FILE: "a\n"}), None, proofs, reader, {})

    assert reason == "couldn't read the session's proofs"


async def test_a_change_holding_orbits_copy_from_the_session_proofs_read_passes() -> None:
    proofs = (stored({TEST_FILE: "a\n"}, 2),)
    session = list_offered_commands((stored({}, 1, ("make", "spec")),))
    change = spec_change(dict(build_spec_copy("spec", None, proofs, session, {})))
    reader = SessionReader(session)

    reason = await judge_spec_change(change, None, proofs, reader, {})

    assert (reason, reader.calls) == (None, 1)
    assert refuse_spec_change(change, None, proofs, (), {}) is not None


def tree_tracking(*paths: str) -> FakeTree:
    tree = FakeTree()
    tree.tracked = {"c1": ["src/app.py", *paths]}
    return tree


async def test_the_spec_folder_is_the_configured_one_when_it_is_tracked() -> None:
    tree = tree_tracking("proofs/orbit.toml", MARKER)

    at = await read_spec_folder(tree, "proofs", "c1")

    assert at == SpecFolderAt("proofs", ("proofs/orbit.toml",))


async def test_the_spec_folder_is_the_default_without_a_configured_one() -> None:
    tree = tree_tracking(MARKER, TEST_FILE)

    at = await read_spec_folder(tree, None, "c1")

    assert at == SpecFolderAt("spec", (MARKER, TEST_FILE))


async def test_the_spec_folder_is_the_fallback_when_spec_holds_no_marker() -> None:
    tree = tree_tracking("spec/notes.md", "orbit-spec/orbit.toml")

    at = await read_spec_folder(tree, None, "c1")

    assert at == SpecFolderAt("orbit-spec", ("spec/notes.md", "orbit-spec/orbit.toml"))


async def test_the_spec_folder_isnt_found_when_git_cant_list() -> None:
    tree = tree_tracking(MARKER)
    tree.failures["list_tracked_under"] = TreeFailed("git ls-tree failed")

    with pytest.raises(TreeFailed, match="git ls-tree failed"):
        await read_spec_folder(tree, None, "c1")


@pytest.mark.parametrize(
    "raw",
    [
        TrackedFile(MARKER, "symlink", b"../orbit.toml"),
        TrackedFile(MARKER, "file", b"\xff\xfe[bug-regression]"),
    ],
    ids=["a symlink", "non-UTF-8 bytes"],
)
async def test_work_holding_orbits_copy_over_a_base_marker_not_a_utf8_file_is_allowed(
    raw: TrackedFile,
) -> None:
    tree = tree_tracking(MARKER)
    tree.raw["c1", MARKER] = raw
    proofs = (stored({TEST_FILE: "a\n"}, 2),)
    session = list_offered_commands((stored({}, 1, ("make", "spec")),))
    copy = await read_base_spec_copy(tree, None, "c1", CarriedSpec(proofs, session, {}))

    change = await read_spec_change(
        tree, None, "c1", ComparedWork("c1", copy.files), sorted(copy.files)
    )

    assert MARKER in copy.files
    assert refuse_spec_change(change, None, proofs, session, {}) is None
