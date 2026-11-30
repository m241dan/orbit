"""Steps with ``paths``: which steps a task's changes pick, how the config refuses a glob no git
path can match, and a task's verification running only the steps its changes call for."""

from collections.abc import Sequence
from typing import Any

import pytest

from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Verification, Verifier
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.config import load_config
from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.verification import VerificationStep, pick_steps_for_changes
from orbit.protocol import Event, TaskSpec, VerificationSkipped
from tests.agent_fakes import ROLES, FakeWorkspace, Steps

A = VerificationStep("A", ("a",))
B = VerificationStep("B", ("b",), paths=("docs/**",))
C = VerificationStep("C", ("c",), paths=("src/**",))
ROOT = "/work"


def names(steps: Sequence[VerificationStep]) -> list[str]:
    """The names of ``steps``, in order."""
    return [step.name for step in steps]


# Which steps a task's changes pick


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


# The config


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


# A task's verification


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


async def test_a_fix_of_a_failed_step_c_that_changed_docs_runs_b_and_c() -> None:
    steps = Steps(False, True, True)
    changed = FakeChangedPaths(["src/y.py"])
    lane = Lane((B, C), steps, changed, "t1", "t3")
    failed = lane.add()
    assert await lane.verifier.check(failed, "t0", ROOT) == (C, "1 test failed")
    changed.paths = ["docs/x.md"]
    fix = lane.add(fixes=failed)

    assert await lane.verifier.check(fix, "t2", ROOT) is None
    assert steps.runs == ["C", "B", "C"]


async def test_a_fix_of_a_task_whose_failed_step_is_unknown_runs_every_step() -> None:
    steps = Steps(True, True)
    changed = FakeChangedPaths(["README.md"])
    lane = Lane((B, C), steps, changed, "t1")
    fix = lane.add(fixes=lane.add())

    assert await lane.verifier.check(fix, "t0", ROOT) is None
    assert steps.runs == ["B", "C"]
    assert changed.asked == []


async def test_a_task_that_passes_again_forgets_the_step_it_failed_at() -> None:
    steps = Steps(False, True, True, True)
    changed = FakeChangedPaths(["src/y.py"])
    lane = Lane((B, C), steps, changed, "t1", "t2", "t3")
    task_id = lane.add()
    await lane.verifier.check(task_id, "t0", ROOT)
    assert await lane.verifier.check(task_id, "t0", ROOT) is None
    changed.paths = ["README.md"]
    fix = lane.add(fixes=task_id)

    # Its failed step forgotten, the fix runs every step.
    assert await lane.verifier.check(fix, "t0", ROOT) is None
    assert steps.runs == ["C", "C", "B", "C"]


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
    task_id = tasks.board.add(TaskSpec(prompt="Do it."))

    assert await verifier.check(task_id, "before", ROOT) is None
    assert steps.runs == ["B", "C"]
