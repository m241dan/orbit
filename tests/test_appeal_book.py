import asyncio
from collections.abc import Awaitable, Callable, Collection, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

import pytest

from orbit.agent.application.appeals import AppealParts, Appeals
from orbit.agent.application.ports import Reply, StoreFailed, TreeFailed
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.appeals import (
    NO_CHANGER,
    NO_PROVER,
    NOT_THE_REPAIRER,
    Appeal,
    AppealBook,
    word_answered_already,
    word_not_spec_test,
)
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.proofs import (
    CARRIED_STATES,
    OfferedCommand,
    Proof,
    StoredProof,
    list_offered_commands,
)
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.repairs import Referral
from orbit.execution import ignore_awaited
from orbit.protocol import Event, Notice, TaskSpec
from orbit.tracing import AttributeKey, NoSpan, SpanEventName, use_span
from tests.agent_fakes import FakeStore, FakeTree
from tests.loop_quiet import quiet_within
from tests.waiting import eventually

TEST = "spec/bug-regression/test_parse.py"
APPEALING = {"test": TEST, "kind": "behaviour", "reason": "The plan drops the rule."}
PROOF = Proof(
    session_id="s",
    batch="batch-1",
    finding="F1",
    commit="c1",
    kind="test",
    files={TEST: "def test_parse(): ..."},
    command=("pytest",),
    place=None,
    note="",
    output="",
    at=datetime(2026, 3, 14, tzinfo=UTC),
    task="1",
)
SECOND_PROOF = replace(PROOF, finding="F2")
TWO_UNLANDED = (StoredProof(1, PROOF), StoredProof(2, SECOND_PROOF))
REMOVAL = {"appeal": "A1", "verdict": "remove", "note": "Drop."}


@dataclass(frozen=True, eq=False)
class ErrorSpan(NoSpan):
    errors: list[str] = field(default_factory=list)

    def error(self, message: str, exception: BaseException | None = None) -> None:
        self.errors.append(message)


@dataclass
class RepairQueue:
    """Queues repair tasks numbered from 9, noting each prompt in :attr:`prompts`, once
    :attr:`gate`, if set, opens; with no prover, :attr:`ready` false, or once the prover is gone,
    :attr:`queues` false, it queues none."""

    ready: bool = True
    queues: bool = True
    prompts: list[str] = field(default_factory=list)
    gate: asyncio.Event | None = None

    async def __call__(self, prompt: str) -> str | None:
        if self.gate is not None:
            await self.gate.wait()
        if not (self.ready and self.queues):
            return None
        self.prompts.append(prompt)
        return str(8 + len(self.prompts))


@dataclass
class Book:
    appeals: Appeals
    tasks: Tasks
    store: FakeStore
    repairs: RepairQueue
    delivered: list[str] = field(default_factory=list)
    posted: list[Event] = field(default_factory=list)
    dismissed: list[tuple[str, str, str]] = field(default_factory=list)
    starts: dict[str, str] = field(default_factory=dict)


def make_book(
    tree: FakeTree | None,
    proofs: tuple[StoredProof, ...] = (),
    changed: Callable[[], Awaitable[None]] = ignore_awaited,
    dismissing: Callable[[], Awaitable[None]] = ignore_awaited,
    refusals: list[Exception] | None = None,
) -> Book:
    tasks = Tasks(TaskBoard(), ignore_awaited)
    tasks.board.add(TaskSpec(prompt="Fix the crash."))
    store = FakeStore()

    async def carry(task_id: str) -> tuple[StoredProof, ...]:
        return tuple(
            stored
            for stored in proofs
            if store.finding_proofs.get(stored.id, stored.proof).state in CARRIED_STATES
        )

    async def list_session() -> tuple[OfferedCommand, ...]:
        return list_offered_commands(proofs)

    delivered: list[str] = []
    posted: list[Event] = []
    dismissed: list[tuple[str, str, str]] = []
    starts: dict[str, str] = {}
    queue = RepairQueue()

    def deliver(text: str) -> None:
        if refusals:
            raise refusals.pop()
        delivered.append(text)

    async def dismiss(batch: str, finding: str, reason: str) -> None:
        await dismissing()
        dismissed.append((batch, finding, reason))

    parts = AppealParts(
        tasks,
        store,
        carry,
        list_session,
        tree,
        None,
        deliver,
        posted.append,
        changed,
        lambda: True,
        dismiss,
        queue,
        lambda: queue.ready,
        lambda stored: f"lens-of-{stored.proof.finding}",
        starts.get,
    )
    return Book(Appeals(parts), tasks, store, queue, delivered, posted, dismissed, starts)


