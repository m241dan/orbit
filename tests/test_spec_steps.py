import asyncio
from datetime import UTC, datetime

import pytest

from orbit.agent.application.ports import TreeFailed
from orbit.agent.application.spec_steps import SpecSteps
from orbit.agent.domain.proofs import Proof, ProofKind, StoredProof
from orbit.agent.domain.spec_folder import (
    NO_SPEC_COMMANDS,
    SPEC_LINT,
    SPEC_TESTS,
    SpecCommands,
    TrackedFile,
    list_spec_steps,
    list_task_spec_steps,
    read_marker_commands,
    word_marker_unread,
)
from orbit.agent.domain.verification import VerificationStep, choose_changed_since
from orbit.protocol import Event
from tests.agent_fakes import FakeTree, find_no_work_start, read_notices
from tests.gated_tree_helpers import GatedTree

MARKER = "spec/orbit.toml"
PYTEST = ("uv", "run", "pytest", "spec/bug-regression")
RUFF = ("ruff", "check", "--config", "spec/lint/ruff.toml")
TESTS_ONLY = '[bug-regression]\ncommand = ["uv", "run", "pytest", "spec/bug-regression"]'
BOTH = f'{TESTS_ONLY}\n\n[lint]\ncommand = ["ruff", "check", "--config", "spec/lint/ruff.toml"]'
MALFORMED = "[lint"
MALFORMED_ERROR = read_marker_commands(MALFORMED)
TESTS_STEP = VerificationStep(SPEC_TESTS, PYTEST)
LINT_STEP = VerificationStep(SPEC_LINT, RUFF)


def stored(kind: ProofKind, folder_command: tuple[str, ...] | None) -> StoredProof:
    proof = Proof(
        session_id="auth",
        batch="batch-1",
        finding="F1",
        commit="c1",
        kind=kind,
        files={},
        command=("true",),
        place=None,
        note="",
        output="",
        at=datetime(2026, 3, 14, tzinfo=UTC),
        folder_command=folder_command,
    )
    return StoredProof(1, proof)


def test_spec_lint_runs_before_spec_tests_whatever_the_markers_order() -> None:
    commands = {"bug-regression": PYTEST, "lint": RUFF}

    assert list_spec_steps(commands) == (LINT_STEP, TESTS_STEP)


def test_a_marker_with_only_bug_regression_gives_only_spec_tests() -> None:
    assert list_spec_steps({"bug-regression": PYTEST}) == (TESTS_STEP,)


def test_no_commands_give_no_spec_steps() -> None:
    assert list_spec_steps({}) == ()


def test_a_subfolder_other_than_lint_and_bug_regression_gives_no_step() -> None:
    assert list_spec_steps({"perf": ("bench",)}) == ()


def test_spec_steps_neither_narrow_nor_pick_by_paths() -> None:
    steps = list_spec_steps({"bug-regression": PYTEST, "lint": RUFF})

    assert all(not step.narrows and step.paths == () for step in steps)
    assert [choose_changed_since(step, "start", "now") for step in steps] == [None, None]


def test_a_base_without_a_marker_reads_as_no_commands() -> None:
    assert read_marker_commands(None) == NO_SPEC_COMMANDS


def test_a_malformed_base_marker_reads_as_why() -> None:
    assert isinstance(MALFORMED_ERROR, str)
    assert "isn't valid TOML" in MALFORMED_ERROR


def test_a_carried_proof_of_a_new_kind_adds_its_folder_commands_step() -> None:
    base = read_marker_commands(TESTS_ONLY)

    steps = list_task_spec_steps(base, (stored("rule", RUFF),), ())

    assert steps == (LINT_STEP, TESTS_STEP)


def test_the_bases_command_wins_over_a_carried_proofs() -> None:
    base = read_marker_commands(TESTS_ONLY)

    assert list_task_spec_steps(base, (stored("test", ("pytest",)),), ()) == (TESTS_STEP,)


def test_a_malformed_base_marker_gives_no_spec_steps_even_with_proofs() -> None:
    assert list_task_spec_steps(MALFORMED_ERROR, (stored("rule", RUFF),), ()) == ()


