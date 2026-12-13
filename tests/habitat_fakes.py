"""A habitat runtime that builds, slices and runs containers on paper, checkouts that are only
names, and a step runner recording where each proof step ran."""

import asyncio
import contextlib
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass

from orbit.agent.application.ports import ContainerInfo, Place, RunningProcess, RuntimeFailed
from orbit.agent.domain.containers import BuildSpec, ContainerSpec
from orbit.agent.domain.verification import StepOutcome, StepPassed, VerificationStep

HABITAT_ID = "sha256:habitat"
"""The id of the image :class:`FakeBuildRuntime` builds."""

SLICE_ID = "sha256:slice"
"""The id of the slice :class:`FakeBuildRuntime` adds."""

BUILD_LINES = ("STEP 1/2: FROM debian", "STEP 2/2: RUN true")
"""The lines :class:`FakeBuildRuntime`'s builds print."""

SLICE_LINES = ("COPY /opt/orbit-tools/bin",)
"""The lines :class:`FakeBuildRuntime`'s slices print."""


@dataclass(frozen=True)
class SliceAsked:
    """A slice the runtime was asked to add: from ``tools_image`` onto ``habitat_image``,
    labelled ``labels``."""

    habitat_image: str
    tools_image: str
    labels: Mapping[str, str]


class FakeBuildRuntime:
    """Records each build in :attr:`builds`, each slice in :attr:`slices`, each container it
    starts in :attr:`started`, numbered ``container-<n>``, and each it stops in
    :attr:`stopped`. A build prints :data:`BUILD_LINES` and gives :data:`HABITAT_ID`, or, given
    a ``build_failure``, raises :class:`RuntimeFailed` with it; a slice prints
    :data:`SLICE_LINES` and gives :data:`SLICE_ID`. It runs no commands."""

    def __init__(self, build_failure: str | None = None) -> None:
        self.build_failure = build_failure
        self.builds: list[BuildSpec] = []
        self.slices: list[SliceAsked] = []
        self.started: list[tuple[str, ContainerSpec]] = []
        self.stopped: list[str] = []

    @property
    def running(self) -> list[str]:
        """The containers started and not stopped."""
        return [name for name, _ in self.started if name not in self.stopped]

    async def start(self, spec: ContainerSpec) -> str:
        name = f"container-{len(self.started) + 1}"
        self.started.append((name, spec))
        return name

    @contextlib.asynccontextmanager
    async def spawn(
        self, container_id: str, command: Sequence[str], cwd: str, env: Mapping[str, str]
    ) -> AsyncIterator[RunningProcess]:
        raise RuntimeFailed("the fake runtime runs no commands")
        yield  # Only so this is a generator.

    async def stop(self, container_id: str) -> None:
        await asyncio.sleep(0)  # Stopping takes a while, as asking Podman does.
        self.stopped.append(container_id)

    async def list_containers(self, labels: Mapping[str, str]) -> list[ContainerInfo]:
        return []

    async def build(self, spec: BuildSpec, on_line: Callable[[str], None]) -> str:
        self.builds.append(spec)
        for line in BUILD_LINES:
            on_line(line)
        if self.build_failure is not None:
            raise RuntimeFailed(self.build_failure)
        return HABITAT_ID

    async def add_slice(
        self,
        habitat_image: str,
        tools_image: str,
        labels: Mapping[str, str],
        on_line: Callable[[str], None],
    ) -> str:
        self.slices.append(SliceAsked(habitat_image, tools_image, labels))
        for line in SLICE_LINES:
            on_line(line)
        return SLICE_ID


CHECKOUTS = "/state/checkouts"
"""Where :class:`FakeCheckouts` says its checkouts are."""


class FakeCheckouts:
    """Checkouts that are only paths, ``/state/checkouts/<workspace>/<name>``: each made is in
    :attr:`made`, with its commit, each dropped in :attr:`dropped`, and those in :attr:`left`,
    by name, are found as left from earlier."""

    def __init__(self) -> None:
        self.made: list[tuple[str, str]] = []
        self.dropped: list[str] = []
        self.left: dict[str, str] = {}

    async def make(self, workspace_id: str, commit: str, name: str) -> str:
        path = f"{CHECKOUTS}/{workspace_id}/{name}"
        self.made.append((path, commit))
        return path

    async def collect(self, path: str, message: str) -> str | None:
        return None

    async def drop(self, path: str) -> None:
        await asyncio.sleep(0)  # Dropping takes a while, as deleting a tree does.
        self.dropped.append(path)

    async def find(self, workspace_id: str, name: str) -> str | None:
        return self.left.get(name)


@dataclass(frozen=True)
class StepRun:
    """A step run: the step ``name``, in ``root``, in ``place``."""

    name: str
    root: str
    place: Place


class PlacedSteps:
    """A step runner recording each run in :attr:`runs`; a step passes printing ``ok`` unless
    ``outcomes`` gives its outcome by name. While :attr:`gate` is set, each run waits for it
    first."""

    def __init__(self, outcomes: Mapping[str, StepOutcome] | None = None) -> None:
        self.outcomes = dict(outcomes or {})
        self.runs: list[StepRun] = []
        self.gate: asyncio.Event | None = None

    async def __call__(self, step: VerificationStep, root: str, place: Place) -> StepOutcome:
        self.runs.append(StepRun(step.name, root, place))
        if self.gate is not None:
            await self.gate.wait()
        return self.outcomes.get(step.name, StepPassed("ok"))