def tree_with_test() -> FakeTree:
    tree = FakeTree()
    tree.tracked = {tree.base: ["spec/orbit.toml", TEST]}
    tree.files = {(tree.base, TEST): "def test_parse(): ...", (tree.base, "spec/orbit.toml"): ""}
    return tree


async def open_one(book: Book, **changed: Any) -> Appeal | ArgumentsRefused:
    return await book.appeals.open("1", APPEALING | changed)


async def test_an_appeal_git_cant_list_the_spec_folder_for_is_refused_saying_so() -> None:
    tree = tree_with_test()
    tree.failures["list_tracked_under"] = TreeFailed("git ls-tree failed")
    book = make_book(tree)

    assert await open_one(book) == ArgumentsRefused(
        "Git failed reading the spec folder: git ls-tree failed"
    )
    assert book.appeals.book == AppealBook()


async def test_an_appeal_in_a_plain_directory_has_no_spec_test_to_name() -> None:
    book = make_book(None)

    assert await open_one(book) == ArgumentsRefused(word_not_spec_test(TEST))


async def test_an_appeal_of_a_test_git_cant_read_tells_the_planner_why() -> None:
    tree = tree_with_test()
    tree.failures["read_files"] = TreeFailed("git cat-file failed")
    book = make_book(tree)

    opened = await open_one(book)

    assert isinstance(opened, Appeal)
    [message] = book.delivered
    assert "(Orbit couldn't read it: git cat-file failed)" in message


HELD_TEST = "spec/bug-regression/test_held.py"
HELD_TEXT = "def test_held(): ..."


def tree_holding_work() -> FakeTree:
    tree = tree_with_test()
    tree.tracked["c3"] = [*tree.tracked[tree.base], HELD_TEST]
    tree.files |= {("c3", path): text for (_, path), text in tree.files.items()}
    tree.files["c3", HELD_TEST] = HELD_TEXT
    return tree


async def test_an_appeal_of_a_test_the_held_work_beneath_the_task_holds_reads_it_there() -> None:
    book = make_book(tree_holding_work())
    book.starts["1"] = "c3"

    opened = await open_one(book, test=HELD_TEST)

    assert isinstance(opened, Appeal)
    [message] = book.delivered
    assert HELD_TEXT in message


async def test_an_appeal_of_a_task_not_running_reads_the_spec_folder_at_the_base() -> None:
    book = make_book(tree_holding_work())

    assert await open_one(book, test=HELD_TEST) == ArgumentsRefused(word_not_spec_test(HELD_TEST))


async def test_an_appeal_cancelled_while_saving_is_taken_back_and_may_be_made_again() -> None:
    entered, gate = asyncio.Event(), asyncio.Event()

    async def hold() -> None:
        entered.set()
        await gate.wait()

    book = make_book(tree_with_test(), changed=hold)
    opening = asyncio.create_task(open_one(book))
    await eventually(entered.is_set)
    opening.cancel()

    gate.set()

    with pytest.raises(asyncio.CancelledError):
        await opening
    assert book.appeals.book.appeals == ()
    assert book.appeals.find_waiting() is None
    assert book.delivered == []
    reopened = await open_one(book)
    assert isinstance(reopened, Appeal)
    assert reopened.id == "A2"
    assert book.appeals.book == AppealBook((reopened,), 2)
    assert book.appeals.find_waiting() == reopened


async def test_an_appeal_whose_save_fails_is_taken_back() -> None:
    async def fail() -> None:
        raise StoreFailed("disk full")

    book = make_book(tree_with_test(), changed=fail)

    span = ErrorSpan("appeal")

    with use_span(span), pytest.raises(StoreFailed, match="disk full"):
        await open_one(book)
    assert book.appeals.book == AppealBook((), 1)
    assert book.appeals.find_waiting() is None
    assert book.delivered == []
    assert span.errors == ["Orbit took appeal A1 back but couldn't save the session: disk full"]


class GatedReadTree(FakeTree):
    def __init__(self) -> None:
        super().__init__()
        self.reading = asyncio.Event()
        self.gate = asyncio.Event()

    async def read_blobs(self, commit: str, paths: Collection[str]) -> dict[str, str]:
        self.reading.set()
        await self.gate.wait()
        return await super().read_blobs(commit, paths)


