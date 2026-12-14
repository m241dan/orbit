"""Detecting a workspace's habitat as it opens, or as a read-only orbit takes the repository
over: the record saved and published, kept when it still holds, left as it was when the tree or
store fails, and nothing at all with habitats off; and the habitat's inputs read at a commit
from one listing of the tree."""

from dataclasses import replace
from typing import Any

import pytest
from opentelemetry.trace import StatusCode

from orbit.agent import HostParts, WorkspaceHost
from orbit.agent.application.habitat_detection import (
    DetectionParts,
    HabitatDetection,
    read_habitat_inputs,
)
from orbit.agent.application.ports import ReadFailed, StoreFailed, TreeFailed
from orbit.agent.domain.checks import Setup
from orbit.agent.domain.habitat_settings import HabitatConfig, HabitatSettings
from orbit.agent.domain.habitats import HabitatOrigin, HabitatRecord, start_habitat
from orbit.protocol import Event, HabitatChanged, OwnershipOffered, TakeOwnership
from orbit.tracing import SpanName
from tests.agent_fakes import (
    ACCEPTED,
    OWNER,
    FakeCopies,
    FakeLock,
    FakeStore,
    FakeTree,
    copy_keeping_of,
    events_until,
    habitat_detecting_of,
    send,
    session_for,
    snapshot_of,
    start_owned_of,
    until_marked,
)
from tests.telemetry_helpers import Traced
from tests.waiting import eventually

ORBITS = HabitatConfig(
    dockerfile="deploy/Containerfile", target="toolchain", allowed_hosts=("cdn.playwright.dev",)
)
"""Orbit's own ``[habitat]`` table."""

CONFIGURED = start_habitat(
    "w1",
    HabitatOrigin("configured", "deploy/Containerfile", "toolchain"),
    ("cdn.playwright.dev",),
)
"""The record of a habitat detected from Orbit's own table, its Dockerfile tracked."""

ON = HabitatSettings(enabled=True)


def tree_tracking(*files: str) -> FakeTree:
    """A tree whose base commit tracks ``files``."""
    tree = FakeTree()
    tree.tracked[tree.base] = list(files)
    return tree


def opening(store: FakeStore, tree: FakeTree | None, **parts: Any) -> WorkspaceHost:
    """The workspace ``w1``, saved in ``store``, its agents working in ``tree``, with habitats
    on and Orbit's own table unless ``parts`` say otherwise; ``parts`` go to its host."""
    options: dict[str, Any] = {"habitats": ON, "habitat_config": ORBITS, **parts}
    session, _, _ = session_for(tree=tree, store=store, workspace_id="w1", **options)
    return session


async def opened(session: WorkspaceHost) -> list[Event]:
    """The events ``session`` publishes as a frontend attaches and its habitat is detected."""
    events = await until_marked(session)
    await eventually(lambda: not habitat_detecting_of(session).running, poll=0)
    return events + await until_marked(session)


def habitats(events: list[Event]) -> list[HabitatChanged]:
    return [event for event in events if isinstance(event, HabitatChanged)]


async def test_opening_orbits_repository_stores_and_publishes_its_configured_habitat() -> None:
    store = FakeStore()
    session = opening(store, tree_tracking("deploy/Containerfile", "uv.lock"))

    events = await opened(session)

    expected = HabitatChanged(
        workspace_id="w1",
        state="none",
        source="configured",
        dockerfile_path="deploy/Containerfile",
        target="toolchain",
    )
    assert store.habitat_kept == CONFIGURED
    assert habitats(events) == [expected]
    assert (await snapshot_of(session)).habitat == expected
    await session.close()


async def test_opening_a_repository_with_only_a_lockfile_finds_no_dockerfile() -> None:
    store = FakeStore()
    session = opening(store, tree_tracking("uv.lock"), habitat_config=None)

    events = await opened(session)

    expected = HabitatChanged(workspace_id="w1", state="none", source="repository")
    assert store.habitat_kept == start_habitat("w1", HabitatOrigin("repository", None, None), ())
    assert habitats(events) == [expected]
    assert (await snapshot_of(session)).habitat == expected
    await session.close()


async def test_reopening_with_nothing_changed_publishes_nothing_new() -> None:
    store = FakeStore()
    store.habitat_kept = CONFIGURED
    session = opening(store, tree_tracking("deploy/Containerfile"))

    events = await opened(session)

    assert habitats(events) == []
    assert store.habitat_kept is CONFIGURED
    assert (await snapshot_of(session)).habitat == HabitatChanged(
        workspace_id="w1",
        state="none",
        source="configured",
        dockerfile_path="deploy/Containerfile",
        target="toolchain",
    )
    await session.close()


