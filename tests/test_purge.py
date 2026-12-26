from collections.abc import AsyncIterator, Collection
from contextlib import asynccontextmanager

import pytest

from orbit.agent.application.purge import erase, purge
from orbit.agent.domain.purging import Purged, PurgeLosses, PurgeRefused
from orbit.agent.domain.workspaces import RegisteredWorkspace
from orbit.protocol import BUSY, INVALID
from orbit.tracing import SpanEventName
from tests.habitat_fakes import FakeBuildRuntime
from tests.telemetry_helpers import Traced

PROJECT = RegisteredWorkspace("w", "/src/proj", served=False, managed=False)
CLONE = RegisteredWorkspace("w", "/clones/proj", served=False, managed=True)


class StepRuntime(FakeBuildRuntime):
    """Fails to remove images as ``remove_failure`` says, noting each removal in ``steps``."""

    def __init__(self, steps: list[str], remove_failure: str | None = None) -> None:
        super().__init__(remove_failure=remove_failure)
        self.steps = steps

    async def remove_images(self, workspace_id: str, keep: Collection[str]) -> frozenset[str]:
        self.steps.append(f"images {workspace_id} keeping {sorted(keep)}")
        return await super().remove_images(workspace_id, keep)

    async def remove_network(self, workspace_id: str) -> None:
        self.steps.append(f"network {workspace_id}")
        await super().remove_network(workspace_id)


class FakePurging:
    """Each scripted failure (``holder``, ``lost``, ``clone_fails``, ``uploads_fail``,
    ``conversations_fail``) is met as it says, and each step is noted in ``steps``, in order."""

    def __init__(self, workspace: RegisteredWorkspace | None = PROJECT) -> None:
        self.workspace = workspace
        self.runtime: StepRuntime | None = None
        self.holder: str | None = None
        self.lost = PurgeLosses()
        self.clone_fails: str | None = None
        self.uploads_fail: str | None = None
        self.conversations_fail: str | None = None
        self.steps: list[str] = []

    async def find(self, key: str) -> RegisteredWorkspace | None:
        self.steps.append(f"find {key}")
        found = self.workspace
        return found if found is not None and key in (found.id, found.path) else None

    @asynccontextmanager
    async def held(self, workspace: RegisteredWorkspace) -> AsyncIterator[str | None]:
        self.steps.append("hold")
        try:
            yield self.holder
        finally:
            self.steps.append("let go")

    async def losses(self, workspace: RegisteredWorkspace) -> PurgeLosses:
        self.steps.append("losses")
        return self.lost

    async def stop(self, workspace: RegisteredWorkspace) -> None:
        self.steps.append("stop")

    async def delete(self, workspace: RegisteredWorkspace) -> Purged:
        return await erase(self, workspace, self.runtime)

    async def remove_fallback_files(self, workspace: RegisteredWorkspace) -> int:
        self.steps.append("fallback files")
        return 2

    async def remove_session_locks(self, workspace_id: str) -> None:
        self.steps.append("session locks")

    async def remove_uploads(self, path: str) -> int:
        self.steps.append(f"uploads {path}")
        if self.uploads_fail is not None:
            raise OSError(self.uploads_fail)
        return 4

    async def remove_clone(self, path: str) -> None:
        self.steps.append(f"clone {path}")
        if self.clone_fails is not None:
            raise OSError(self.clone_fails)

    async def remove_checkouts(self, workspace_id: str) -> None:
        self.steps.append(f"checkouts {workspace_id}")

    async def remove_conversations(self, workspace_id: str) -> None:
        self.steps.append(f"conversations {workspace_id}")
        if self.conversations_fail is not None:
            raise OSError(self.conversations_fail)

    async def remove_mirror(self, workspace_id: str) -> None:
        self.steps.append(f"mirror {workspace_id}")

    async def remove_records(self, workspace_id: str) -> int:
        self.steps.append("records")
        return 3


async def test_a_workspace_is_stopped_then_its_files_then_its_records_deleted_while_held() -> None:
    purging = FakePurging()

    purged = await purge(purging, "/src/proj")

    assert purged == Purged(PROJECT, sessions=3, fallback_files=2, uploads=4, clone=None)
    assert purging.steps == [
        "find /src/proj",
        "hold",
        "losses",
        "stop",
        "fallback files",
        "session locks",
        "uploads /src/proj",
        "checkouts w",
        "conversations w",
        "mirror w",
        "records",
        "let go",
    ]


async def test_a_managed_clone_has_its_directory_deleted_before_its_records() -> None:
    purging = FakePurging(CLONE)

    purged = await purge(purging, "w")

    assert purged.clone == "/clones/proj"
    assert purging.steps[4:11] == [
        "fallback files",
        "session locks",
        "uploads /clones/proj",
        "clone /clones/proj",
        "checkouts w",
        "conversations w",
        "mirror w",
    ]
    assert purging.steps[11:] == ["records", "let go"]


async def test_the_loss_check_runs_once_per_purge() -> None:
    purging = FakePurging(CLONE)

    await purge(purging, "w")

    assert purging.steps.count("losses") == 1