def gated_read_tree() -> GatedReadTree:
    tree, plain = GatedReadTree(), tree_with_test()
    tree.tracked, tree.files = plain.tracked, plain.files
    return tree


def make_saving_book(
    tree: FakeTree, saved: list[AppealBook], refusals: list[Exception] | None = None
) -> Book:
    holder: list[Book] = []

    async def save() -> None:
        saved.append(holder[0].appeals.book)

    book = make_book(tree, changed=save, refusals=refusals)
    holder.append(book)
    return book


def restore_book(saved: AppealBook) -> Book:
    restored = make_book(tree_with_test())
    restored.appeals.restore(saved)
    return restored


async def test_an_appeal_cancelled_while_reading_its_test_is_saved_taken_back() -> None:
    tree = gated_read_tree()
    saved: list[AppealBook] = []
    book = make_saving_book(tree, saved)
    opening = asyncio.create_task(open_one(book))
    await eventually(tree.reading.is_set)
    opening.cancel()

    with pytest.raises(asyncio.CancelledError):
        await opening
    assert [len(each.appeals) for each in saved] == [1, 0]
    assert saved[-1] == AppealBook((), 1)
    assert restore_book(saved[-1]).appeals.find_waiting() is None
    assert book.delivered == []


async def test_an_appeal_whose_delivery_fails_is_saved_taken_back_keeping_its_number() -> None:
    saved: list[AppealBook] = []
    book = make_saving_book(tree_with_test(), saved, [RuntimeError("planner gone")])

    with pytest.raises(RuntimeError, match="planner gone"):
        await open_one(book)
    assert [len(each.appeals) for each in saved] == [1, 0]
    assert saved[-1] == AppealBook((), 1)
    assert restore_book(saved[-1]).appeals.find_waiting() is None
    reopened = await open_one(book)
    assert isinstance(reopened, Appeal)
    assert reopened.id == "A2"
    assert saved[-1] == AppealBook((reopened,), 2)


def make_saves(*outcomes: Exception | None) -> Callable[[], Awaitable[None]]:
    pending = list(outcomes)

    async def save() -> None:
        failure = pending.pop(0)
        if failure is not None:
            raise failure

    return save


async def test_a_failing_resave_after_a_failed_save_keeps_the_save_error() -> None:
    saves = make_saves(StoreFailed("disk full"), StoreFailed("lock held"))
    book = make_book(tree_with_test(), changed=saves)
    span = ErrorSpan("appeal")

    with use_span(span), pytest.raises(StoreFailed, match="disk full"):
        await open_one(book)
    assert span.errors == ["Orbit took appeal A1 back but couldn't save the session: lock held"]


async def test_a_failing_resave_after_a_failed_delivery_keeps_the_delivery_error() -> None:
    saves = make_saves(None, StoreFailed("lock held"))
    book = make_book(tree_with_test(), changed=saves, refusals=[RuntimeError("planner gone")])
    span = ErrorSpan("appeal")

    with use_span(span), pytest.raises(RuntimeError, match="planner gone"):
        await open_one(book)
    assert span.errors == ["Orbit took appeal A1 back but couldn't save the session: lock held"]
    assert book.appeals.book == AppealBook((), 1)


async def test_a_failing_resave_after_a_cancelled_read_keeps_the_cancellation() -> None:
    tree = gated_read_tree()
    book = make_book(tree, changed=make_saves(None, StoreFailed("lock held")))
    span = ErrorSpan("appeal")

    with use_span(span):
        opening = asyncio.create_task(open_one(book))
    await eventually(tree.reading.is_set)
    opening.cancel()

    with pytest.raises(asyncio.CancelledError):
        await opening
    assert span.errors == ["Orbit took appeal A1 back but couldn't save the session: lock held"]
    assert book.appeals.book == AppealBook((), 1)
    assert book.appeals.find_waiting() is None
    assert book.delivered == []


async def test_the_open_appeal_of_a_task_is_found_until_answered() -> None:
    book = make_book(tree_with_test())
    opened = await open_one(book)

    assert book.appeals.find_pending("1") == opened
    await book.appeals.answer({"appeal": "A1", "verdict": "keep", "note": "Right."})
    assert book.appeals.find_pending("1") is None


