import asyncio
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime

from orbit.agent.application.carried_proofs import (
    ConfirmedProof,
    ProofStore,
    ProofStoreSite,
    read_carried_proofs,
)
from orbit.agent.domain.proofs import Proof, ProofFiling, ProofsUnread
from orbit.agent.domain.proving import ProofByTest
from orbit.agent.domain.reviews import CommitReview, Finding, ReviewGroup, ReviewJob
from orbit.agent.domain.storage_halt import FailedWrite
from orbit.execution.pending import PendingWrites
from orbit.protocol import OTHER_KIND, TaskSpec, TaskState
from tests.agent_fakes import FakeHalt, FakeStore
from tests.waiting import eventually

COMMIT = "c0ffee1234567890"
TEST_FILE = "spec/bug-regression/test_parse.py"
PYTEST = ("uv", "run", "pytest", TEST_FILE)
FOLDER_PYTEST = ("uv", "run", "pytest", "spec/bug-regression")
AT = datetime(2026, 12, 26, 9, tzinfo=UTC)
TEST = ProofByTest("F2", (TEST_FILE,), PYTEST, "The empty line.")
FOLDER_TEST = replace(TEST, folder_command=FOLDER_PYTEST)


class Storing:
    """The proof store of session ``session-1`` in a workspace ``ws``, its clock stopped at
    :data:`AT`."""

    def __init__(self) -> None:
        self.store = FakeStore(workspace_id="ws")
        self.halt = FakeHalt()
        self.carries = PendingWrites[str]()
        self.given: list[ProofFiling] = []
        site = ProofStoreSite(
            self.store, self.halt, lambda: AT, lambda: "session-1", self.carries, self.hear_given
        )
        self.proofs = ProofStore(site)

    async def hear_given(self, filing: ProofFiling) -> None:
        self.given.append(filing)


def confirmed_test(files: Mapping[str, str] | None = None) -> ConfirmedProof:
    return ConfirmedProof(TEST, COMMIT, files or {TEST_FILE: "assert False\n"}, "1 failed")


async def test_keeping_a_proof_saves_it_with_its_session_review_and_finding() -> None:
    storing = Storing()
    assert await storing.proofs.keep("batch-3", "F2", confirmed_test())
    assert list(storing.store.finding_proofs.values()) == [
        Proof(
            session_id="session-1",
            batch="batch-3",
            finding="F2",
            commit=COMMIT,
            kind="test",
            files={TEST_FILE: "assert False\n"},
            command=PYTEST,
            place=None,
            note="The empty line.",
            output="1 failed",
            at=AT,
        )
    ]


async def test_a_proof_that_cant_be_saved_halts_the_session() -> None:
    storing = Storing()
    storing.store.finding_proof_failure = "disk full"
    assert not await storing.proofs.keep("batch-3", "F2", confirmed_test())
    assert storing.halt.failures == [(FailedWrite.PROOFS, "disk full")]


async def test_nothing_is_saved_while_the_session_is_halted() -> None:
    storing = Storing()
    storing.halt.failures.append((FailedWrite.EVENT_LOG, "disk full"))
    assert not await storing.proofs.keep("batch-3", "F2", confirmed_test())
    assert storing.store.finding_proofs == {}


async def test_giving_a_task_marks_only_the_confirmed_proofs_of_the_findings_in_one_write() -> None:
    storing = Storing()
    for review, finding in (("batch-3", "F2"), ("batch-3", "F4"), ("batch-2", "F2")):
        await storing.proofs.keep(review, finding, confirmed_test())
    await storing.proofs.keep("batch-3", "F3", confirmed_test())
    storing.store.finding_proofs[4] = replace(storing.store.finding_proofs[4], state="retired")
    await storing.store.save_proof(replace(storing.store.finding_proofs[1], session_id="other"))

    await storing.proofs.give_task("batch-3", ("F2", "F3"), "9")

    filed = [(p.batch, p.finding, p.task) for p in storing.store.finding_proofs.values()]
    assert filed == [
        ("batch-3", "F2", "9"),
        ("batch-3", "F4", None),
        ("batch-2", "F2", None),
        ("batch-3", "F3", None),
        ("batch-3", "F2", None),
    ]
    assert storing.store.proof_task_writes == 1
    assert storing.given == [ProofFiling("session-1", "batch-3", ("F2", "F3"), "9")]


