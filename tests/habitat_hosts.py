"""Workspace hosts opening with habitats on, building through the stand-ins of
``tests.habitat_fakes``, what they publish as their habitats are detected and built, and the
habitat builder's tasks they queue, their habitats' detection and their sessions' state."""

from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from orbit.agent import WorkspaceHost
from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.habitat_detection import HabitatDetection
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

ON = HabitatSettings(enabled=True, tools_image="localhost/tools:test")
MIRROR = "/state/mirrors/w1.git"
SETUP = Setup(command=("uv", "sync"), watch=("pyproject.toml",))
LINT = VerificationStep(name="Lint", command=("ruff", "check"))
TESTS = VerificationStep(name="Tests", command=("pytest",))
TRACKED = ("Dockerfile", "uv.lock", "pyproject.toml", "src/main.py")


class BaseTracking(FakeTree):
    """A tree whose commits track what its base does, unless :attr:`tracked` says otherwise,
    as a coder's commits that add or remove no file would."""

    async def tracked_files(self, commit: str) -> list[str]:
        tracked = await super().tracked_files(commit)
        return tracked if commit in self.tracked else self.tracked.get(self.base, [])


def tree_tracking(*files: str, setup: Setup | None = SETUP) -> FakeTree:
    """A tree whose base commit, and every commit not otherwise tracked, tracks ``files``, set
    up with ``setup``."""
    tree = BaseTracking()
    tree.tracked[tree.base] = list(files)
    tree.setup = setup
    return tree


def proven_store() -> FakeStore:
    """A store keeping ``w1``'s habitat, from its root Dockerfile, proven on :data:`SLICE_ID`,
    as a host that builds none needs one to run its coders' work."""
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
    """The workspace ``w1`` opening with habitats on, building with ``runtime`` and proving
    with ``steps`` and ``checks``, its agents working in ``tree``, by default one tracking
    :data:`TRACKED`, and playing the ``scripts`` ``parts`` may give; the other ``parts`` go to
    its host, its ``store`` and ``checkouts`` fresh ones unless they give them. Its store and
    checkouts come with it."""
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
    """The events ``session`` publishes as a frontend attaches, its habitat is detected and
    built."""
    events = await until_marked(session)
    await eventually(lambda: not habitat_detecting_of(session).running, poll=0)
    await eventually(lambda: not habitat_building(session), poll=0)
    return events + await until_marked(session)


def states(events: Sequence[Event]) -> list[str]:
    """The states of the habitat each ``HabitatChanged`` among ``events`` gives, in order."""
    return [event.state for event in events if isinstance(event, HabitatChanged)]


def builder_tasks(session: WorkspaceHost) -> list[TaskState]:
    """The habitat builder's tasks on ``session``'s board, in board order."""
    return [state for state in session._board.tasks if state.task.role == HABITAT_BUILDER]


def detection_of(session: WorkspaceHost) -> HabitatDetection:
    """What detects ``session``'s habitat, and owns its record.

    Fails the test if the session detects no habitat."""
    detection = session._habitat
    assert detection is not None, "the session detects no habitat"
    return detection


def state_of(session: WorkspaceHost) -> SessionStateChanged:
    """The state of ``session``'s open session as connections are sent it now."""
    return session._states.current()[session._keeper.id]