async def test_a_removal_the_store_cant_record_leaves_the_appeal_open() -> None:
    book = make_book(FakeTree(), (StoredProof(1, PROOF),))
    await book.store.save_proof(PROOF)
    await open_one(book)
    book.store.proof_state_failure = "disk full"

    reply = await book.appeals.answer({"appeal": "A1", "verdict": "remove", "note": "Drop."})

    assert reply == Reply(
        f"Orbit couldn't remove {TEST}, so appeal A1 stays open: disk full", is_error=True
    )
    assert book.appeals.find_pending("1") is not None
    assert book.posted == []


async def test_two_answers_at_once_are_taken_one_at_a_time() -> None:
    entered: list[None] = []
    gate = asyncio.Event()

    async def hold() -> None:
        entered.append(None)
        await gate.wait()

    resumed: list[str] = []

    async def resume(appeal_id: str) -> None:
        resumed.append(appeal_id)

    book = make_book(FakeTree(), (StoredProof(1, PROOF),), dismissing=hold)
    book.appeals.resume = resume
    await book.store.save_proof(PROOF)
    await open_one(book)
    removal = {"appeal": "A1", "verdict": "remove", "note": "Drop."}

    answering = asyncio.gather(book.appeals.answer(removal), book.appeals.answer(removal))
    await eventually(lambda: bool(entered))
    assert await quiet_within(1)
    gate.set()
    replies = await asyncio.wait_for(answering, 5)

    assert [reply.is_error for reply in replies] == [False, True]
    assert replies[1].text == word_answered_already("A1")
    assert len(book.posted) == 1
    assert resumed == ["A1"]


async def test_a_removal_retires_a_landed_proof_without_dismissing_its_finding() -> None:
    landed = replace(PROOF, state="landed")
    book = make_book(FakeTree(), (StoredProof(1, landed),))
    await book.store.save_proof(landed)
    await open_one(book)

    reply = await book.appeals.answer({"appeal": "A1", "verdict": "remove", "note": "Drop."})

    assert not reply.is_error
    assert [proof.state for proof in book.store.finding_proofs.values()] == ["retired"]
    assert book.dismissed == []


async def save_two_unlanded(book: Book) -> None:
    await book.store.save_proof(PROOF)
    await book.store.save_proof(SECOND_PROOF)
    await open_one(book)


def list_states(book: Book) -> list[str]:
    return [proof.state for proof in book.store.finding_proofs.values()]


def list_dismissed_findings(book: Book) -> list[str]:
    return [finding for _, finding, _ in book.dismissed]


async def test_a_removal_failing_partway_then_answered_again_dismisses_each_finding_once() -> None:
    book = make_book(FakeTree(), TWO_UNLANDED)
    await save_two_unlanded(book)
    book.store.proof_state_failures = {2: "disk full"}

    failed = await book.appeals.answer(REMOVAL)

    assert failed.is_error
    assert book.appeals.find_pending("1") is not None
    assert list_states(book) == ["retired", "confirmed"]
    assert list_dismissed_findings(book) == ["F1"]
    book.store.proof_state_failures = {}
    retried = await book.appeals.answer(REMOVAL)

    assert not retried.is_error
    assert list_states(book) == ["retired", "retired"]
    assert list_dismissed_findings(book) == ["F1", "F2"]
    assert book.appeals.find_pending("1") is None


async def test_a_removal_cancelled_partway_still_retires_and_dismisses_every_proof() -> None:
    entered, gate = asyncio.Event(), asyncio.Event()

    async def hold() -> None:
        entered.set()
        await gate.wait()

    book = make_book(FakeTree(), TWO_UNLANDED, dismissing=hold)
    await save_two_unlanded(book)
    answering = asyncio.ensure_future(book.appeals.answer(REMOVAL))
    await eventually(entered.is_set)
    answering.cancel()
    gate.set()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(answering, 5)

    retried = await book.appeals.answer(REMOVAL)

    assert not retried.is_error
    assert list_states(book) == ["retired", "retired"]
    assert list_dismissed_findings(book) == ["F1", "F2"]
    assert book.appeals.find_pending("1") is None


async def test_an_appeal_git_cant_list_the_base_for_isnt_offered() -> None:
    tree = tree_with_test()
    tree.failures["list_tracked_under"] = TreeFailed("git ls-tree failed")

    assert not await make_book(tree).appeals.is_offered("1")
    assert await make_book(tree_with_test()).appeals.is_offered("1")
    assert not await make_book(FakeTree()).appeals.is_offered("1")
    assert await make_book(None, (StoredProof(1, PROOF),)).appeals.is_offered("1")