async def test_a_workspace_not_registered_is_refused_as_invalid_touching_nothing() -> None:
    purging = FakePurging(None)

    with pytest.raises(PurgeRefused) as refusal:
        await purge(purging, "/src/nope")

    assert (refusal.value.code, str(refusal.value)) == (
        INVALID,
        "No workspace is registered at /src/nope.",
    )
    assert purging.steps == ["find /src/nope"]


async def test_a_workspace_another_orbit_holds_is_refused_as_busy_before_its_losses() -> None:
    purging = FakePurging()
    purging.holder = "Can't forget /src/proj: an orbit-tui chat, pid 42 holds its lock."

    with pytest.raises(PurgeRefused) as refusal:
        await purge(purging, "w")

    assert (refusal.value.code, str(refusal.value)) == (BUSY, purging.holder)
    assert purging.steps == ["find w", "hold", "let go"]


async def test_a_clone_whose_work_would_be_lost_is_refused_as_invalid_before_it_stops() -> None:
    purging = FakePurging(CLONE)
    purging.lost = PurgeLosses(clone=("1 stash",))

    with pytest.raises(PurgeRefused) as refusal:
        await purge(purging, "w")

    assert (refusal.value.code, str(refusal.value)) == (
        INVALID,
        "Can't purge /clones/proj: deleting its clone would lose 1 stash.",
    )
    assert purging.steps == ["find w", "hold", "losses", "let go"]


async def test_a_clone_that_cant_be_deleted_keeps_its_records_so_purging_again_works() -> None:
    purging = FakePurging(CLONE)
    purging.clone_fails = "Permission denied"

    with pytest.raises(OSError, match="Permission denied"):
        await purge(purging, "w")
    assert "records" not in purging.steps

    purging.clone_fails = None
    purged = await purge(purging, "w")
    assert purged.clone == "/clones/proj" and purging.steps[-2:] == ["records", "let go"]


async def test_uploads_that_cant_be_deleted_keep_its_records_so_purging_again_works() -> None:
    purging = FakePurging()
    purging.uploads_fail = "Permission denied"

    with pytest.raises(OSError, match="Permission denied"):
        await purge(purging, "w")
    assert "records" not in purging.steps

    purging.uploads_fail = None
    purged = await purge(purging, "w")
    assert purged.uploads == 4 and purging.steps[-2:] == ["records", "let go"]


async def test_conversations_that_cant_be_deleted_keep_its_records_so_purging_again_works() -> None:
    purging = FakePurging()
    purging.conversations_fail = "Permission denied"

    with pytest.raises(OSError, match="Permission denied"):
        await purge(purging, "w")
    assert "records" not in purging.steps

    purging.conversations_fail = None
    await purge(purging, "w")
    assert purging.steps[-2:] == ["records", "let go"]


async def test_a_purge_with_habitats_on_removes_its_images_and_network_after_its_records() -> None:
    purging = FakePurging()
    purging.runtime = StepRuntime(purging.steps)

    await purge(purging, "w")

    assert purging.steps[-4:] == ["records", "images w keeping []", "network w", "let go"]
    assert purging.runtime.removed_networks == ["w"]


async def test_a_refused_purge_removes_no_images_and_no_network() -> None:
    purging = FakePurging(CLONE)
    purging.runtime = StepRuntime(purging.steps)
    purging.lost = PurgeLosses(clone=("1 stash",))

    with pytest.raises(PurgeRefused):
        await purge(purging, "w")

    assert not [step for step in purging.steps if step.startswith(("images", "network"))]


async def test_images_that_cant_be_removed_leave_the_purge_standing_and_are_traced() -> None:
    traced = Traced()
    purging = FakePurging()
    purging.runtime = StepRuntime(purging.steps, remove_failure="runner: no such socket")

    with traced.telemetry.span("orbit.purge"):
        purged = await purge(purging, "w")

    assert purged == Purged(PROJECT, sessions=3, fallback_files=2, uploads=4, clone=None)
    [span] = traced.spans("orbit.purge")
    assert [
        (event.attributes or {}).get("error")
        for event in span.events
        if event.name == SpanEventName.HABITAT_CLEANUP_FAILED
    ] == ["runner: no such socket"]


async def test_a_network_that_cant_be_removed_leaves_the_purge_standing_and_is_traced() -> None:
    traced = Traced()
    purging = FakePurging()
    purging.runtime = StepRuntime(purging.steps)
    purging.runtime.network_failure = "runner: no such socket"

    with traced.telemetry.span("orbit.purge"):
        purged = await purge(purging, "w")

    assert purged == Purged(PROJECT, sessions=3, fallback_files=2, uploads=4, clone=None)
    assert purging.steps[-4:] == ["records", "images w keeping []", "network w", "let go"]
    [span] = traced.spans("orbit.purge")
    assert [
        (event.attributes or {}).get("error")
        for event in span.events
        if event.name == SpanEventName.HABITAT_CLEANUP_FAILED
    ] == ["runner: no such socket"]


async def test_images_that_cant_be_removed_still_leave_the_network_removed() -> None:
    purging = FakePurging()
    purging.runtime = StepRuntime(purging.steps, remove_failure="runner: no such socket")

    await purge(purging, "w")

    assert purging.runtime.removed_networks == ["w"]
