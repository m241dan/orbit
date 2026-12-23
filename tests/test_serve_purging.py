"""A server purging the workspaces frontends remove with ``purge``, over the store and git
itself: their records go, other workspaces' stay, and a clone's directory goes only when it
holds nothing its remote doesn't."""

import asyncio
import os
from contextlib import ExitStack
from pathlib import Path

import pytest

from orbit.agent.application.connection import SessionConnection
from orbit.agent.application.ports import HabitatRuntime
from orbit.agent.application.workspace_source import WorkspaceUnavailable
from orbit.agent.domain.containers import RUNNER_LABEL, WORKSPACE_LABEL
from orbit.agent.domain.ownership import WorkspaceOwner
from orbit.agent.domain.purging import Purged, PurgeLosses
from orbit.agent.external import served_workspaces
from orbit.agent.external.git_checkouts import GitCheckouts
from orbit.agent.external.git_mirror import GitMirror
from orbit.agent.external.repository import orbit_dir
from orbit.agent.external.served_workspaces import ServedWorkspaces
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.agent.external.workspace_lock import WorkspaceLock
from orbit.agent.external.workspace_purge import purge_workspace
from orbit.cli.backend import build_habitat_runtime
from orbit.cli.served import _workspaces
from orbit.protocol import (
    BUSY,
    HABITAT_BUILDER,
    INTERNAL,
    INVALID,
    AddWorkspace,
    Catalog,
    CommandAccepted,
    Event,
    RemoveWorkspace,
    WorkspaceEntry,
)
from tests.agent_fakes import notice
from tests.connection_helpers import say, taken
from tests.git_repo import commit_file, git, init_repo
from tests.habitat_fakes import FAKE_RUNNER_ID, FakeBuildRuntime, FakeImage
from tests.plane_fakes import payloads, refused, welcomed
from tests.serving import FLAGS, NO_USER_CONFIG, serving, until
from tests.store_views import database, record


def served_entries(events: list[Event]) -> tuple[WorkspaceEntry, ...]:
    """The workspaces the last catalog in ``events`` lists."""
    catalog = [event for event in events if isinstance(event, Catalog)][-1]
    return catalog.workspaces


def served(events: list[Event]) -> dict[str, str]:
    """The id of each workspace the last catalog in ``events`` lists, by its path."""
    return {str(entry.path): entry.id for entry in served_entries(events)}


async def added(connection: SessionConnection, path: Path) -> dict[str, str]:
    """Add the workspace at ``path`` from ``connection``; the workspaces served then."""
    await say(connection, f"add {path.name}", AddWorkspace(path=str(path)))
    return served(payloads(taken(connection)))


async def saved(store: SqliteStore, workspace_id: str, seq: int) -> None:
    """Save a session, ``abc``, of the workspace ``workspace_id`` with an event, ``seq``."""
    await store.save(workspace_id, record())
    await store.append(workspace_id, "abc", [notice(seq, "abc", "hi")])


def entry_of(events: list[Event], path: Path) -> WorkspaceEntry:
    """The entry of the workspace at ``path`` in the last catalog in ``events``."""
    [entry] = [entry for entry in served_entries(events) if entry.path == str(path)]
    return entry


def counts(state: Path, workspace_id: str) -> tuple[int, int, int]:
    """How many sessions, events and registry rows the workspace ``workspace_id`` has."""
    with database(state) as connection:
        return tuple(
            connection.execute(query, (workspace_id,)).fetchone()[0]
            for query in (
                "SELECT count(*) FROM sessions WHERE workspace_id = ?",
                "SELECT count(*) FROM events WHERE workspace_id = ?",
                "SELECT count(*) FROM workspaces WHERE id = ?",
            )
        )