async def test_an_appeal_in_a_plain_directory_without_proofs_isnt_offered() -> None:
    assert not await make_book(None).appeals.is_offered("1")


async def test_an_appeal_taken_back_is_saved_even_when_cancelled_again_while_saving() -> None:
    tree = gated_read_tree()
    saving, release = asyncio.Event(), asyncio.Event()
    saved: list[AppealBook] = []
    holder: list[Book] = []

    async def save() -> None:
        if saved:
            saving.set()
            await release.wait()
        saved.append(holder[0].appeals.book)

    book = make_book(tree, changed=save)
    holder.append(book)
    opening = asyncio.create_task(open_one(book))
    await eventually(tree.reading.is_set)
    opening.cancel()
    await eventually(saving.is_set)
    opening.cancel()
    release.set()

    with pytest.raises(asyncio.CancelledError):
        await opening
    assert saved[-1] == AppealBook((), 1)


@dataclass(frozen=True, eq=False)
class EventSpan(NoSpan):
    events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    def event(self, name: str, attributes: Mapping[str, Any] | None = None) -> None:
        self.events.append((name, dict(attributes or {})))


REPAIRING = APPEALING | {"kind": "repair"}
CHANGE = {"appeal": "A1", "verdict": "change", "note": "Assert the error."}


async def test_a_repair_appeal_queues_a_repair_task_and_waits_on_it_without_the_planner() -> None:
    book = make_book(tree_with_test(), (StoredProof(1, PROOF),))
    queue = book.repairs

    opened = await book.appeals.open("1", REPAIRING)

    assert isinstance(opened, Appeal)
    assert (opened.state, opened.repairer, opened.lens) == ("repairing", "9", "lens-of-F1")
    [prompt] = queue.prompts
    assert "Repair the spec test" in prompt and "def test_parse(): ..." in prompt
    assert book.delivered == []
    assert book.appeals.find_repair("9") == opened
    assert book.appeals.find_pending("1") == opened


async def test_a_repair_appeal_with_no_prover_is_refused_and_taken_back() -> None:
    book = make_book(tree_with_test())
    book.repairs.ready = False

    opened = await book.appeals.open("1", REPAIRING)

    assert opened == ArgumentsRefused(NO_PROVER)
    assert book.appeals.book.appeals == ()


async def test_a_repair_appeal_cancelled_once_its_repair_is_queuing_still_waits_on_it() -> None:
    gate = asyncio.Event()
    book = make_book(tree_with_test())
    book.repairs.gate = gate
    opening = asyncio.ensure_future(book.appeals.open("1", REPAIRING))
    await quiet_within(1)

    opening.cancel()
    gate.set()
    with pytest.raises(asyncio.CancelledError):
        await opening

    [appeal] = book.appeals.book.appeals
    assert (appeal.state, appeal.repairer) == ("repairing", "9")


async def test_a_change_answer_queues_a_repair_with_the_note_and_resumes_nothing_yet() -> None:
    resumed: list[str] = []

    async def resume(appeal_id: str) -> None:
        resumed.append(appeal_id)

    book = make_book(tree_with_test())
    queue = book.repairs
    book.appeals.resume = resume
    await open_one(book)

    reply = await book.appeals.answer(CHANGE)

    assert not reply.is_error and "goes to a prover" in reply.text
    [prompt] = queue.prompts
    assert "The planner answered change: Assert the error." in prompt
    [appeal] = book.appeals.book.appeals
    assert (appeal.state, appeal.verdict, appeal.repairer) == ("repairing", "change", "9")
    assert resumed == []


async def test_a_change_answer_with_no_prover_is_refused_and_leaves_the_appeal_open() -> None:
    book = make_book(tree_with_test())
    book.repairs.ready = False
    await open_one(book)

    reply = await book.appeals.answer(CHANGE)

    assert reply == Reply(NO_CHANGER, is_error=True)
    assert book.appeals.book.appeals[0].state == "open"


