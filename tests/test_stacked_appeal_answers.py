from dataclasses import dataclass, field

from orbit.agent.application.appeals import AppealParts, Appeals
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.appeals import Appeal
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.proofs import OfferedCommand, StoredProof
from orbit.agent.domain.repairs import Referral
from orbit.execution import ignore_awaited, ignore_change
from orbit.protocol import TaskSpec
from tests.agent_fakes import FakeStore, FakeTree, find_no_lens

HELD = "c3"
TEST = "spec/bug-regression/test_parse.py"
HELD_TEST = "spec/bug-regression/test_held.py"
BASE_TEXT = "def test_parse(): ..."
HELD_TEXT = "def test_parse(): assert parse('') == 3"
APPEALING = {"test": TEST, "kind": "behaviour", "reason": "The plan drops the rule."}
CHANGE = {"appeal": "A1", "verdict": "change", "note": "Assert the error."}
REMOVAL = {"appeal": "A1", "verdict": "remove", "note": "Drop."}


@dataclass
class Book:
    """Task 1's appeals over :func:`stacked_tree`, the commit its running work starts on kept in
    :attr:`starts`, each repair prompt in :attr:`prompts` and each planner message in
    :attr:`delivered`."""

    starts: dict[str, str] = field(default_factory=dict)
    prompts: list[str] = field(default_factory=list)
    delivered: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        tasks = Tasks(TaskBoard(), ignore_awaited)
        tasks.board.add(TaskSpec(prompt="Fix the crash."))
        parts = AppealParts(
            tasks,
            FakeStore(),
            carry_none,
            list_no_commands,
            stacked_tree(),
            None,
            self.delivered.append,
            ignore_change,
            ignore_awaited,
            lambda: True,
            ignore_awaited,
            self.queue,
            lambda: True,
            find_no_lens,
            self.starts.get,
        )
        self.appeals = Appeals(parts)

    async def queue(self, prompt: str) -> str:
        self.prompts.append(prompt)
        return "9"

    async def open(self, start: str | None, **changed: str) -> Appeal:
        if start is not None:
            self.starts["1"] = start
        opened = await self.appeals.open("1", APPEALING | changed)
        self.starts.clear()
        assert isinstance(opened, Appeal)
        return opened


async def carry_none(task_id: str) -> tuple[StoredProof, ...]:
    return ()


async def list_no_commands() -> tuple[OfferedCommand, ...]:
    return ()


def stacked_tree() -> FakeTree:
    """A tree whose base's spec folder holds the test, and whose held work, :data:`HELD`, holds
    it repaired and a test of its own."""
    tree = FakeTree()
    tree.tracked = {
        tree.base: ["spec/orbit.toml", TEST],
        HELD: ["spec/orbit.toml", TEST, HELD_TEST],
    }
    tree.files = {
        (tree.base, "spec/orbit.toml"): "",
        (tree.base, TEST): BASE_TEXT,
        (HELD, "spec/orbit.toml"): "",
        (HELD, TEST): HELD_TEXT,
        (HELD, HELD_TEST): "def test_held(): ...",
    }
    return tree


async def test_an_appeal_keeps_the_commit_its_tasks_work_started_on_as_it_opened() -> None:
    book = Book()

    opened = await book.open(HELD)

    assert opened.start == HELD
    assert book.appeals.book.appeals == (opened,)


async def test_a_removal_after_the_run_ends_deletes_a_test_only_the_held_work_holds() -> None:
    book = Book()
    await book.open(HELD, test=HELD_TEST)

    reply = await book.appeals.answer(REMOVAL)

    assert not reply.is_error
    [appeal] = book.appeals.book.appeals
    assert appeal.agreed == {HELD_TEST: None}


async def test_a_change_after_the_run_ends_gives_the_prover_the_held_works_text() -> None:
    book = Book()
    await book.open(HELD)

    reply = await book.appeals.answer(CHANGE)

    assert not reply.is_error
    [prompt] = book.prompts
    assert HELD_TEXT in prompt
    assert BASE_TEXT not in prompt


async def test_a_reopened_repair_of_a_stacked_task_tells_the_planner_the_held_works_text() -> None:
    book = Book()
    await book.open(HELD, kind="repair")

    await book.appeals.refer("9", Referral("A1", "It changes the meaning."))

    [message] = book.delivered
    assert HELD_TEXT in message


async def test_an_unstacked_tasks_appeal_is_answered_at_the_base_whatever_starts_later() -> None:
    book = Book()
    opened = await book.open(None)
    book.starts["1"] = HELD

    await book.appeals.answer(CHANGE)

    assert opened.start is None
    [prompt] = book.prompts
    assert BASE_TEXT in prompt
    assert HELD_TEXT not in prompt
