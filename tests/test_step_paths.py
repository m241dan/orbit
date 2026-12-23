"""Steps with ``paths``: which steps a task's changes pick, how the config refuses a glob no git
path can match, and a task's verification running only the steps its changes call for."""

import asyncio
from collections.abc import Sequence
from typing import Any

import pytest

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Verification, Verifier
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.agent_task import Limits
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.config import load_config
from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.verification import (
    FixTarget,
    VerificationStep,
    pick_steps_for_changes,
    word_not_called_for,
)
from orbit.protocol import (
    Event,
    RunTasks,
    SettingsChanged,
    TaskSpec,
    TurnEndReason,
    VerificationChanged,
    VerificationSkipped,
)
from tests.agent_fakes import (
    ROLES,
    RUN_PLACE,
    Call,
    Checking,
    FakeWorkspace,
    Script,
    Steps,
    board,
    board_of,
    build_desk,
    events_until,
    idle,
    keeps_claiming,
    local_step_images,
    run,
    send,
    session_for,
)
from tests.task_clocks import NOW

A = VerificationStep("A", ("a",))
B = VerificationStep("B", ("b",), paths=("docs/**",))
C = VerificationStep("C", ("c",), paths=("src/**",))
ROOT = "/work"


def names(steps: Sequence[VerificationStep]) -> list[str]:
    """The names of ``steps``, in order."""
    return [step.name for step in steps]


def test_a_change_picks_the_steps_without_paths_and_those_it_matches() -> None:
    assert names(pick_steps_for_changes((A, B, C), ["docs/x.md"], None)) == ["A", "B"]


def test_a_change_no_glob_matches_picks_only_the_steps_without_paths() -> None:
    assert names(pick_steps_for_changes((A, B, C), ["README.md"], None)) == ["A"]


def test_changes_that_cannot_be_told_pick_every_step() -> None:
    assert names(pick_steps_for_changes((A, B, C), None, None)) == ["A", "B", "C"]


def test_a_fix_picks_the_step_it_fixes_whatever_its_paths() -> None:
    assert names(pick_steps_for_changes((A, B, C), ["docs/x.md"], "C")) == ["A", "B", "C"]


def test_no_change_picks_only_the_steps_without_paths() -> None:
    assert names(pick_steps_for_changes((A, B, C), [], None)) == ["A"]


def loaded_steps(*steps: dict[str, Any]) -> tuple[VerificationStep, ...]:
    """The steps a config holding ``steps`` loads."""
    return load_config({"verification": {"steps": list(steps)}}, ROLES).verification.steps


def test_a_step_without_paths_has_none() -> None:
    [step] = loaded_steps({"name": "A", "command": ["a"]})
    assert step.paths == ()


def test_a_step_with_paths_loads_them() -> None:
    [step] = loaded_steps({"name": "C", "command": ["c"], "paths": ["src/**"]})
    assert step.paths == ("src/**",)


@pytest.mark.parametrize("glob", ["src/", "/src/**", "./src/**", "src//x", "src/../x"])
def test_a_glob_no_git_path_can_match_is_refused_naming_the_step(glob: str) -> None:
    with pytest.raises(ConfigError) as raised:
        loaded_steps(
            {"name": "A", "command": ["a"]},
            {"name": "Tests", "command": ["t"], "paths": ["tests/**", glob]},
        )
    assert "step 2 (Tests) paths" in str(raised.value)
    assert f'"{glob}" can never match a git path' in str(raised.value)


class FakeChangedPaths:
    """Reports ``paths`` as those changed between any two trees, recording each ask."""

    def __init__(self, paths: list[str] | None) -> None:
        self.paths = paths
        self.asked: list[tuple[str, str, str]] = []

    async def __call__(self, root: str, before: str, after: str) -> list[str] | None:
        self.asked.append((root, before, after))
        return self.paths