async def test_an_agreed_repair_answers_the_appeal_posts_its_notice_and_resumes_the_task() -> None:
    resumed: list[str] = []

    async def resume(appeal_id: str) -> None:
        resumed.append(appeal_id)

    book = make_book(tree_with_test(), (StoredProof(1, PROOF),))
    book.appeals.resume = resume
    await book.appeals.open("1", REPAIRING)
    span = EventSpan("appeal")

    with use_span(span):
        reply = await book.appeals.agree_repair("9", "A1", {TEST: "new"}, "Imported it.")

    assert not reply.is_error
    [appeal] = book.appeals.book.appeals
    assert (appeal.state, appeal.answered_by, appeal.agreed) == (
        "answered",
        "prover",
        {TEST: "new"},
    )
    assert book.appeals.collect_agreed(("1",)) == {TEST: "new"}
    assert [event.message for event in book.posted if isinstance(event, Notice)] == [
        f"{TEST} was changed on appeal A1, agreed by the prover: Imported it."
    ]
    assert resumed == ["A1"]
    assert span.events == [
        (
            SpanEventName.SPEC_APPEAL_ANSWERED,
            {
                AttributeKey.APPEAL_ID: "A1",
                AttributeKey.APPEAL_KIND: "repair",
                AttributeKey.APPEAL_VERDICT: "change",
                AttributeKey.APPEAL_ANSWERER: "prover",
                AttributeKey.APPEAL_LENS: "lens-of-F1",
            },
        )
    ]


async def test_a_planners_answer_is_counted_with_its_verdict() -> None:
    book = make_book(tree_with_test())
    await open_one(book)
    span = EventSpan("appeal")

    with use_span(span):
        await book.appeals.answer({"appeal": "A1", "verdict": "keep", "note": "Right."})

    [(name, attributes)] = span.events
    assert name == SpanEventName.SPEC_APPEAL_ANSWERED
    assert attributes[AttributeKey.APPEAL_VERDICT] == "keep"
    assert attributes[AttributeKey.APPEAL_ANSWERER] == "planner"


async def test_a_repair_answer_from_another_task_is_refused() -> None:
    book = make_book(tree_with_test())
    await book.appeals.open("1", REPAIRING)

    reply = await book.appeals.agree_repair("8", "A1", {TEST: "new"}, "Imported it.")

    assert reply == Reply(NOT_THE_REPAIRER, is_error=True)
    assert book.appeals.book.appeals[0].state == "repairing"


async def test_a_referral_reopens_the_appeal_and_tells_the_planner_once() -> None:
    book = make_book(tree_with_test())
    await book.appeals.open("1", REPAIRING)

    reply = await book.appeals.refer("9", Referral("A1", "It changes the meaning."))

    assert reply == Reply("Orbit sent appeal A1 to the planner.")
    [message] = book.delivered
    assert "A prover passed it to you: It changes the meaning." in message
    [appeal] = book.appeals.book.appeals
    assert (appeal.state, appeal.repairer) == ("open", None)


async def test_a_change_the_planner_asked_for_cant_be_referred_back() -> None:
    book = make_book(tree_with_test())
    await open_one(book)
    await book.appeals.answer(CHANGE)
    delivered = len(book.delivered)

    reply = await book.appeals.refer("9", Referral("A1", "It changes the meaning."))

    assert reply.is_error and "The planner asked for this change" in reply.text
    assert len(book.delivered) == delivered


async def test_a_repair_ended_unanswered_reopens_the_appeal_for_the_planner() -> None:
    book = make_book(tree_with_test())
    await open_one(book)
    await book.appeals.answer(CHANGE)

    await book.appeals.end_repair("9", "The prover gave up.")
    await book.appeals.end_repair("9", "Again.")

    [appeal] = book.appeals.book.appeals
    assert (appeal.state, appeal.verdict, appeal.note) == ("open", None, "")
    [*_, message] = book.delivered
    assert "The prover's repair ended without an answer: The prover gave up." in message
    assert sum("ended without an answer" in each for each in book.delivered) == 1


async def test_a_repair_appeal_whose_prover_goes_before_its_task_is_queued_is_taken_back() -> None:
    book = make_book(tree_with_test())
    book.repairs.queues = False

    opened = await book.appeals.open("1", REPAIRING)

    assert opened == ArgumentsRefused(NO_PROVER)
    assert book.appeals.book.appeals == ()
    assert book.appeals.book.last == 1


async def test_a_change_answer_git_cant_read_the_test_for_is_refused_and_left_open() -> None:
    tree = tree_with_test()
    book = make_book(tree)
    await open_one(book)
    tree.failures["base_commit"] = TreeFailed("no repo")

    reply = await book.appeals.answer(CHANGE)

    assert reply == Reply("Git failed reading the spec folder: no repo", is_error=True)
    assert book.repairs.prompts == []
    assert book.appeals.book.appeals[0].state == "open"