def test_the_unread_notice_names_the_marker_and_why() -> None:
    assert word_marker_unread(MARKER, "it's broken.") == (
        "spec/orbit.toml can't be read, so tasks run neither Spec lint nor Spec tests until it"
        " changes: it's broken."
    )


class Published:
    def __init__(self) -> None:
        self.events: list[Event] = []

    async def __call__(self, event: Event) -> None:
        self.events.append(event)


def marked_tree(text: str | None, commit: str = "base", folder: str = "spec") -> FakeTree:
    tree = FakeTree()
    put_marker(tree, text, commit, folder)
    return tree


def put_marker(tree: FakeTree, text: str | None, commit: str, folder: str = "spec") -> None:
    marker = f"{folder}/orbit.toml"
    tree.tracked[commit] = [] if text is None else [marker]
    if text is not None:
        tree.files[commit, marker] = text


async def test_the_steps_come_from_the_bases_marker() -> None:
    published = Published()
    spec_steps = SpecSteps(marked_tree(BOTH), None, published, find_no_work_start)

    assert await spec_steps.list_steps("1", (), ()) == (LINT_STEP, TESTS_STEP)
    assert published.events == []


async def test_the_marker_is_read_from_the_configured_folder() -> None:
    spec_steps = SpecSteps(
        marked_tree(TESTS_ONLY, folder="checks"), "checks", Published(), find_no_work_start
    )

    assert await spec_steps.list_steps("1", (), ()) == (TESTS_STEP,)


async def test_a_base_without_a_marker_gives_steps_only_for_carried_proofs() -> None:
    spec_steps = SpecSteps(marked_tree(None), None, Published(), find_no_work_start)

    assert await spec_steps.list_steps("1", (), ()) == ()
    assert await spec_steps.list_steps("1", (stored("test", PYTEST),), ()) == (TESTS_STEP,)


async def test_a_task_on_held_work_takes_the_steps_of_the_marker_that_work_holds() -> None:
    tree = marked_tree(TESTS_ONLY)
    put_marker(tree, BOTH, "c3")
    spec_steps = SpecSteps(tree, None, Published(), {"2": "c3"}.get)

    held = await spec_steps.list_steps("2", (), ())
    unheld = await spec_steps.list_steps("1", (), ())

    assert (held, unheld) == ((LINT_STEP, TESTS_STEP), (TESTS_STEP,))


async def test_without_a_tree_there_are_no_spec_steps() -> None:
    spec_steps = SpecSteps(None, None, Published(), find_no_work_start)

    assert await spec_steps.list_steps("1", (stored("test", PYTEST),), ()) == ()


UNREADABLE_MARKERS = [
    TrackedFile(MARKER, "symlink", b"../orbit.toml"),
    TrackedFile(MARKER, "file", b"\xff\xfe[lint"),
]
UNREADABLE_IDS = ["a symlink", "non-UTF-8 bytes"]


@pytest.mark.parametrize("raw", UNREADABLE_MARKERS, ids=UNREADABLE_IDS)
async def test_a_marker_git_holds_as_other_than_a_utf8_file_is_no_marker_and_no_notice(
    raw: TrackedFile,
) -> None:
    tree = marked_tree(MALFORMED)
    tree.raw["base", MARKER] = raw
    published = Published()
    spec_steps = SpecSteps(tree, None, published, find_no_work_start)

    assert await spec_steps.list_steps("1", (stored("test", PYTEST),), ()) == (TESTS_STEP,)
    assert published.events == []


async def test_the_marker_is_read_once_per_base() -> None:
    tree = marked_tree(TESTS_ONLY)
    spec_steps = SpecSteps(tree, None, Published(), find_no_work_start)
    await spec_steps.list_steps("1", (), ())
    put_marker(tree, BOTH, "base")

    kept = await spec_steps.list_steps("1", (), ())

    assert kept == (TESTS_STEP,)
    assert len(tree.asked_under) == 1


async def test_a_base_moved_outside_a_landing_reads_its_own_marker() -> None:
    tree = marked_tree(BOTH)
    spec_steps = SpecSteps(tree, None, Published(), find_no_work_start)
    await spec_steps.list_steps("1", (), ())
    put_marker(tree, TESTS_ONLY, "c9")
    tree.base = "c9"

    assert await spec_steps.list_steps("1", (), ()) == (TESTS_STEP,)