async def test_giving_a_task_no_findings_writes_nothing() -> None:
    storing = Storing()
    await storing.proofs.keep("batch-3", "F2", confirmed_test())

    await storing.proofs.give_task("batch-3", (), "9")

    assert storing.store.proof_task_writes == 0


async def test_proofs_that_cant_be_given_their_task_halt_the_session() -> None:
    storing = Storing()
    await storing.proofs.keep("batch-3", "F2", confirmed_test())
    storing.store.proof_task_failure = "disk full"

    await storing.proofs.give_task("batch-3", ("F2",), "9")

    assert storing.halt.failures == [(FailedWrite.PROOFS, "disk full")]
    assert [proof.task for proof in storing.store.finding_proofs.values()] == [None]
    assert storing.given == []


async def test_no_proof_is_given_a_task_while_the_session_is_halted() -> None:
    storing = Storing()
    await storing.proofs.keep("batch-3", "F2", confirmed_test())
    storing.halt.failures.append((FailedWrite.EVENT_LOG, "disk full"))

    await storing.proofs.give_task("batch-3", ("F2",), "9")

    assert [proof.task for proof in storing.store.finding_proofs.values()] == [None]


def filed_group(*findings: Finding) -> ReviewGroup:
    job = ReviewJob(commits=(COMMIT,), round=0, kind=CommitReview(reviewed=("1",)))
    return ReviewGroup(job, lenses=("2",), ended=("2",), findings=findings, stage="merging")


FILED = Finding(
    id="F2",
    role="bugs-reviewer",
    title="Crash on empty input",
    body="Why.",
    severity="normal",
    kind=OTHER_KIND,
    reported_in="2",
    proof="proven",
    outcome="filed",
    task="9",
)


async def test_proofs_of_proven_findings_filed_before_a_restart_are_given_their_tasks() -> None:
    storing = Storing()
    for review, finding in (("batch-3", "F2"), ("batch-3", "F3"), ("batch-3", "F4")):
        await storing.proofs.keep(review, finding, confirmed_test())
    await storing.proofs.keep("batch-4", "F2", confirmed_test())
    groups = {
        "batch-3": filed_group(
            FILED,
            replace(FILED, id="F3", outcome="merged"),
            replace(FILED, id="F4", proof="unproven"),
        ),
        "batch-4": filed_group(replace(FILED, outcome="undecided", task=None)),
    }

    await storing.proofs.give_filed(groups)

    filed = [(p.batch, p.finding, p.task) for p in storing.store.finding_proofs.values()]
    assert filed == [
        ("batch-3", "F2", "9"),
        ("batch-3", "F3", "9"),
        ("batch-3", "F4", None),
        ("batch-4", "F2", None),
    ]
    assert storing.store.proof_task_writes == 1
    assert storing.given == []


async def test_a_task_being_given_its_proofs_after_a_restart_is_read_once_they_are() -> None:
    storing = Storing()
    await storing.proofs.keep("batch-3", "F2", confirmed_test())
    storing.store.proof_task_gate = asyncio.Event()
    giving = asyncio.create_task(storing.proofs.give_filed({"batch-3": filed_group(FILED)}))
    await eventually(lambda: storing.store.proof_task_writes == 1)

    reading = asyncio.create_task(storing.carries.wait_for(("9",)))
    await asyncio.sleep(0)
    assert not reading.done()
    storing.store.proof_task_gate.set()

    async with asyncio.timeout(5):
        await giving
        await reading


async def test_retrying_gives_filed_proofs_their_tasks_while_the_session_is_halted() -> None:
    storing = Storing()
    await storing.proofs.keep("batch-3", "F2", confirmed_test())
    storing.halt.failures.append((FailedWrite.PROOFS, "disk full"))
    retry = storing.proofs.make_retry(lambda: {"batch-3": filed_group(FILED)})

    assert retry.write == FailedWrite.PROOFS
    assert await retry.retry() is None
    assert [proof.task for proof in storing.store.finding_proofs.values()] == ["9"]
    assert storing.store.proof_task_writes == 1
    assert storing.given == []