async def test_a_referral_from_a_task_repairing_nothing_is_refused() -> None:
    book = make_book(tree_with_test())
    await book.appeals.open("1", REPAIRING)

    reply = await book.appeals.refer("8", Referral("A1", "Why."))

    assert reply == Reply(NOT_THE_REPAIRER, is_error=True)
    assert book.appeals.book.appeals[0].state == "repairing"


async def test_a_repair_ending_whose_test_git_cant_read_still_tells_the_planner() -> None:
    tree = tree_with_test()
    book = make_book(tree)
    await book.appeals.open("1", REPAIRING)
    tree.failures["base_commit"] = TreeFailed("no repo")

    await book.appeals.end_repair("9", "It gave up.")

    [message] = book.delivered
    assert "(Orbit couldn't read it: no repo)" in message
    assert book.appeals.book.appeals[0].state == "open"


WORK_REF = "refs/orbit/appeals/A1"


def tree_keeping_work() -> FakeTree:
    tree = tree_with_test()
    tree.work_refs = {WORK_REF: "kept"}
    return tree


async def test_an_agreed_repair_drops_the_ref_keeping_the_coders_work() -> None:
    tree = tree_keeping_work()
    book = make_book(tree)
    await book.appeals.open("1", REPAIRING)

    await book.appeals.agree_repair("9", "A1", {TEST: "new"}, "Imported it.")

    assert (tree.dropped_work, tree.work_refs) == ([WORK_REF], {})


async def test_a_ref_git_cant_drop_keeps_the_repairs_answer_and_is_recorded() -> None:
    tree = tree_keeping_work()
    saves: list[None] = []

    async def changed() -> None:
        saves.append(None)

    book = make_book(tree, changed=changed)
    await book.appeals.open("1", REPAIRING)
    tree.failures["drop_work"] = TreeFailed("locked")
    span = ErrorSpan("appeal")

    with use_span(span):
        reply = await book.appeals.agree_repair("9", "A1", {TEST: "new"}, "Imported it.")

    assert not reply.is_error
    assert book.appeals.book.appeals[0].state == "answered"
    assert len(saves) == 2
    assert span.errors == [
        f"Orbit couldn't delete {WORK_REF}, which kept a coder's work for a repair: locked"
    ]
    assert tree.work_refs == {WORK_REF: "kept"}


async def test_a_referral_drops_the_ref_keeping_the_coders_work() -> None:
    tree = tree_keeping_work()
    book = make_book(tree)
    await book.appeals.open("1", REPAIRING)

    await book.appeals.refer("9", Referral("A1", "It changes the meaning."))

    assert tree.work_refs == {}


async def test_a_repair_ended_unanswered_drops_the_ref_keeping_the_coders_work_once() -> None:
    tree = tree_keeping_work()
    book = make_book(tree)
    await book.appeals.open("1", REPAIRING)

    await book.appeals.end_repair("9", "The prover gave up.")
    await book.appeals.end_repair("9", "Again.")

    assert (tree.dropped_work, tree.work_refs) == ([WORK_REF], {})


async def test_stale_work_refs_are_dropped_keeping_those_of_appeals_waiting_on_a_repair() -> None:
    tree = tree_with_test()
    tree.work_refs = {WORK_REF: "now", "refs/orbit/appeals/A2": "earlier"}
    book = make_book(tree)
    await book.appeals.open("1", REPAIRING)

    await book.appeals.drop_stale_work()

    assert tree.work_refs == {WORK_REF: "now"}


async def test_work_refs_git_cant_list_are_left_and_recorded() -> None:
    tree = tree_with_test()
    tree.work_refs = {"refs/orbit/appeals/A2": "earlier"}
    tree.failures["list_work_refs"] = TreeFailed("no repo")
    book = make_book(tree)
    span = ErrorSpan("appeal")

    with use_span(span):
        await book.appeals.drop_stale_work()

    assert span.errors == [
        "Orbit couldn't delete refs/orbit/appeals/, which kept a coder's work for a repair: no repo"
    ]
    assert tree.dropped_work == []


async def test_without_a_tree_no_work_ref_is_listed() -> None:
    book = make_book(None)

    await book.appeals.drop_stale_work()

    assert book.appeals.book.appeals == ()