class Lane:
    """A verifier of a board's tasks with ``checks``, its steps run by ``steps``, its trees
    told by a workspace reporting ``trees`` in turn and its changes by ``changed``."""

    def __init__(
        self,
        checks: tuple[VerificationStep, ...],
        steps: Steps,
        changed: FakeChangedPaths,
        *trees: object,
    ) -> None:
        self.published: list[Event] = []
        self.tasks = Tasks(TaskBoard(), self.publish)
        verification = Verification(steps, FakeWorkspace(*trees), changed_paths=changed)
        self.verifier = Verifier(verification, lambda: checks, self.tasks, self.publish)
        self.verifier.images = local_step_images()

    async def publish(self, event: Event) -> None:
        self.published.append(event)

    def add(self, fixes: str | None = None) -> str:
        """Add a task, fixing task ``fixes`` if given; returns its id."""
        return self.tasks.board.add(TaskSpec(prompt="Do it."), fixes=fixes)


async def test_a_task_runs_only_the_steps_its_changes_call_for() -> None:
    steps = Steps(True)
    changed = FakeChangedPaths(["docs/x.md"])
    lane = Lane((B, C), steps, changed, "after")
    task_id = lane.add()

    assert await lane.verifier.check(task_id, "before", ROOT) is None
    assert steps.runs == ["B"]
    assert changed.asked == [(ROOT, "before", "after")]


async def test_a_task_no_step_checks_is_skipped_saying_so() -> None:
    steps = Steps()
    lane = Lane((C,), steps, FakeChangedPaths(["docs/x.md"]), "after")
    task_id = lane.add()

    assert await lane.verifier.check(task_id, "before", ROOT) is None
    assert steps.runs == []
    assert VerificationSkipped(task_id=task_id, reason="no_matching_steps") in lane.published


async def test_a_fix_runs_the_steps_the_changes_since_its_chain_started_call_for() -> None:
    steps = Steps(True, True)
    changed = FakeChangedPaths(["src/a.py", "docs/x.md"])
    lane = Lane((C, B), steps, changed, "t3")
    fix = lane.add(fixes=lane.add())

    assert await lane.verifier.check(fix, "t2", ROOT, fixing=FixTarget("C", "t0")) is None
    assert steps.runs == ["C", "B"]
    assert changed.asked == [(ROOT, "t0", "t3")]


async def test_a_fix_runs_the_step_it_fixes_whatever_the_changes() -> None:
    steps = Steps(True)
    changed = FakeChangedPaths(["README.md"])
    lane = Lane((B, C), steps, changed, "t3")
    fix = lane.add(fixes=lane.add())

    assert await lane.verifier.check(fix, "t2", ROOT, fixing=FixTarget("C", "t0")) is None
    assert steps.runs == ["C"]


async def test_a_fix_whose_target_is_unknown_runs_every_step() -> None:
    steps = Steps(True, True)
    changed = FakeChangedPaths(["README.md"])
    lane = Lane((B, C), steps, changed, "t1")
    fix = lane.add(fixes=lane.add())

    assert await lane.verifier.check(fix, "t0", ROOT) is None
    assert steps.runs == ["B", "C"]
    assert changed.asked == []


async def test_a_fix_whose_chain_start_is_unknown_runs_every_step() -> None:
    steps = Steps(True, True)
    changed = FakeChangedPaths(["README.md"])
    lane = Lane((B, C), steps, changed, "t1")
    fix = lane.add(fixes=lane.add())

    assert await lane.verifier.check(fix, "t0", ROOT, fixing=FixTarget("C", None)) is None
    assert steps.runs == ["B", "C"]
    assert changed.asked == []


async def test_a_task_that_is_no_fix_ignores_a_fix_target() -> None:
    steps = Steps(True)
    changed = FakeChangedPaths(["src/a.py"])
    lane = Lane((B, C), steps, changed, "t1")
    task_id = lane.add()

    assert await lane.verifier.check(task_id, "t0", ROOT, fixing=FixTarget("B", "s")) is None
    assert steps.runs == ["C"]
    assert changed.asked == [(ROOT, "t0", "t1")]