async def test_outside_a_git_repository_the_habitat_is_detected_from_no_files() -> None:
    store = FakeStore()
    session = opening(store, None)

    await opened(session)

    assert store.habitat_kept == replace(
        CONFIGURED,
        dockerfile_path=None,
        last_failure="The configured habitat Dockerfile deploy/Containerfile isn't in the"
        " repository at the base commit.",
    )
    await session.close()


async def test_without_agents_the_habitat_is_detected_from_no_files() -> None:
    store = FakeStore()
    session = WorkspaceHost(
        HostParts(store=store, workspace_id="w1", habitats=ON, habitat_config=ORBITS)
    )

    await opened(session)

    assert store.habitat_kept is not None
    assert store.habitat_kept.dockerfile_path is None
    await session.close()


async def test_a_tree_git_cannot_list_opens_with_no_record_and_the_error_on_the_span() -> None:
    traced = Traced()
    store = FakeStore()
    tree = tree_tracking("deploy/Containerfile")
    tree.failures["tracked_files"] = TreeFailed("git ls-tree failed: bad revision")
    session = opening(store, tree, telemetry=traced.telemetry)

    events = await opened(session)

    assert habitats(events) == []
    assert store.habitat_kept is None
    assert (await snapshot_of(session)).habitat is None
    await session.close()
    [span] = traced.spans(SpanName.HABITAT_DETECTION)
    assert span.parent is None
    assert dict(span.attributes or {}) == {"orbit.workspace.id": "w1"}
    assert span.status.status_code is StatusCode.ERROR
    message = "The habitat couldn't be detected: git ls-tree failed: bad revision"
    assert span.status.description == message


async def test_with_habitats_off_nothing_is_detected_saved_or_sent() -> None:
    store = FakeStore()
    session = opening(store, tree_tracking("deploy/Containerfile"), habitats=HabitatSettings())

    events = await opened(session)

    assert habitats(events) == []
    assert store.habitat_kept is None
    assert (await snapshot_of(session)).habitat is None
    await session.close()


async def test_a_read_only_workspace_detects_nothing() -> None:
    store = FakeStore()
    session = opening(store, tree_tracking("deploy/Containerfile"), owner=OWNER)

    events = await opened(session)

    assert habitats(events) == []
    assert store.habitat_kept is None
    await session.close()


EXPECTED = HabitatChanged(
    workspace_id="w1",
    state="none",
    source="configured",
    dockerfile_path="deploy/Containerfile",
    target="toolchain",
)
"""What a workspace detecting Orbit's own table publishes, its Dockerfile tracked."""


class CountingTree(FakeTree):
    """A tree counting how often its tracked files are listed, as each detection does once."""

    def __init__(self) -> None:
        super().__init__()
        self.listings = 0

    async def tracked_files(self, commit: str) -> list[str]:
        self.listings += 1
        return await super().tracked_files(commit)


async def answered(session: WorkspaceHost, take: bool) -> list[Event]:
    """The events ``session`` publishes once it offers the repository, up to accepting the
    answer ``take`` and, if taken, until its habitat's detection ends."""
    events = await events_until(session, lambda event: isinstance(event, OwnershipOffered))
    await send(session, TakeOwnership(take=take))
    answer = await events_until(session, lambda event: event == ACCEPTED)
    await eventually(lambda: not habitat_detecting_of(session).running, poll=0)
    return events + answer + await until_marked(session)


async def test_taking_the_repository_over_detects_and_publishes_the_habitat() -> None:
    store = FakeStore()
    tree = tree_tracking("deploy/Containerfile")
    session = opening(store, tree, owner=OWNER, lock=FakeLock(free=True))
    before = await until_marked(session)
    assert habitats(before) == []
    assert (await snapshot_of(session)).habitat is None

    events = await answered(session, take=True)

    assert habitats(events) == [EXPECTED]
    assert store.habitat_kept == CONFIGURED
    assert (await snapshot_of(session)).habitat == EXPECTED
    await session.close()


async def test_taking_the_repository_over_starts_keeping_the_copies() -> None:
    lock = FakeLock(free=True)
    session = opening(FakeStore(), FakeTree(), owner=OWNER, lock=lock, copies=FakeCopies())
    await until_marked(session)
    assert not copy_keeping_of(session).running

    await answered(session, take=True)

    assert copy_keeping_of(session).running
    await session.close()