async def test_purging_a_workspace_deletes_its_records_and_keeps_its_directory(
    stack: ExitStack, store: SqliteStore, state: Path, tmp_path: Path
) -> None:
    first, second = init_repo(tmp_path / "a"), init_repo(tmp_path / "b")
    plane = serving(stack, store, tmp_path / "clones")
    connection = await welcomed(plane)
    await added(connection, first)
    ids = await added(connection, second)
    a, b = ids[str(first)], ids[str(second)]
    await saved(store, a, 1)
    await saved(store, b, 2)
    kept = counts(state, a)

    await say(connection, "purge", RemoveWorkspace(workspace=b, purge=True))
    outcome = payloads(taken(connection))[-1]
    purged = counts(state, b)
    await say(connection, "again", AddWorkspace(path=str(second)))
    entry = entry_of(payloads(taken(connection)), second)
    await plane.close()
    stack.close()

    assert outcome == CommandAccepted(command_id="purge")
    assert purged == (0, 0, 0) and counts(state, a) == kept == (1, 1, 1)
    assert entry.id != b
    assert "abc" not in [session.id for session in entry.sessions]
    assert second.is_dir()
    assert not (state / "locks" / b).exists()


def uploaded(root: Path) -> Path:
    """The uploads directory of the workspace at ``root``, holding two uploads, beside its
    ``.orbit/config.toml``."""
    uploads = root / ".orbit" / "uploads"
    uploads.mkdir(parents=True)
    (uploads / "2026-12-10-spec.md").write_text("spec")
    (uploads / "2026-12-10-notes.md").write_text("notes")
    (root / ".orbit" / "config.toml").write_text("")
    return uploads


async def test_removing_a_workspace_without_purge_keeps_its_uploads(
    stack: ExitStack, store: SqliteStore, tmp_path: Path
) -> None:
    project = init_repo(tmp_path / "a")
    uploads = uploaded(project)
    plane = serving(stack, store, tmp_path / "clones")
    connection = await welcomed(plane)
    ids = await added(connection, project)

    await say(connection, "remove", RemoveWorkspace(workspace=ids[str(project)]))
    outcome = payloads(taken(connection))[-1]
    await plane.close()
    stack.close()

    assert outcome == CommandAccepted(command_id="remove")
    assert sorted(each.name for each in uploads.iterdir()) == [
        "2026-12-10-notes.md",
        "2026-12-10-spec.md",
    ]


async def test_purging_a_workspace_deletes_its_uploads_keeping_its_orbit_config(
    stack: ExitStack, store: SqliteStore, tmp_path: Path
) -> None:
    project = init_repo(tmp_path / "a")
    uploads = uploaded(project)
    plane = serving(stack, store, tmp_path / "clones")
    connection = await welcomed(plane)
    ids = await added(connection, project)

    await say(connection, "purge", RemoveWorkspace(workspace=ids[str(project)], purge=True))
    outcome = payloads(taken(connection))[-1]
    await plane.close()
    stack.close()

    assert outcome == CommandAccepted(command_id="purge")
    assert not uploads.exists()
    assert (project / ".orbit" / "config.toml").is_file()


NO_BUILDER = f"[roles.{HABITAT_BUILDER}]\nenabled = false\n"
"""A project config disabling the habitat builder, whose task a repository without a proven
habitat would otherwise start as it's added, keeping the workspace busy."""


def bare_without_a_builder(tmp_path: Path) -> Path:
    """A bare repository ``proj.git`` in ``tmp_path`` with one commit, of ``a.txt`` and a project
    config of :data:`NO_BUILDER`."""
    source = init_repo(tmp_path / "source")
    (source / ".orbit").mkdir()
    (source / ".orbit" / "config.toml").write_text(NO_BUILDER)
    git(source, "add", ".orbit/config.toml")
    commit_file(source, "a.txt", "one\n", "start")
    bare = tmp_path / "proj.git"
    git(tmp_path, "clone", "-q", "--bare", str(source), str(bare))
    return bare


