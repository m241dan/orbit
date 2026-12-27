from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

from orbit.agent.application.appeals import AppealParts, Appeals
from orbit.agent.application.ports import Reply, TreeFailed
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.appeals import Appeal, AppealBook, word_not_spec_test
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.proofs import Proof, StoredProof
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.execution import ignore_awaited
from orbit.protocol import Event, TaskSpec
from tests.agent_fakes import FakeStore, FakeTree

TEST = "spec/bug-regression/test_parse.py"
APPEALING = {"test": TEST, "kind": "behaviour", "reason": "The plan drops the rule."}
PROOF = Proof(
    session_id="s",
    review="batch-1",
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


@dataclass
class Book:
    appeals: Appeals
    tasks: Tasks
    store: FakeStore
    delivered: list[str] = field(default_factory=list)
    posted: list[Event] = field(default_factory=list)
    dismissed: list[tuple[str, str, str]] = field(default_factory=list)


def make_book(tree: FakeTree | None, proofs: tuple[StoredProof, ...] = ()) -> Book:
    tasks = Tasks(TaskBoard(), ignore_awaited)
    tasks.board.add(TaskSpec(prompt="Fix the crash."))
    store = FakeStore()

    async def carry(task_id: str) -> tuple[StoredProof, ...]:
        return proofs

    delivered: list[str] = []
    posted: list[Event] = []
    dismissed: list[tuple[str, str, str]] = []

    async def dismiss(batch: str, finding: str, reason: str) -> None:
        dismissed.append((batch, finding, reason))

    parts = AppealParts(
        tasks,
        store,
        carry,
        carry,
        tree,
        None,
        delivered.append,
        posted.append,
        ignore_awaited,
        lambda: True,
        dismiss,
    )
    return Book(Appeals(parts), tasks, store, delivered, posted, dismissed)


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


async def test_the_open_appeal_of_a_task_is_found_until_answered() -> None:
    book = make_book(tree_with_test())
    opened = await open_one(book)

    assert book.appeals.find_open("1") == opened
    await book.appeals.answer({"appeal": "A1", "verdict": "keep", "note": "Right."})
    assert book.appeals.find_open("1") is None


async def test_a_removal_the_store_cant_record_leaves_the_appeal_open() -> None:
    book = make_book(FakeTree(), (StoredProof(1, PROOF),))
    await book.store.save_proof(PROOF)
    await open_one(book)
    book.store.proof_state_failure = "disk full"

    reply = await book.appeals.answer({"appeal": "A1", "verdict": "remove", "note": "Drop."})

    assert reply == Reply(
        f"Orbit couldn't remove {TEST}, so appeal A1 stays open: disk full", is_error=True
    )
    assert book.appeals.find_open("1") is not None
    assert book.posted == []


async def test_a_removal_retires_a_landed_proof_without_dismissing_its_finding() -> None:
    landed = replace(PROOF, state="landed")
    book = make_book(FakeTree(), (StoredProof(1, landed),))
    await book.store.save_proof(landed)
    await open_one(book)

    reply = await book.appeals.answer({"appeal": "A1", "verdict": "remove", "note": "Drop."})

    assert not reply.is_error
    assert [proof.state for proof in book.store.finding_proofs.values()] == ["retired"]
    assert book.dismissed == []


async def test_an_appeal_git_cant_list_the_base_for_isnt_offered() -> None:
    tree = tree_with_test()
    tree.failures["list_tracked_under"] = TreeFailed("git ls-tree failed")

    assert not await make_book(tree).appeals.is_offered("1")
    assert await make_book(tree_with_test()).appeals.is_offered("1")
    assert not await make_book(FakeTree()).appeals.is_offered("1")
    assert await make_book(None, (StoredProof(1, PROOF),)).appeals.is_offered("1")