async def test_declining_the_repository_neither_detects_nor_keeps_copies() -> None:
    store = FakeStore()
    tree = tree_tracking("deploy/Containerfile")
    lock = FakeLock(free=True)
    session = opening(store, tree, owner=OWNER, lock=lock, copies=FakeCopies())
    await until_marked(session)

    events = await answered(session, take=False)

    assert habitats(events) == []
    assert store.habitat_kept is None
    assert not copy_keeping_of(session).running
    await session.close()


async def test_an_owning_workspace_detects_its_habitat_once() -> None:
    tree = CountingTree()
    tree.tracked[tree.base] = ["deploy/Containerfile"]
    session = opening(FakeStore(), tree)
    await opened(session)

    start_owned_of(session)()
    await until_marked(session)

    assert tree.listings == 1
    await session.close()


class Published:
    """Records the events published."""

    def __init__(self) -> None:
        self.events: list[Event] = []

    async def __call__(self, event: Event) -> None:
        self.events.append(event)


def detecting(store: FakeStore | None, tree: FakeTree, traced: Traced) -> HabitatDetection:
    """The detection of the workspace ``w1``'s habitat from Orbit's table, in ``tree``, saved
    in ``store``, traced by ``traced``, publishing nothing kept."""
    return HabitatDetection(
        DetectionParts("w1", ORBITS, tree, store, Published(), traced.telemetry)
    )


async def test_a_detection_records_what_it_found_on_its_span() -> None:
    traced = Traced()
    detection = detecting(FakeStore(), tree_tracking("deploy/Containerfile"), traced)

    await detection.detect()

    [span] = traced.spans(SpanName.HABITAT_DETECTION)
    assert dict(span.attributes or {}) == {
        "orbit.workspace.id": "w1",
        "orbit.habitat.source": "configured",
        "orbit.habitat.state": "none",
        "orbit.habitat.changed": True,
    }


async def test_without_a_store_the_habitat_detected_is_held_unsaved() -> None:
    published = Published()
    tree = tree_tracking("deploy/Containerfile")
    detection = HabitatDetection(DetectionParts("w1", ORBITS, tree, None, published))

    await detection.detect()

    assert published.events == [detection.current]
    assert detection.current is not None


async def test_a_store_that_cant_be_read_leaves_no_habitat() -> None:
    class Unreadable(FakeStore):
        async def load_habitat(self) -> HabitatRecord | None:
            raise ReadFailed("database is locked")

    traced = Traced()
    detection = detecting(Unreadable(), tree_tracking("deploy/Containerfile"), traced)

    await detection.detect()

    assert detection.current is None
    [span] = traced.spans(SpanName.HABITAT_DETECTION)
    assert span.status.description == "The habitat couldn't be detected: database is locked"


async def test_a_record_that_cant_be_saved_leaves_the_stored_one_current() -> None:
    class Unwritable(FakeStore):
        async def save_habitat(self, record: HabitatRecord) -> None:
            raise StoreFailed("disk full")

    store = Unwritable()
    stored = replace(CONFIGURED, target="dev")
    store.habitat_kept = stored
    traced = Traced()
    detection = detecting(store, tree_tracking("deploy/Containerfile"), traced)

    await detection.detect()

    assert detection.current is not None
    assert detection.current.target == "dev"
    [span] = traced.spans(SpanName.HABITAT_DETECTION)
    assert span.status.description == "The habitat couldn't be detected: disk full"


async def test_the_inputs_read_are_the_tracked_files_the_habitat_selects_with_their_blob_ids() -> (
    None
):
    tree = FakeTree()
    tree.tracked["c1"] = ["deploy/Containerfile", "uv.lock", "src/a.py", "tools/x.sh", "s.sh"]
    tree.setup = Setup(command=("sh", "s.sh"), watch=("./s.sh", "missing.sh"))
    config = HabitatConfig(inputs=("tools/x.sh",))

    inputs = await read_habitat_inputs(tree, "c1", "deploy/Containerfile", config)

    assert inputs == {
        path: f"blob:c1:{path}"
        for path in ("deploy/Containerfile", "uv.lock", "tools/x.sh", "s.sh")
    }


async def test_inputs_git_cannot_list_fail() -> None:
    tree = FakeTree()
    tree.failures["read_blob_ids"] = TreeFailed("git ls-tree failed: bad revision")

    with pytest.raises(TreeFailed, match="bad revision"):
        await read_habitat_inputs(tree, "c1", "Dockerfile", None)