async def test_a_clone_is_purged_only_once_its_commits_are_pushed(
    stack: ExitStack, store: SqliteStore, tmp_path: Path
) -> None:
    clones = tmp_path / "clones"
    plane = serving(stack, store, clones)
    connection = await welcomed(plane)
    await say(connection, "add", AddWorkspace(url=bare_without_a_builder(tmp_path).as_uri()))
    clone_id = served(await asyncio.wait_for(until(connection, Catalog), 30))[str(clones / "proj")]
    git(clones / "proj", "config", "user.name", "Test")
    git(clones / "proj", "config", "user.email", "test@example.com")
    commit_file(clones / "proj", "b.txt", "new\n", "more")
    purge = RemoveWorkspace(workspace=clone_id, purge=True)

    await say(connection, "refused", purge)
    refusal = payloads(taken(connection))
    kept = (clones / "proj").is_dir()
    git(clones / "proj", "push", "-q", "origin", "main")
    await say(connection, "purged", purge)
    outcome = payloads(taken(connection))[-1]
    await plane.close()
    stack.close()

    message = (
        f"Can't purge {clones / 'proj'}: deleting its clone would lose 1 commit on main not on its"
        " remote."
    )
    assert refusal == [refused("refused", INVALID, message)] and kept
    assert outcome == CommandAccepted(command_id="purged")
    assert not (clones / "proj").exists()