async def test_a_retry_whose_write_still_fails_returns_the_error_without_halting_again() -> None:
    storing = Storing()
    await storing.proofs.keep("batch-3", "F2", confirmed_test())
    storing.store.proof_task_failure = "still full"
    retry = storing.proofs.make_retry(
        lambda: {"batch-3": filed_group(FILED), "batch-4": filed_group(replace(FILED, task="10"))}
    )

    error = await retry.retry()

    assert str(error) == "still full"
    assert storing.halt.failures == []
    assert storing.store.proof_task_writes == 1


async def test_retrying_reads_the_groups_as_it_retries() -> None:
    storing = Storing()
    await storing.proofs.keep("batch-3", "F2", confirmed_test())
    groups: dict[str, ReviewGroup] = {}
    retry = storing.proofs.make_retry(lambda: groups)
    groups["batch-3"] = filed_group(FILED)

    await retry.retry()

    assert [proof.task for proof in storing.store.finding_proofs.values()] == ["9"]


async def test_retrying_without_proven_filings_writes_nothing() -> None:
    storing = Storing()
    retry = storing.proofs.make_retry(
        lambda: {"batch-3": filed_group(replace(FILED, proof="unproven"))}
    )

    assert await retry.retry() is None
    assert storing.store.proof_task_writes == 0


async def test_a_task_being_given_its_proofs_on_a_retry_is_read_once_they_are() -> None:
    storing = Storing()
    await storing.proofs.keep("batch-3", "F2", confirmed_test())
    storing.store.proof_task_gate = asyncio.Event()
    retry = storing.proofs.make_retry(lambda: {"batch-3": filed_group(FILED)})
    retrying = asyncio.create_task(retry.retry())
    await eventually(lambda: storing.store.proof_task_writes == 1)

    reading = asyncio.create_task(storing.carries.wait_for(("9",)))
    await asyncio.sleep(0)
    assert not reading.done()
    storing.store.proof_task_gate.set()

    async with asyncio.timeout(5):
        assert await retrying is None
        await reading


async def test_proofs_filed_before_a_restart_are_not_given_while_the_session_is_halted() -> None:
    storing = Storing()
    await storing.proofs.keep("batch-3", "F2", confirmed_test())
    storing.halt.failures.append((FailedWrite.EVENT_LOG, "disk full"))

    await storing.proofs.give_filed({"batch-3": filed_group(FILED)})

    assert storing.store.proof_task_writes == 0


async def test_proofs_filed_before_a_restart_that_cant_be_given_halt_the_session() -> None:
    storing = Storing()
    await storing.proofs.keep("batch-3", "F2", confirmed_test())
    storing.store.proof_task_failure = "disk full"

    await storing.proofs.give_filed({"batch-3": filed_group(FILED)})

    assert storing.halt.failures == [(FailedWrite.PROOFS, "disk full")]


async def test_keeping_a_proof_saves_its_folder_command() -> None:
    storing = Storing()
    confirmed = replace(confirmed_test(), attachment=FOLDER_TEST)
    assert await storing.proofs.keep("batch-3", "F2", confirmed)
    [proof] = storing.store.finding_proofs.values()
    assert proof.folder_command == FOLDER_PYTEST


async def test_a_hidden_variant_is_kept_with_its_proof() -> None:
    storing = Storing()
    variant = {"spec/bug-regression/test_parse_edge.py": "assert False\n"}
    confirmed = replace(confirmed_test(), hidden=variant)

    assert await storing.proofs.keep("batch-1", "F2", confirmed)

    [kept] = storing.store.finding_proofs.values()
    assert kept.hidden == variant
    assert dict(kept.files) == confirmed.files


async def test_a_reader_started_during_an_open_carry_sees_the_tasks_proofs_once_it_closes() -> None:
    storing = Storing()
    await storing.proofs.keep("batch-3", "F2", confirmed_test())
    tasks = {"9": TaskState(id="9", task=TaskSpec(prompt="Fix the crash."))}

    with storing.proofs.open_carry() as carry:
        carry("9")
        reading = asyncio.create_task(
            read_carried_proofs(storing.store, storing.carries, "session-1", tasks.get, "9")
        )
        await asyncio.sleep(0)
        assert not reading.done()
        await storing.proofs.give_task("batch-3", ("F2",), "9")
        await asyncio.sleep(0)
        assert not reading.done()

    async with asyncio.timeout(5):
        carried = await reading
    assert not isinstance(carried, ProofsUnread)
    assert [(stored.proof.finding, stored.proof.task) for stored in carried] == [("F2", "9")]