async def test_changes_that_cannot_be_told_run_every_step() -> None:
    steps = Steps(True, True)
    lane = Lane((B, C), steps, FakeChangedPaths(None), "after")
    task_id = lane.add()

    assert await lane.verifier.check(task_id, "before", ROOT) is None
    assert steps.runs == ["B", "C"]


async def test_trees_that_are_not_git_trees_run_every_step() -> None:
    steps = Steps(True, True)
    changed = FakeChangedPaths(["docs/x.md"])
    lane = Lane((B, C), steps, changed, 2)
    task_id = lane.add()

    assert await lane.verifier.check(task_id, 1, ROOT) is None
    assert steps.runs == ["B", "C"]
    assert changed.asked == []


async def test_without_paths_anywhere_git_is_not_asked_what_changed() -> None:
    steps = Steps(True)
    changed = FakeChangedPaths(["docs/x.md"])
    lane = Lane((A,), steps, changed, "after")
    task_id = lane.add()

    assert await lane.verifier.check(task_id, "before", ROOT) is None
    assert steps.runs == ["A"]
    assert changed.asked == []


async def test_without_a_way_to_tell_the_changes_every_step_runs() -> None:
    steps = Steps(True, True)
    published: list[Event] = []

    async def publish(event: Event) -> None:
        published.append(event)

    tasks = Tasks(TaskBoard(), publish)
    verification = Verification(steps, FakeWorkspace("after"))
    verifier = Verifier(verification, lambda: (B, C), tasks, publish)
    verifier.images = local_step_images()
    task_id = tasks.board.add(TaskSpec(prompt="Do it."))

    assert await verifier.check(task_id, "before", ROOT) is None
    assert steps.runs == ["B", "C"]


LINT = VerificationStep("Lint", ("lint",), paths=("src/**",))
DOCS = VerificationStep("Docs", ("docs",), paths=("docs/**",))
OTHER = VerificationStep("Other", ("other",), paths=("other/**",))
TASK_CHANGES = ["src/a.py", "docs/x.md"]
"""What the user's task changed: code and docs."""


class CountedTrees:
    """A workspace whose tree is ``t0``, ``t1`` and so on, a new one each time it's told."""

    def __init__(self) -> None:
        self.told = 0

    async def __call__(self, root: str) -> object:
        tree = f"t{self.told}"
        self.told += 1
        return tree


class ChangesSinceStart(FakeChangedPaths):
    """Reports :data:`TASK_CHANGES` changed since ``t0``, where the user's task started, and
    only ``src/a.py`` since any later tree, as a fix edits only the code."""

    def __init__(self) -> None:
        super().__init__(None)

    async def __call__(self, root: str, before: str, after: str) -> list[str] | None:
        self.asked.append((root, before, after))
        return TASK_CHANGES if before == "t0" else ["src/a.py"]


async def claims_done(call: Call) -> TurnEndReason:
    """Fetches the task and claims it done once."""
    await call("get_task")
    await call("complete_task", summary="done")
    return "completed"


def path_session(steps: Steps, changed: FakeChangedPaths, *scripts: Script) -> WorkspaceHost:
    """A session checking with :data:`LINT`, :data:`DOCS` and :data:`OTHER`, run by ``steps``,
    telling what changed by ``changed``, whose agents play ``scripts``, each fixing a failure
    once."""
    verification = Verification(steps, CountedTrees(), changed_paths=changed)
    session, _, _ = session_for(
        *scripts,
        verification=Checking((LINT, DOCS, OTHER), verification),
        limits=Limits(max_attempts=1),
    )
    return session


async def test_a_fix_touching_only_code_runs_the_docs_step_its_task_never_ran() -> None:
    steps = Steps(False, False, True, True)
    changed = ChangesSinceStart()
    session = path_session(steps, changed, keeps_claiming, claims_done)
    events = await asyncio.wait_for(run(session), 5)

    assert steps.runs == ["Lint", "Lint", "Lint", "Docs"]
    assert {before for _, before, _ in changed.asked} == {"t0"}
    assert [t.status for t in board(events)] == ["completed", "completed"]


