from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.habitat_detection import HabitatDetection
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.checks import Setup
from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.habitats import HabitatOrigin, start_habitat
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import (
    HABITAT_BUILDER,
    Event,
    HabitatChanged,
    SessionStateChanged,
    TaskState,
)
from tests.agent_fakes import (
    FakeStore,
    FakeTree,
    Script,
    checking,
    habitat_building,
    habitat_detecting_of,
    session_for,
    until_marked,
)
from tests.habitat_fakes import SLICE_ID, FakeBuildRuntime, FakeCheckouts, PlacedSteps
from tests.waiting import eventually

ON = HabitatSettings(tools_image="localhost/tools:test")
MIRROR = "/state/mirrors/w1.git"
SETUP = Setup(command=("uv", "sync"), watch=("pyproject.toml",))
LINT = VerificationStep(name="Lint", command=("ruff", "check"))
TESTS = VerificationStep(name="Tests", command=("pytest",))
TRACKED = ("Dockerfile", "uv.lock", "pyproject.toml", "src/main.py")


def tree_tracking(*files: str, setup: Setup | None = SETUP) -> FakeTree:
    tree = FakeTree()
    tree.tracked[tree.base] = list(files)
    tree.setup = setup
    return tree


def proven_store() -> FakeStore:
    store = FakeStore()
    origin = HabitatOrigin("repository", "Dockerfile", None)
    store.habitat_kept = replace(
        start_habitat("w1", origin, ()), state="proven", slice_digest=SLICE_ID
    )
    return store


def opening(
    runtime: FakeBuildRuntime,
    steps: PlacedSteps,
    *,
    checks: tuple[VerificationStep, ...] = (LINT, TESTS),
    tree: FakeTree | None = None,
    **parts: Any,
) -> tuple[WorkspaceHost, FakeStore, FakeCheckouts]:
    scripts: tuple[Script, ...] = parts.pop("scripts", ())
    given = parts.pop("store", None)
    kept_in: FakeStore = given if given is not None else FakeStore()
    given_checkouts = parts.pop("checkouts", None)
    made_in: FakeCheckouts = given_checkouts if given_checkouts is not None else FakeCheckouts()
    options: dict[str, Any] = {
        "habitats": ON,
        "habitat_runtime": runtime,
        "habitat_checkouts": HabitatCheckouts(made_in, MIRROR),
        "verification": checking(checks, steps),
        **parts,
    }
    built_in = tree if tree is not None else tree_tracking(*TRACKED)
    session, _, _ = session_for(
        *scripts, tree=built_in, store=kept_in, workspace_id="w1", **options
    )
    return session, kept_in, made_in


async def built(session: WorkspaceHost) -> list[Event]:
    events = await until_marked(session)
    await eventually(lambda: not habitat_detecting_of(session).running, poll=0)
    await eventually(lambda: not habitat_building(session), poll=0)
    return events + await until_marked(session)


def states(events: Sequence[Event]) -> list[str]:
    return [event.state for event in events if isinstance(event, HabitatChanged)]


def builder_tasks(session: WorkspaceHost) -> list[TaskState]:
    return [state for state in session._board.tasks if state.task.role == HABITAT_BUILDER]


def detection_of(session: WorkspaceHost) -> HabitatDetection:
    detection = session._habitat
    assert detection is not None, "the session detects no habitat"
    return detection


def state_of(session: WorkspaceHost) -> SessionStateChanged:
    return session._states.current()[session._keeper.id]