async def test_a_workspaces_mirror_and_checkouts_are_purged_once_its_checkout_is_clean(
    stack: ExitStack,
    store: SqliteStore,
    state: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{name}_NAME", "Orbit")
        monkeypatch.setenv(f"GIT_{name}_EMAIL", "orbit@example.com")
    project = init_repo(tmp_path / "proj")
    (project / ".orbit").mkdir()
    (project / ".orbit" / "config.toml").write_text(NO_BUILDER)
    git(project, "add", ".orbit/config.toml")
    commit_file(project, "a.txt", "one\n", "start")
    plane = serving(stack, store, tmp_path / "clones")
    connection = await welcomed(plane)
    workspace_id = (await added(connection, project))[str(project)]
    checkouts = GitCheckouts(state, lambda key: GitMirror(state, key, str(project)))
    checkout = Path(await checkouts.make(workspace_id, "main", "coder", branch="orbit/coder"))
    (checkout / "a.txt").write_text("changed\n")
    purge = RemoveWorkspace(workspace=workspace_id, purge=True)

    await say(connection, "refused", purge)
    refusal = payloads(taken(connection))
    kept = checkout.is_dir()
    git(checkout, "checkout", "-q", "--", "a.txt")
    await say(connection, "purged", purge)
    outcome = payloads(taken(connection))[-1]
    await plane.close()
    stack.close()

    message = (
        f"Can't purge {project}: deleting its checkouts would lose uncommitted changes to 1 file"
        " in the coder's checkout."
    )
    assert refusal == [refused("refused", INVALID, message)] and kept
    assert outcome == CommandAccepted(command_id="purged")
    assert not (state / "checkouts" / workspace_id).exists()
    assert not (state / "mirrors" / f"{workspace_id}.git").exists()
    assert (project / "a.txt").read_text() == "one\n"


async def test_another_orbit_cant_take_a_workspace_lock_while_its_purge_runs(
    stack: ExitStack,
    store: SqliteStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = init_repo(tmp_path / "a")
    owners: list[WorkspaceOwner | None] = []

    async def purging(
        store: SqliteStore, workspace_id: str, runtime: HabitatRuntime | None
    ) -> Purged:
        lock = WorkspaceLock(orbit_dir(str(root)))
        owners.append(lock.take())
        lock.close()
        return await purge_workspace(store, workspace_id, runtime)

    monkeypatch.setattr(served_workspaces, "purge_workspace", purging)
    plane = serving(stack, store, tmp_path / "clones")
    connection = await welcomed(plane)
    workspace_id = (await added(connection, root))[str(root)]

    await say(connection, "purge", RemoveWorkspace(workspace=workspace_id, purge=True))
    outcome = payloads(taken(connection))[-1]
    after = WorkspaceLock(orbit_dir(str(root)))
    free = after.take()
    after.close()
    await plane.close()
    stack.close()

    assert outcome == CommandAccepted(command_id="purge")
    assert len(owners) == 1 and owners[0] is not None
    assert free is None


async def test_a_workspace_served_while_a_local_orbit_holds_its_lock_isnt_purged(
    stack: ExitStack, store: SqliteStore, state: Path, tmp_path: Path
) -> None:
    root = init_repo(tmp_path / "a")
    local = WorkspaceLock(orbit_dir(str(root)))
    stack.callback(local.close)
    assert local.take() is None
    plane = serving(stack, store, tmp_path / "clones")
    connection = await welcomed(plane)
    workspace_id = (await added(connection, root))[str(root)]
    await saved(store, workspace_id, 1)

    await say(connection, "purge", RemoveWorkspace(workspace=workspace_id, purge=True))
    outcome = payloads(taken(connection))
    left = counts(state, workspace_id)
    still = [host.workspace_id for host in plane.hosts]
    await plane.close()
    stack.close()

    message = f"Can't purge {root}: an orbit-tui chat, pid {os.getpid()} owns its repository."
    assert outcome == [refused("purge", BUSY, message)]
    assert left == (1, 1, 1) and still == [workspace_id]


def source(stack: ExitStack, store: SqliteStore, tmp_path: Path) -> ServedWorkspaces:
    """The workspaces a server serves from ``store``, cloning into ``clones`` in ``tmp_path``."""
    runtime = build_habitat_runtime(NO_USER_CONFIG.habitats)
    return _workspaces(stack, FLAGS, store, NO_USER_CONFIG, runtime, tmp_path / "clones")


async def test_a_workspace_not_registered_would_lose_nothing_and_is_refused_purging(
    stack: ExitStack, store: SqliteStore, tmp_path: Path
) -> None:
    workspaces = source(stack, store, tmp_path)

    assert await workspaces.losses("nope") == PurgeLosses()
    with pytest.raises(WorkspaceUnavailable) as refusal:
        await workspaces.purge("nope")
    assert (refusal.value.code, str(refusal.value)) == (INVALID, "No workspace nope is registered.")


async def test_a_store_that_fails_leaves_losses_and_purging_unavailable_as_internal(
    stack: ExitStack, store: SqliteStore, tmp_path: Path
) -> None:
    workspaces = source(stack, store, tmp_path)
    await store.close()

    for attempt in (workspaces.losses("w"), workspaces.purge("w")):
        with pytest.raises(WorkspaceUnavailable) as failure:
            await attempt
        assert failure.value.code == INTERNAL


def habitat_runtime(monkeypatch: pytest.MonkeyPatch) -> FakeBuildRuntime:
    """The habitat runtime a server built next is given, as if the user config enabled
    habitats."""
    runtime = FakeBuildRuntime()
    monkeypatch.setattr("orbit.cli.backend.RunnerClient", lambda socket: runtime)
    return runtime


def imaged(runtime: FakeBuildRuntime, workspace_id: str) -> None:
    """Have ``runtime`` hold two images of the workspace ``workspace_id``: ``slice``, and
    ``busy``, which a container uses."""
    labels = {RUNNER_LABEL: FAKE_RUNNER_ID, WORKSPACE_LABEL: workspace_id}
    runtime.images["slice"] = FakeImage(labels)
    runtime.images["busy"] = FakeImage(labels, in_use=True)


async def test_purging_a_workspace_with_habitats_on_removes_its_images_and_network(
    stack: ExitStack, store: SqliteStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime = habitat_runtime(monkeypatch)
    project = init_repo(tmp_path / "a")
    plane = serving(stack, store, tmp_path / "clones")
    connection = await welcomed(plane)
    workspace_id = (await added(connection, project))[str(project)]
    imaged(runtime, workspace_id)

    await say(connection, "purge", RemoveWorkspace(workspace=workspace_id, purge=True))
    outcome = payloads(taken(connection))[-1]
    await plane.close()
    stack.close()

    assert outcome == CommandAccepted(command_id="purge")
    assert set(runtime.images) == {"busy"}
    assert runtime.removed_networks == [workspace_id]


async def test_removing_a_workspace_without_purge_keeps_its_images_and_network(
    stack: ExitStack, store: SqliteStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime = habitat_runtime(monkeypatch)
    project = init_repo(tmp_path / "a")
    plane = serving(stack, store, tmp_path / "clones")
    connection = await welcomed(plane)
    workspace_id = (await added(connection, project))[str(project)]
    imaged(runtime, workspace_id)

    await say(connection, "remove", RemoveWorkspace(workspace=workspace_id))
    outcome = payloads(taken(connection))[-1]
    await plane.close()
    stack.close()

    assert outcome == CommandAccepted(command_id="remove")
    assert set(runtime.images) == {"slice", "busy"}
    assert runtime.removed_networks == []