async def test_a_fix_of_a_fix_diffs_from_the_start_of_the_users_task() -> None:
    steps = Steps(False, False, False, False, True, True)
    changed = ChangesSinceStart()
    session = path_session(steps, changed, keeps_claiming, keeps_claiming, claims_done)
    events = await asyncio.wait_for(run(session), 5)

    assert steps.runs == ["Lint"] * 5 + ["Docs"]
    assert {before for _, before, _ in changed.asked} == {"t0"}
    first, fix, fix_of_fix = board(events)
    assert (fix.fixes, fix_of_fix.fixes) == (first.id, fix.id)
    assert fix_of_fix.status == "completed"


async def test_a_fix_of_a_fix_the_session_never_recorded_runs_every_step() -> None:
    steps = Steps(False, False, True, True, True)
    changed = ChangesSinceStart()
    session = path_session(steps, changed, keeps_claiming, claims_done)
    first = board_of(session).add(TaskSpec(prompt="Add a flag."))
    board_of(session).set_status(first, "completed", NOW)
    fix = board_of(session).add(TaskSpec(prompt="Fix it."), fixes=first)
    await send(session, RunTasks())
    events = await asyncio.wait_for(
        events_until(session, idle(), skip=(SettingsChanged, VerificationChanged)), 5
    )

    assert steps.runs == ["Lint", "Lint", "Lint", "Docs", "Other"]
    assert changed.asked == []
    _, _, fix_of_fix = board(events)
    assert fix_of_fix.fixes == fix and fix_of_fix.status == "completed"


async def test_a_plain_task_touching_only_code_runs_lint_and_not_docs() -> None:
    steps = Steps(True)
    session = path_session(steps, FakeChangedPaths(["src/a.py"]), claims_done)
    events = await asyncio.wait_for(run(session), 5)

    assert steps.runs == ["Lint"]
    assert [t.status for t in board(events)] == ["completed"]


def runs_checks(*steps: VerificationStep, replies: list[str]) -> Script:
    """Fetches the task and runs each of ``steps``, keeping the answers in ``replies``."""

    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        for step in steps:
            replies.append((await call("run_check", step=step.name)).text)
        return "completed"

    return script


async def ask_for_checks(
    changed: FakeChangedPaths, tree: object, before: object = "before"
) -> list[str]:
    """The answers to a coder asking for :data:`B` then :data:`C` with its tree at ``tree``, its
    task's having been at ``before``, and ``changed`` telling the changes."""
    replies: list[str] = []
    lane = Lane((B, C), Steps(*[True] * 9), changed, *[tree] * 9)
    script = runs_checks(B, C, replies=replies)
    desk, _ = build_desk(lane.publish, script, task_checks=(B, C))
    agent_run = AgentRun(lane.add(), lane.tasks, lane.verifier, desk)
    await asyncio.wait_for(agent_run.run(before, ROOT, place=RUN_PLACE), 5)
    return replies


async def test_an_agent_asking_for_a_check_its_changes_do_not_call_for_is_told_so() -> None:
    changed = FakeChangedPaths(["docs/x.md"])
    assert await ask_for_checks(changed, "after") == [
        "B: passed (all good)",
        word_not_called_for(C),
    ]
    assert set(changed.asked) == {(ROOT, "before", "after")}


async def test_an_agent_that_changed_nothing_yet_runs_any_check_it_asks_for() -> None:
    replies = await ask_for_checks(FakeChangedPaths([]), "before")
    assert replies == ["B: passed (all good)", "C: passed (all good)"]


async def test_an_agent_runs_every_check_it_asks_for_when_its_changes_cannot_be_told() -> None:
    replies = await ask_for_checks(FakeChangedPaths(["docs/x.md"]), "after", before=None)
    assert replies == ["B: passed (all good)", "C: passed (all good)"]


def test_a_check_not_called_for_says_verification_runs_it_once_a_change_does() -> None:
    assert word_not_called_for(C) == (
        "C: not needed, as you've changed none of the files it checks. Verification runs it if"
        " you do."
    )