def move_marker(tree: FakeTree, text: str, commit: str) -> None:
    put_marker(tree, text, commit)
    tree.base = commit


async def test_a_malformed_marker_is_noticed_once_until_its_text_changes() -> None:
    tree = marked_tree(MALFORMED)
    published = Published()
    spec_steps = SpecSteps(tree, None, published, find_no_work_start)

    first = await spec_steps.list_steps("1", (stored("test", PYTEST),), ())
    second = await spec_steps.list_steps("1", (), ())
    move_marker(tree, MALFORMED, "c1")
    unchanged = await spec_steps.list_steps("1", (), ())
    move_marker(tree, f"{MALFORMED}x", "c2")
    await spec_steps.list_steps("1", (), ())

    assert first == second == unchanged == ()
    assert isinstance(MALFORMED_ERROR, str)
    assert read_notices(published.events)[0] == word_marker_unread(MARKER, MALFORMED_ERROR)
    assert len(read_notices(published.events)) == 2


async def test_a_malformed_marker_fixed_and_broken_again_is_noticed_again() -> None:
    tree = marked_tree(MALFORMED)
    published = Published()
    spec_steps = SpecSteps(tree, None, published, find_no_work_start)

    await spec_steps.list_steps("1", (), ())
    move_marker(tree, TESTS_ONLY, "c1")
    await spec_steps.list_steps("1", (), ())
    move_marker(tree, MALFORMED, "c2")
    await spec_steps.list_steps("1", (), ())

    assert len(read_notices(published.events)) == 2


async def test_asked_twice_at_once_the_malformed_marker_is_read_and_noticed_once() -> None:
    tree = marked_tree(MALFORMED)
    published = Published()
    spec_steps = SpecSteps(tree, None, published, find_no_work_start)

    await asyncio.gather(spec_steps.list_steps("1", (), ()), spec_steps.list_steps("1", (), ()))

    assert len(tree.asked_under) == 1
    assert len(read_notices(published.events)) == 1


async def test_a_base_moved_while_its_marker_is_read_is_read_again_next_time() -> None:
    tree = GatedTree()
    put_marker(tree, TESTS_ONLY, "base")
    spec_steps = SpecSteps(tree, None, Published(), find_no_work_start)
    reading = asyncio.ensure_future(spec_steps.list_steps("1", (), ()))
    await asyncio.wait_for(tree.reading.wait(), 5)
    move_marker(tree, BOTH, "c1")
    tree.gate.set()

    during = await asyncio.wait_for(reading, 5)
    fresh = await spec_steps.list_steps("1", (), ())

    assert during == (TESTS_STEP,)
    assert fresh == (LINT_STEP, TESTS_STEP)
    assert len(tree.asked_under) == 2


async def test_a_marker_git_cant_read_raises_and_is_read_again_next_time() -> None:
    tree = marked_tree(TESTS_ONLY)
    tree.failures["list_tracked_under"] = TreeFailed("git ls-tree failed")
    spec_steps = SpecSteps(tree, None, Published(), find_no_work_start)

    with pytest.raises(TreeFailed, match="git ls-tree failed"):
        await spec_steps.list_steps("1", (), ())

    assert await spec_steps.list_steps("1", (), ()) == (TESTS_STEP,)


async def test_a_base_git_cant_name_raises_and_is_read_again_next_time() -> None:
    tree = marked_tree(TESTS_ONLY)
    tree.failures["base_commit"] = TreeFailed("git rev-parse failed")
    spec_steps = SpecSteps(tree, None, Published(), find_no_work_start)

    with pytest.raises(TreeFailed, match="git rev-parse failed"):
        await spec_steps.list_steps("1", (), ())

    assert await spec_steps.list_steps("1", (), ()) == (TESTS_STEP,)


def test_the_commands_type_is_the_markers() -> None:
    assert read_marker_commands(TESTS_ONLY) == SpecCommands({"bug-regression": PYTEST})
