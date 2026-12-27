from collections.abc import Sequence
from datetime import UTC, datetime

from orbit.agent.application.carried_proofs import ProofsUnread
from orbit.agent.application.spec_change import judge_spec_change
from orbit.agent.domain.proofs import Proof, StoredProof
from orbit.agent.domain.spec_folder import (
    SpecChange,
    build_spec_copy,
    refuse_spec_change,
    word_spec_refusal,
)

TEST_FILE = "spec/bug-regression/test_parse.py"
MARKER = "spec/orbit.toml"


def stored(
    files: dict[str, str], number: int = 1, folder_command: tuple[str, ...] | None = None
) -> StoredProof:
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
        folder_command=folder_command,
    )
    return StoredProof(number, proof)


class SessionReader:
    def __init__(self, answer: Sequence[StoredProof] | ProofsUnread) -> None:
        self.answer = answer
        self.calls = 0

    async def __call__(self) -> Sequence[StoredProof] | ProofsUnread:
        self.calls += 1
        return self.answer


def spec_change(files: dict[str, str | None]) -> SpecChange:
    return SpecChange(tuple(files), listed=(MARKER,), work=files, base={})


async def test_a_change_without_spec_work_reads_no_session_proofs() -> None:
    reader = SessionReader(ProofsUnread("unread"))

    reason = await judge_spec_change(
        SpecChange(("src/app.py",)), None, (stored({TEST_FILE: "a"}),), reader, {}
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
    session = (stored({}, 1, ("make", "spec")),)
    change = spec_change(dict(build_spec_copy("spec", None, proofs, session, {})))
    reader = SessionReader(session)

    reason = await judge_spec_change(change, None, proofs, reader, {})

    assert (reason, reader.calls) == (None, 1)
    assert refuse_spec_change(change, None, proofs, (), {}) is not None
