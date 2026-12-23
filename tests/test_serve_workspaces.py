"""The workspaces ``orbit serve`` serves as frontends add and remove them: each found or
registered in the store, flagged served and locked while it's served."""

import asyncio
import re
import shutil
import subprocess
import threading
from collections.abc import Callable, Mapping
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path

import pytest
import typer

from orbit.agent.application.browsing import Browsing
from orbit.agent.application.control_plane import ControlPlane
from orbit.agent.application.recovery import RecoveryFailed
from orbit.agent.application.workspace_host import HostParts, WorkspaceHost
from orbit.agent.application.workspace_source import NotARepository, WorkspaceUnavailable
from orbit.agent.domain.config import OrbitConfig
from orbit.agent.domain.containers import ContainerSpec, label_run, name_orbit
from orbit.agent.domain.habitat_settings import ImageSettings
from orbit.agent.domain.memory import convert_megabytes
from orbit.agent.domain.prerequisites import GIT_MISSING_HINT
from orbit.agent.domain.registries_conf import build_registry_plan
from orbit.agent.domain.roles import Role
from orbit.agent.domain.storage import StorageSettings
from orbit.agent.domain.workspaces import PathKind, word_no_work_tree
from orbit.agent.external import served_workspaces
from orbit.agent.external.config_file import read_config
from orbit.agent.external.directory_lister import DirectoryLister
from orbit.agent.external.repository import RepositoryUnreadable, orbit_dir
from orbit.agent.external.served_workspaces import ServedWorkspaces
from orbit.agent.external.session_import import ImportBlocked
from orbit.agent.external.sqlite_schema import StoreError
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.agent.external.workspace_lock import WorkspaceLock
from orbit.agent.external.workspace_registry import WorkspaceRegistry
from orbit.cli import backend, served
from orbit.cli.backend import Backend, Directories, UserConfig, name_chat, open_backend
from orbit.cli.served import _added, _workspaces
from orbit.protocol import INTERNAL, INVALID, PLANNER
from tests.agent_fakes import logged_with_traceback
from tests.git_repo import init_repo
from tests.habitat_fakes import FakeBuildRuntime, is_gating
from tests.waiting import eventually

FLAGS = Backend(None, None, None, False, False, new=False, name=None)
CLONES = Path("/nonexistent/clones")
"""A clone directory for serving that clones nothing."""
NO_USER_CONFIG = Path("/nonexistent/config")
"""A config directory for serving without a user config."""


def workspaces(
    stack: ExitStack,
    store: SqliteStore,
    flags: Backend = FLAGS,
    config_dir: Path = NO_USER_CONFIG,
) -> ServedWorkspaces:
    user = UserConfig(config_dir, StorageSettings())
    runtime = backend.build_habitat_runtime(user.habitats)
    return _workspaces(stack, flags, store, user, runtime, store.state_dir / "workspaces")


def directory(tmp_path: Path, name: str = "plain") -> Path:
    """A new directory ``name`` in ``tmp_path``, outside git."""
    path = tmp_path / name
    path.mkdir()
    return path


def repository(tmp_path: Path, name: str = "repo") -> Path:
    """A new git repository ``name`` in ``tmp_path``, as every workspace served is."""
    return init_repo(tmp_path / name)


def free(root: Path) -> bool:
    """Whether no orbit holds the workspace lock on the repository at ``root``."""
    lock = WorkspaceLock(orbit_dir(str(root)))
    owner = lock.take()
    lock.close()
    return owner is None


async def test_a_directory_a_file_and_nothing_are_told_apart(
    stack: ExitStack, store: SqliteStore, tmp_path: Path
) -> None:
    source = workspaces(stack, store)
    (tmp_path / "notes.txt").write_text("")

    assert await source.kind(str(directory(tmp_path))) == PathKind.DIRECTORY
    assert await source.kind(str(tmp_path / "notes.txt")) == PathKind.FILE
    assert await source.kind(str(tmp_path / "gone")) == PathKind.MISSING


async def test_a_directory_inside_a_repository_stands_for_its_top_level(
    stack: ExitStack, store: SqliteStore, tmp_path: Path
) -> None:
    root = repository(tmp_path)
    (root / "docs").mkdir()
    source = workspaces(stack, store)

    assert await source.top_level(str(root / "docs")) == str(root.resolve())
    assert await source.top_level(str(tmp_path)) == str(tmp_path.resolve())


async def test_the_facts_of_a_batch_path_tell_a_repository_from_a_plain_directory(
    stack: ExitStack, store: SqliteStore, tmp_path: Path
) -> None:
    root = repository(tmp_path)
    plain = directory(tmp_path)
    source = workspaces(stack, store)

    tracked = await source.read_path_facts(str(root))
    other = await source.read_path_facts(str(plain))

    assert (tracked.kind, tracked.resolved) == ("repository", str(root.resolve()))
    assert (other.kind, other.resolved) == ("not_repository", str(plain.resolve()))


async def test_opening_a_workspace_flags_it_served_and_locks_it_until_closed(
    stack: ExitStack, store: SqliteStore, tmp_path: Path
) -> None:
    root = repository(tmp_path)
    source = workspaces(stack, store)
    source.url = "ws://127.0.0.1:7433/"

    host = await source.open(str(root))
    registry = WorkspaceRegistry(store)
    served = await registry.served()
    owner = WorkspaceLock(orbit_dir(str(root))).owner()
    await host.close()
    await source.set_served(host.workspace_id, False)
    await source.close(host.workspace_id)

    assert served == [(host.workspace_id, str(root))]
    assert owner.url == "ws://127.0.0.1:7433/" and not host.read_only
    assert await registry.served() == [] and free(root)
    assert source.locks == ()


async def test_the_latest_added_is_the_workspace_opened_last_even_when_reopened(
    stack: ExitStack, store: SqliteStore, tmp_path: Path
) -> None:
    first, second = repository(tmp_path, "a"), repository(tmp_path, "b")
    source = workspaces(stack, store)

    before = await source.latest_added()
    host = await source.open(str(first))
    await (await source.open(str(second))).close()
    latest = await source.latest_added()
    await host.close()
    await source.set_served(host.workspace_id, False)
    await source.close(host.workspace_id)
    await (await source.open(str(first))).close()

    assert (before, latest) == (None, str(second))
    assert await source.latest_added() == str(first)


async def test_restoring_a_workspace_served_keeps_the_latest_added(
    stack: ExitStack, store: SqliteStore, tmp_path: Path
) -> None:
    first, second = repository(tmp_path, "a"), repository(tmp_path, "b")
    source = workspaces(stack, store)
    host = await source.open(str(first))
    await host.close()
    await (await source.open(str(second))).close()

    await source.set_served(host.workspace_id, False)
    await source.restore_served(host.workspace_id)
    served = await WorkspaceRegistry(store).served()

    assert await source.latest_added() == str(second)
    assert sorted(path for _, path in served) == [str(first), str(second)]


async def test_a_store_failing_to_find_the_latest_added_is_unavailable(
    stack: ExitStack, store: SqliteStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fails(self: WorkspaceRegistry) -> str | None:
        raise StoreError("The store failed.")

    monkeypatch.setattr(WorkspaceRegistry, "latest_added", fails)

    with pytest.raises(WorkspaceUnavailable, match="The store failed") as unavailable:
        await workspaces(stack, store).latest_added()
    assert unavailable.value.code == INTERNAL


async def test_a_workspace_another_orbit_owns_opens_read_only(
    stack: ExitStack, store: SqliteStore, tmp_path: Path
) -> None:
    root = repository(tmp_path)
    other = WorkspaceLock(orbit_dir(str(root)))
    other.take()
    source = workspaces(stack, store)

    host = await source.open(str(root))
    await host.close()
    other.close()

    assert host.read_only


async def test_the_locks_still_held_are_let_go_as_the_stack_closes(
    stack: ExitStack, store: SqliteStore, tmp_path: Path
) -> None:
    root = repository(tmp_path)
    source = workspaces(stack, store)
    host = await source.open(str(root))
    await host.close()
    held = not free(root)

    stack.close()

    assert held and free(root)


class CountedLock(WorkspaceLock):
    """A workspace lock that counts how often it's let go."""

    closes = 0

    def close(self) -> None:
        CountedLock.closes += 1
        super().close()


async def test_a_lock_closed_with_its_workspace_isnt_let_go_again_as_the_stack_closes(
    stack: ExitStack, store: SqliteStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(served_workspaces, "WorkspaceLock", CountedLock)
    monkeypatch.setattr(CountedLock, "closes", 0)
    root = repository(tmp_path)
    source = workspaces(stack, store)
    for _ in range(3):
        host = await source.open(str(root))
        await host.close()
        await source.close(host.workspace_id)

    stack.close()

    assert CountedLock.closes == 3


def user_config(tmp_path: Path, text: str) -> Path:
    """A config directory in ``tmp_path`` whose user config reads ``text``."""
    config_dir = directory(tmp_path, "config")
    (config_dir / "config.toml").write_text(text)
    return config_dir


async def roles_of(source: ServedWorkspaces, root: Path) -> Mapping[str, Role]:
    """The roles of the host ``source`` opens for the workspace at ``root``."""
    host = await source.open(str(root))
    await host.close()
    assert host.agents is not None
    return host.agents.roles


async def test_a_workspace_takes_the_role_fields_the_user_config_sets(
    stack: ExitStack, store: SqliteStore, tmp_path: Path
) -> None:
    root = repository(tmp_path)
    (root / ".orbit").mkdir()
    (root / ".orbit" / "config.toml").write_text('[roles.coder]\nmodel = "sonnet"\n')
    config_dir = user_config(tmp_path, '[roles]\nmodel = "haiku"\n')

    roles = await roles_of(workspaces(stack, store, config_dir=config_dir), root)

    assert (roles["coder"].model, roles["drift-reviewer"].model) == ("sonnet", "haiku")


async def test_an_invalid_user_config_makes_a_workspace_unavailable_naming_it(
    stack: ExitStack, store: SqliteStore, tmp_path: Path
) -> None:
    root = repository(tmp_path)
    config_dir = user_config(tmp_path, "[roles.coder]\nverify = false\n")
    problem = f"{config_dir / 'config.toml'}: roles.coder.verify: belongs in the project's"

    with pytest.raises(WorkspaceUnavailable) as refused:
        await workspaces(stack, store, config_dir=config_dir).open(str(root))
    assert str(refused.value).startswith(f"Invalid orbit configuration: {problem}")
    assert refused.value.code == INVALID and free(root)


async def test_an_invalid_configuration_is_unavailable_saying_why(
    stack: ExitStack, store: SqliteStore, tmp_path: Path
) -> None:
    root = repository(tmp_path)
    (root / ".orbit").mkdir()
    (root / ".orbit" / "config.toml").write_text("roles = 1\n")

    with pytest.raises(WorkspaceUnavailable, match=r"^Invalid orbit configuration: ") as refused:
        await workspaces(stack, store).open(str(root))
    assert refused.value.code == INVALID and free(root)


async def test_a_repository_git_has_no_identity_for_is_unavailable_with_a_worktree(
    stack: ExitStack, store: SqliteStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repository(tmp_path)
    monkeypatch.setattr(served_workspaces, "has_git_identity", lambda path: False)
    flags = Backend(None, None, None, False, False, new=False, name=None)

    with pytest.raises(
        WorkspaceUnavailable, match=f"^{re.escape(f'Git has no identity for commits in {root}')}"
    ) as refused:
        await workspaces(stack, store, flags).open(str(root))
    assert refused.value.code == INVALID and free(root)


async def test_a_slow_identity_check_leaves_the_event_loop_running(
    stack: ExitStack, store: SqliteStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repository(tmp_path)
    checking, gate = threading.Event(), threading.Event()

    def waits(path: str) -> bool:
        checking.set()
        assert gate.wait(10)
        return False

    monkeypatch.setattr(served_workspaces, "has_git_identity", waits)
    flags = Backend(None, None, None, False, False, new=False, name=None)
    opening = asyncio.create_task(workspaces(stack, store, flags).open(str(root)))
    await eventually(checking.is_set)
    gate.set()

    with pytest.raises(WorkspaceUnavailable, match=r"^Git has no identity"):
        await opening


async def test_a_lock_that_cant_be_made_is_unavailable_naming_it(
    stack: ExitStack, store: SqliteStore, tmp_path: Path
) -> None:
    root = repository(tmp_path)
    (root / ".git" / "orbit").write_text("")

    with pytest.raises(
        WorkspaceUnavailable, match=r"^Couldn't lock the repository with "
    ) as refused:
        await workspaces(stack, store).open(str(root))
    assert refused.value.code == INTERNAL


async def test_a_repository_git_cant_read_is_unavailable_taking_no_lock_in_it(
    stack: ExitStack, store: SqliteStore, tmp_path: Path
) -> None:
    root = directory(tmp_path)
    (root / ".git").write_text(f"gitdir: {tmp_path / 'nowhere'}\n")

    with pytest.raises(WorkspaceUnavailable, match=r"not a git repository") as refused:
        await workspaces(stack, store).open(str(root))
    assert refused.value.code == INTERNAL
    assert not (root / ".orbit").exists()


async def test_a_directory_outside_git_is_unavailable_saying_so_with_nothing_left_in_it(
    stack: ExitStack, store: SqliteStore, tmp_path: Path
) -> None:
    root = directory(tmp_path)

    with pytest.raises(NotARepository) as refused:
        await workspaces(stack, store).open(str(root))
    assert str(refused.value) == (
        f"{root} isn't a git repository, and Orbit runs agents only in git repositories; run git"
        " init there."
    )
    assert refused.value.code == INVALID
    assert list(root.iterdir()) == []
    assert await WorkspaceRegistry(store).served() == []


async def test_a_git_directory_is_unavailable_as_it_has_no_work_tree(
    stack: ExitStack, store: SqliteStore, tmp_path: Path
) -> None:
    root = repository(tmp_path) / ".git"

    with pytest.raises(WorkspaceUnavailable) as refused:
        await workspaces(stack, store).open(str(root))
    assert str(refused.value) == word_no_work_tree(str(root))
    assert refused.value.code == INVALID


async def test_a_directory_with_no_git_on_path_is_unavailable_as_git_cant_say_what_it_is(
    stack: ExitStack,
    store: SqliteStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = directory(tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path / "no-bin"))

    with pytest.raises(WorkspaceUnavailable) as refused:
        await workspaces(stack, store).open(str(root))
    assert str(refused.value) == (
        f"Can't tell whether {root} is a git repository: Could not start 'git': no such program."
        f" {GIT_MISSING_HINT}"
    )
    assert not isinstance(refused.value, NotARepository)
    assert refused.value.code == INTERNAL
    assert list(root.iterdir()) == []


async def test_a_repository_with_no_git_on_path_is_unavailable_hinting_at_installing_it(
    stack: ExitStack,
    store: SqliteStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = directory(tmp_path)
    (root / ".git").mkdir()
    monkeypatch.setenv("PATH", str(tmp_path / "no-bin"))

    with pytest.raises(WorkspaceUnavailable) as refused:
        await workspaces(stack, store).open(str(root))
    assert str(refused.value).endswith(f"no such program. {GIT_MISSING_HINT}")
    assert refused.value.code == INTERNAL


async def test_a_store_that_fails_is_unavailable_and_lets_the_lock_go(
    stack: ExitStack, tmp_path: Path
) -> None:
    root = repository(tmp_path)
    store = await SqliteStore.open(tmp_path / "state")
    await store.close()

    with pytest.raises(WorkspaceUnavailable) as refused:
        await workspaces(stack, store).open(str(root))
    assert refused.value.code == INTERNAL and free(root)


@pytest.mark.parametrize(
    "failure",
    [
        StoreError("The store failed."),
        RecoveryFailed("/parked.jsonl", "it's unreadable"),
        RepositoryUnreadable("Git can't find the repository /repo is in."),
    ],
)
async def test_a_store_or_recovery_failing_partway_through_opening_is_unavailable_as_internal(
    failure: Exception,
    stack: ExitStack,
    store: SqliteStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = repository(tmp_path)

    async def fails(store: SqliteStore, root: Path, *, owned: bool) -> None:
        raise failure

    monkeypatch.setattr(served_workspaces, "open_workspace_store", fails)

    with pytest.raises(WorkspaceUnavailable, match=f"^{re.escape(str(failure))}$") as refused:
        await workspaces(stack, store).open(str(root))
    assert refused.value.code == INTERNAL and free(root)


async def test_a_failure_opening_the_store_lets_the_lock_go(
    stack: ExitStack, store: SqliteStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repository(tmp_path)

    async def fails(store: SqliteStore, root: Path, *, owned: bool) -> None:
        raise RuntimeError("A bug.")

    monkeypatch.setattr(served_workspaces, "open_workspace_store", fails)

    with pytest.raises(RuntimeError, match="A bug"):
        await workspaces(stack, store).open(str(root))
    assert free(root)


async def test_the_configuration_is_read_off_the_event_loop(
    stack: ExitStack, store: SqliteStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repository(tmp_path)
    threads: list[threading.Thread] = []

    def recorded(path: str, config_dir: Path, runtime: str | None) -> OrbitConfig:
        threads.append(threading.current_thread())
        return read_config(path, config_dir, runtime)

    monkeypatch.setattr(served_workspaces, "read_config", recorded)

    host = await workspaces(stack, store).open(str(root))
    await host.close()

    assert threads and threads[0] is not threading.main_thread()


async def test_a_workspace_elsewhere_is_configured_and_worked_in_at_its_root(
    stack: ExitStack, store: SqliteStore, tmp_path: Path
) -> None:
    root = repository(tmp_path)
    (root / ".orbit").mkdir()
    (root / ".orbit" / "config.toml").write_text(
        "[[verification.steps]]\nname = 'Where'\ncommand = ['pwd']\n"
    )
    host = await workspaces(stack, store, FLAGS).open(str(root))
    await host.close()

    assert Path.cwd() != root
    assert host.agents is not None
    assert [step.name for step in host.agents.checks.task_checks] == ["Where"]
    assert host.agents.root == str(root)


async def test_a_failure_making_the_host_lets_the_lock_go(
    stack: ExitStack, store: SqliteStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repository(tmp_path)

    def fails(*args: object, **kwargs: object) -> None:
        raise RuntimeError("A bug.")

    monkeypatch.setattr(backend, "_agents", fails)

    with pytest.raises(RuntimeError, match="A bug"):
        await workspaces(stack, store).open(str(root))
    assert free(root) and await WorkspaceRegistry(store).served() == []


async def test_a_workspace_whose_unflagging_fails_is_unavailable_and_stays_served_and_locked(
    stack: ExitStack, store: SqliteStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repository(tmp_path)
    source = workspaces(stack, store)
    host = await source.open(str(root))
    await host.close()

    async def fails(self: WorkspaceRegistry, workspace_id: str, served: bool) -> None:
        raise StoreError("The store failed.")

    monkeypatch.setattr(WorkspaceRegistry, "set_served", fails)

    with pytest.raises(WorkspaceUnavailable, match="The store failed") as unavailable:
        await source.set_served(host.workspace_id, False)
    held = not free(root) and source.serves(host.workspace_id)
    stack.close()

    assert unavailable.value.code == INTERNAL
    assert held and free(root)


async def unflagging_failed(
    source: ServedWorkspaces, root: Path, monkeypatch: pytest.MonkeyPatch
) -> str:
    """The id of the workspace at ``root``, opened with ``source``, its host closed, whose
    unflagging then failed, so its lock is still held, with the store working again."""
    host = await source.open(str(root))
    await host.close()
    set_served = WorkspaceRegistry.set_served

    async def fails(self: WorkspaceRegistry, workspace_id: str, served: bool) -> None:
        raise StoreError("The store failed.")

    monkeypatch.setattr(WorkspaceRegistry, "set_served", fails)
    with pytest.raises(WorkspaceUnavailable):
        await source.set_served(host.workspace_id, False)
    monkeypatch.setattr(WorkspaceRegistry, "set_served", set_served)
    return host.workspace_id


async def test_a_workspace_whose_unflagging_failed_is_added_again_owned_with_its_held_lock(
    stack: ExitStack, store: SqliteStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(served_workspaces, "WorkspaceLock", CountedLock)
    monkeypatch.setattr(CountedLock, "closes", 0)
    root = repository(tmp_path)
    source = workspaces(stack, store)
    workspace_id = await unflagging_failed(source, root, monkeypatch)
    held = source.locks

    host = await source.open(str(root))
    await host.close()
    served = await WorkspaceRegistry(store).served()
    stack.close()

    assert not host.read_only and host.workspace_id == workspace_id
    assert served == [(workspace_id, str(root))] and source.locks == ()
    assert len(held) == 1 and CountedLock.closes == 1 and free(root)


def test_a_workspace_whose_unflagging_failed_is_served_again_owned_and_freed_once_closed(
    stack: ExitStack, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repository(tmp_path)
    store = asyncio.run(SqliteStore.open(tmp_path / "state"))
    source = workspaces(stack, store)
    workspace_id = asyncio.run(unflagging_failed(source, root, monkeypatch))
    held = source.locks

    served, make = source.served(root)
    locks = source.locks
    asyncio.run(make().close())
    asyncio.run(source.close(workspace_id))
    asyncio.run(store.close())

    assert served.owner is None and locks == held and len(locks) == 1
    assert free(root) and source.locks == ()


def linked_worktree(tmp_path: Path) -> tuple[Path, Path]:
    """A repository with a commit, and a linked worktree of it, which shares its lock."""
    root = repository(tmp_path)
    commit = ["git", "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q"]
    subprocess.run([*commit, "--allow-empty", "-m", "Start"], cwd=root, check=True)
    linked = tmp_path / "linked"
    subprocess.run(["git", "worktree", "add", "-q", str(linked)], cwd=root, check=True)
    return root, linked


async def test_a_linked_worktree_of_a_repository_served_owned_is_served_read_only(
    stack: ExitStack, store: SqliteStore, tmp_path: Path
) -> None:
    root, linked = linked_worktree(tmp_path)
    source = workspaces(stack, store)
    first = await source.open(str(root))
    await first.close()

    second = await source.open(str(linked))
    await second.close()
    locks = source.locks
    stack.close()

    assert not first.read_only and second.read_only
    assert len(locks) == 2 and locks[0] is not locks[1]


async def test_removing_a_linked_worktree_leaves_the_repository_served_locked(
    stack: ExitStack, store: SqliteStore, tmp_path: Path
) -> None:
    root, linked = linked_worktree(tmp_path)
    source = workspaces(stack, store)
    first = await source.open(str(root))
    await first.close()
    second = await source.open(str(linked))
    await second.close()

    await source.set_served(second.workspace_id, False)
    await source.close(second.workspace_id)
    held = not free(root) and source.serves(first.workspace_id)
    stack.close()

    assert held and free(root)


async def test_a_failed_add_of_a_workspace_whose_lock_is_held_leaves_it_held(
    stack: ExitStack, store: SqliteStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repository(tmp_path)
    source = workspaces(stack, store)
    workspace_id = await unflagging_failed(source, root, monkeypatch)
    (root / ".orbit").mkdir()
    (root / ".orbit" / "config.toml").write_text("roles = 1\n")

    with pytest.raises(WorkspaceUnavailable, match=r"^Invalid orbit configuration: "):
        await source.open(str(root))
    held = not free(root) and source.serves(workspace_id)
    stack.close()

    assert held and free(root)


async def test_closing_a_workspace_lets_its_lock_go_leaving_its_flag(
    stack: ExitStack, store: SqliteStore, tmp_path: Path
) -> None:
    root = repository(tmp_path)
    source = workspaces(stack, store)
    host = await source.open(str(root))
    await host.close()

    await source.close(host.workspace_id)

    assert free(root) and not source.serves(host.workspace_id)
    assert await WorkspaceRegistry(store).served() == [(host.workspace_id, str(root))]


def flagged(state: Path) -> list[str]:
    """The directories of the workspaces flagged served in the store in ``state``."""

    async def read() -> list[str]:
        store = await SqliteStore.open(state)
        try:
            return [path for _, path in await WorkspaceRegistry(store).served()]
        finally:
            await store.close()

    return asyncio.run(read())


def test_serving_with_every_workspace_added_servable_flags_them_all(tmp_path: Path) -> None:
    first, second = repository(tmp_path, "first"), repository(tmp_path, "second")
    state = tmp_path / "state"

    with served.serve_workspaces(
        FLAGS, [first, second], state, tmp_path / "config", CLONES
    ) as serving:
        roots = [workspace.root for workspace in serving.workspaces]

    assert roots == [first, second]
    assert sorted(flagged(state)) == [str(first), str(second)]


def test_serving_configures_the_workspaces_it_serves_with_its_user_config(tmp_path: Path) -> None:
    first, second = repository(tmp_path, "first"), repository(tmp_path, "second")
    config_dir = user_config(tmp_path, '[roles.planner]\nmodel = "opus"\n')

    with served.serve_workspaces(FLAGS, [first], tmp_path / "state", config_dir, CLONES) as serving:
        roles = asyncio.run(roles_of(serving.served, second))

    assert roles[PLANNER].model == "opus"


def test_serving_gates_containers_on_the_runners_capacity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repository(tmp_path, "first")
    config_dir = user_config(tmp_path, "")
    runtime = FakeBuildRuntime()
    runtime.memory_capacity = convert_megabytes(4096)
    monkeypatch.setattr("orbit.cli.backend.RunnerClient", lambda socket: runtime)

    with served.serve_workspaces(FLAGS, [root], tmp_path / "state", config_dir, CLONES) as serving:
        plane = serving.build(Browsing(DirectoryLister(), str(tmp_path)))
        [host] = plane.hosts
        gating = asyncio.run(is_gating(host.container_memory, convert_megabytes(4096)))

    assert gating


def test_serving_labels_its_workspaces_turns_with_its_own_orbit_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, host_parts: list[HostParts]
) -> None:
    root = repository(tmp_path, "first")
    config_dir = user_config(tmp_path, "")
    monkeypatch.setattr("orbit.cli.backend.in_git_work_tree", lambda path: True)
    monkeypatch.setattr("orbit.cli.backend.RunnerClient", lambda socket: FakeBuildRuntime())
    state, flags = tmp_path / "state", FLAGS

    with served.serve_workspaces(flags, [root], state, config_dir, CLONES) as serving:
        plane = serving.build(Browsing(DirectoryLister(), str(tmp_path)))
        [host] = plane.hosts

    assert host.agents is not None and host.agents.containers is not None
    orbit_id = name_orbit("serve", str(state))
    assert host._run_site is not None
    assert host._run_site.orbit_id == orbit_id
    assert [parts.orbit_id for parts in host_parts] == [orbit_id]


async def start_and_close(plane: ControlPlane) -> None:
    """Start ``plane``, then close it."""
    await plane.start()
    await plane.close()


HABITATS_CONFIG = (
    '[habitats]\nnetwork = "mirrors-only"\n[images]\nmirrors = { "docker.io" = ["mirror.lan"] }\n'
)
"""A user config whose habitats are in ``mirrors-only`` with a mirror."""


REGISTRIES = build_registry_plan(
    ImageSettings(mirrors={"docker.io": ("mirror.lan",)}), "mirrors-only"
)
"""The registries :data:`HABITATS_CONFIG`'s ``[images]`` makes the runtime's."""


def test_serving_removes_its_previous_runs_containers_and_sets_registries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_dir = user_config(tmp_path, HABITATS_CONFIG)
    runtime = FakeBuildRuntime()
    monkeypatch.setattr("orbit.cli.backend.RunnerClient", lambda socket: runtime)
    state = tmp_path / "state"

    with served.serve_workspaces(FLAGS, [], state, config_dir, CLONES) as serving:
        plane = serving.build(Browsing(DirectoryLister(), str(tmp_path)))
        asyncio.run(start_and_close(plane))

    own = label_run(name_orbit("serve", str(state)))
    assert runtime.prunes == [own]
    assert runtime.registries == [REGISTRIES]


def build_run(orbit_id: str) -> ContainerSpec:
    """A run container the orbit ``orbit_id`` started."""
    return ContainerSpec("localhost/run", "1000:1000", (), {}, "none", None, label_run(orbit_id))


def name_chat_at(state: Path, root: Path) -> str:
    """The id of the chat keeping its state in ``state`` over the workspace at ``root``."""
    return name_chat(state, WorkspaceLock(orbit_dir(str(root))))


def start_chat(tmp_path: Path, root: Path) -> None:
    """Open a chat over the workspace at ``root`` and start and close its control plane."""
    chat = open_backend(FLAGS, chat_directories(tmp_path, root), pick_session=False)
    try:
        asyncio.run(start_and_close(chat.build()))
    finally:
        asyncio.run(chat.store.close())
        chat.lock.close()


def test_a_chat_removes_only_its_own_previous_runs_containers_and_sets_registries_as_it_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, other = repository(tmp_path, "first"), repository(tmp_path, "second")
    user_config(tmp_path, HABITATS_CONFIG)
    state = tmp_path / "state"
    runtime = FakeBuildRuntime()
    runtime.started = [
        ("own", build_run(name_chat_at(state, root))),
        ("other chat", build_run(name_chat_at(state, other))),
        ("serve", build_run(name_orbit("serve", str(state)))),
    ]
    monkeypatch.setattr("orbit.cli.backend.RunnerClient", lambda socket: runtime)

    start_chat(tmp_path, root)

    assert runtime.prunes == [label_run(name_chat_at(state, root))]
    assert "own" not in runtime.running
    assert {"other chat", "serve"} <= set(runtime.running)
    assert runtime.registries == [REGISTRIES]


def test_a_chat_removes_no_containers_and_sets_no_registries_without_the_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repository(tmp_path)
    user_config(tmp_path, HABITATS_CONFIG)
    runtime = FakeBuildRuntime()
    monkeypatch.setattr("orbit.cli.backend.RunnerClient", lambda socket: runtime)
    lock = WorkspaceLock(orbit_dir(str(root)))
    owner = lock.take()
    try:
        start_chat(tmp_path, root)
    finally:
        lock.close()

    assert owner is None and runtime.prunes == []
    assert runtime.registries == []


def test_chats_on_one_state_directory_in_other_workspaces_have_other_ids(tmp_path: Path) -> None:
    state = tmp_path / "state"
    first, second = repository(tmp_path, "first"), repository(tmp_path, "second")

    assert name_chat_at(state, first) != name_chat_at(state, second)


def test_serving_stops_with_a_later_workspace_added_unservable_leaving_the_others_unflagged(
    stack: ExitStack, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    good, bad = repository(tmp_path, "good"), repository(tmp_path, "bad")
    invalid_config(bad, monkeypatch)
    state = tmp_path / "state"

    with pytest.raises(typer.Exit) as exited:
        stack.enter_context(
            served.serve_workspaces(FLAGS, [good, bad], state, tmp_path / "config", CLONES)
        )

    assert exited.value.exit_code == 2
    assert flagged(state) == [] and free(good)


def test_serving_stops_if_the_workspaces_added_cant_be_flagged(
    stack: ExitStack,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = repository(tmp_path)

    async def fails(self: WorkspaceRegistry, workspace_id: str, served: bool) -> None:
        raise StoreError("The store failed.")

    monkeypatch.setattr(WorkspaceRegistry, "set_served", fails)

    with pytest.raises(typer.Exit) as exited:
        stack.enter_context(
            served.serve_workspaces(FLAGS, [root], tmp_path / "state", tmp_path / "config", CLONES)
        )

    assert exited.value.exit_code == 2
    assert capsys.readouterr().err == "The store failed.\n" and free(root)


def flagging_the_second_fails(
    monkeypatch: pytest.MonkeyPatch, *, unflagging: bool
) -> list[tuple[str, bool]]:
    """The flags set as flagging the second workspace added fails, and unflagging fails too
    if ``unflagging``."""
    set_served = WorkspaceRegistry.set_served
    calls: list[tuple[str, bool]] = []

    async def second_fails(self: WorkspaceRegistry, workspace_id: str, served: bool) -> None:
        calls.append((workspace_id, served))
        if served and len(calls) == 2:
            raise StoreError("The store failed.")
        if not served and unflagging:
            raise StoreError("The store failed again.")
        await set_served(self, workspace_id, served)

    monkeypatch.setattr(WorkspaceRegistry, "set_served", second_fails)
    return calls


def test_serving_stops_if_a_later_workspace_added_cant_be_flagged_unflagging_the_others(
    stack: ExitStack,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    first, second = repository(tmp_path, "first"), repository(tmp_path, "second")
    state = tmp_path / "state"
    calls = flagging_the_second_fails(monkeypatch, unflagging=False)

    with pytest.raises(typer.Exit) as exited:
        stack.enter_context(
            served.serve_workspaces(FLAGS, [first, second], state, tmp_path / "config", CLONES)
        )

    assert exited.value.exit_code == 2
    assert [served for _, served in calls] == [True, True, False]
    assert calls[0][0] == calls[2][0]
    assert capsys.readouterr().err == "The store failed.\n"
    assert flagged(state) == [] and free(first) and free(second)


def test_a_failure_unflagging_the_others_is_logged_and_the_flags_failure_reported(
    stack: ExitStack,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    first, second = repository(tmp_path, "first"), repository(tmp_path, "second")
    state = tmp_path / "state"
    flagging_the_second_fails(monkeypatch, unflagging=True)

    with pytest.raises(typer.Exit) as exited:
        stack.enter_context(
            served.serve_workspaces(FLAGS, [first, second], state, tmp_path / "config", CLONES)
        )

    assert exited.value.exit_code == 2
    assert capsys.readouterr().err == "The store failed.\n"
    message = f"Orbit failed to flag {first} not served: The store failed again."
    assert logged_with_traceback(caplog.records, message, reported=False)
    assert flagged(state) == [str(first)]


type Refusal = Callable[[Path, pytest.MonkeyPatch], Backend]
"""What makes the workspace at a root unservable, giving the flags it's served with."""


def invalid_config(root: Path, monkeypatch: pytest.MonkeyPatch) -> Backend:
    (root / ".orbit").mkdir()
    (root / ".orbit" / "config.toml").write_text("roles = 1\n")
    return FLAGS


def missing_identity(root: Path, monkeypatch: pytest.MonkeyPatch) -> Backend:
    monkeypatch.setattr(served_workspaces, "has_git_identity", lambda path: False)
    return Backend(None, None, None, False, False, new=False, name=None)


def outside_git(root: Path, monkeypatch: pytest.MonkeyPatch) -> Backend:
    shutil.rmtree(root / ".git")
    return FLAGS


def unmakeable_lock(root: Path, monkeypatch: pytest.MonkeyPatch) -> Backend:
    (root / ".git" / "orbit").write_text("")
    return FLAGS


@pytest.mark.parametrize(
    "refusal", [invalid_config, missing_identity, unmakeable_lock, outside_git]
)
def test_serve_startup_and_a_frontend_add_refuse_a_workspace_saying_the_same(
    refusal: Refusal,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = repository(tmp_path)
    flags = refusal(root, monkeypatch)
    store = asyncio.run(SqliteStore.open(tmp_path / "state"))
    with ExitStack() as stack:
        source = workspaces(stack, store, flags)
        with pytest.raises(typer.Exit) as exited:
            _added(source, root)
        with pytest.raises(WorkspaceUnavailable) as refused:
            asyncio.run(source.open(str(root)))
    asyncio.run(store.close())

    assert exited.value.exit_code == 2
    assert capsys.readouterr().err == f"{refused.value}\n"


@dataclass(frozen=True)
class Gate:
    """Where opening a workspace waits as it reads the configuration: ``reached`` is set as one
    comes to it, and setting ``opened`` lets it through."""

    reached: threading.Event = field(default_factory=threading.Event)
    opened: threading.Event = field(default_factory=threading.Event)


def gated(monkeypatch: pytest.MonkeyPatch, gate: Gate, fails: bool = False) -> None:
    """Have opening a workspace wait at ``gate`` as it reads the configuration, then fail if
    ``fails``."""

    def waits(path: str, config_dir: Path, runtime: str | None) -> OrbitConfig:
        gate.reached.set()
        assert gate.opened.wait(10)
        if fails:
            raise RuntimeError("A bug.")
        return read_config(path, config_dir, runtime)

    monkeypatch.setattr(served_workspaces, "read_config", waits)


async def cancelled_while_preparing(source: ServedWorkspaces, root: Path, gate: Gate) -> None:
    """Open the workspace at ``root`` with ``source``, cancel it while it's being prepared, then
    let the preparation finish and the cancellation end."""
    opening = asyncio.create_task(source.open(str(root)))
    assert await asyncio.to_thread(gate.reached.wait, 5)
    opening.cancel()
    gate.opened.set()
    with pytest.raises(asyncio.CancelledError):
        await opening


async def test_an_add_cancelled_while_preparing_lets_the_lock_go_once_prepared(
    stack: ExitStack, store: SqliteStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repository(tmp_path)
    gate = Gate()
    gated(monkeypatch, gate)
    source = workspaces(stack, store)

    await cancelled_while_preparing(source, root, gate)

    assert free(root) and source.locks == ()
    assert await WorkspaceRegistry(store).served() == []


async def test_a_later_add_of_a_workspace_whose_add_was_cancelled_takes_its_lock(
    stack: ExitStack, store: SqliteStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repository(tmp_path)
    gate = Gate()
    gated(monkeypatch, gate)
    source = workspaces(stack, store)
    await cancelled_while_preparing(source, root, gate)

    host = await source.open(str(root))
    await host.close()

    assert not host.read_only


async def test_an_add_cancelled_while_preparing_that_then_fails_takes_no_lock(
    stack: ExitStack, store: SqliteStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repository(tmp_path)
    gate = Gate()
    gated(monkeypatch, gate, fails=True)
    source = workspaces(stack, store)

    await cancelled_while_preparing(source, root, gate)

    assert free(root) and source.locks == ()


async def test_an_add_cancelled_as_it_flags_the_workspace_served_leaves_it_unflagged_and_free(
    stack: ExitStack, store: SqliteStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repository(tmp_path)
    flagged = asyncio.Event()
    set_served = WorkspaceRegistry.set_served

    async def flags_then_waits(self: WorkspaceRegistry, workspace_id: str, served: bool) -> None:
        await set_served(self, workspace_id, served)
        if served:
            flagged.set()
            await asyncio.Event().wait()

    monkeypatch.setattr(WorkspaceRegistry, "set_served", flags_then_waits)
    source = workspaces(stack, store)
    opening = asyncio.create_task(source.open(str(root)))
    await flagged.wait()
    opening.cancel()

    with pytest.raises(asyncio.CancelledError):
        await opening
    assert free(root) and source.locks == ()
    assert await WorkspaceRegistry(store).served() == []


async def test_an_add_cancelled_as_it_flags_served_whose_unflagging_fails_is_still_cancelled(
    stack: ExitStack,
    store: SqliteStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    root = repository(tmp_path)
    flagging = asyncio.Event()

    async def waits_or_fails(self: WorkspaceRegistry, workspace_id: str, served: bool) -> None:
        if not served:
            raise StoreError("The store failed.")
        flagging.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(WorkspaceRegistry, "set_served", waits_or_fails)
    source = workspaces(stack, store)
    opening = asyncio.create_task(source.open(str(root)))
    await flagging.wait()
    opening.cancel()

    with pytest.raises(asyncio.CancelledError):
        await opening
    message = f"Orbit failed to flag {root} not served: The store failed."
    assert logged_with_traceback(caplog.records, message, reported=False)
    assert free(root) and source.locks == ()


async def test_an_add_whose_registry_read_fails_leaves_the_workspace_unflagged_and_free(
    stack: ExitStack, store: SqliteStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repository(tmp_path)

    async def fails(self: WorkspaceRegistry, workspace_id: str) -> None:
        raise StoreError("The store failed.")

    monkeypatch.setattr(WorkspaceRegistry, "workspace", fails)
    source = workspaces(stack, store)

    with pytest.raises(WorkspaceUnavailable) as refused:
        await source.open(str(root))

    assert refused.value.code == INTERNAL
    assert free(root) and source.locks == ()
    assert await WorkspaceRegistry(store).served() == []


async def test_an_add_cancelled_as_it_reads_the_registry_leaves_the_workspace_unflagged_and_free(
    stack: ExitStack, store: SqliteStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repository(tmp_path)
    reading = asyncio.Event()

    async def waits(self: WorkspaceRegistry, workspace_id: str) -> None:
        reading.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(WorkspaceRegistry, "workspace", waits)
    source = workspaces(stack, store)
    opening = asyncio.create_task(source.open(str(root)))
    await reading.wait()
    opening.cancel()

    with pytest.raises(asyncio.CancelledError):
        await opening
    assert free(root) and source.locks == ()
    assert await WorkspaceRegistry(store).served() == []


async def opened_as_the_server_starts(
    source: ServedWorkspaces, root: Path, gate: Gate, url: str
) -> WorkspaceHost:
    """The host of the workspace at ``root``, opened with ``source`` before the server's
    ``url`` is known and prepared once it is."""
    opening = asyncio.create_task(source.open(str(root)))
    assert await asyncio.to_thread(gate.reached.wait, 5)
    source.url = url
    gate.opened.set()
    return await opening


async def test_a_lock_taken_as_the_server_starts_names_its_url(
    stack: ExitStack, store: SqliteStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repository(tmp_path)
    gate = Gate()
    gated(monkeypatch, gate)
    source = workspaces(stack, store)

    host = await opened_as_the_server_starts(source, root, gate, "ws://127.0.0.1:7433/")
    await host.close()

    assert WorkspaceLock(orbit_dir(str(root))).owner().url == "ws://127.0.0.1:7433/"


async def test_a_lock_that_cant_name_the_url_known_once_taken_is_unavailable_and_let_go(
    stack: ExitStack, store: SqliteStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repository(tmp_path)
    gate = Gate()
    gated(monkeypatch, gate)

    def unwritable(lock: WorkspaceLock, url: str) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(WorkspaceLock, "announce", unwritable)
    source = workspaces(stack, store)

    with pytest.raises(
        WorkspaceUnavailable, match=r"^Couldn't write the workspace lock "
    ) as refused:
        await opened_as_the_server_starts(source, root, gate, "ws://127.0.0.1:7433/")
    assert refused.value.code == INTERNAL
    assert free(root) and source.locks == ()
    assert await WorkspaceRegistry(store).served() == []


async def test_a_lock_that_cant_name_the_url_whose_unflagging_fails_is_unavailable_saying_why(
    stack: ExitStack,
    store: SqliteStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    root = repository(tmp_path)
    gate = Gate()
    gated(monkeypatch, gate)
    set_served = WorkspaceRegistry.set_served

    def unwritable(lock: WorkspaceLock, url: str) -> None:
        raise OSError("disk full")

    async def unflagging_fails(self: WorkspaceRegistry, workspace_id: str, served: bool) -> None:
        if not served:
            raise StoreError("The store failed.")
        await set_served(self, workspace_id, served)

    monkeypatch.setattr(WorkspaceLock, "announce", unwritable)
    monkeypatch.setattr(WorkspaceRegistry, "set_served", unflagging_fails)
    source = workspaces(stack, store)

    with pytest.raises(
        WorkspaceUnavailable, match=r"^Couldn't write the workspace lock .*: disk full$"
    ) as refused:
        await opened_as_the_server_starts(source, root, gate, "ws://127.0.0.1:7433/")
    assert refused.value.code == INTERNAL
    message = f"Orbit failed to flag {root} not served: The store failed."
    assert logged_with_traceback(caplog.records, message, reported=False)
    assert free(root) and source.locks == ()


def test_a_lock_served_from_the_start_that_cant_name_the_url_leaves_the_flag_alone(
    stack: ExitStack, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repository(tmp_path)
    gate = Gate()
    gated(monkeypatch, gate)

    def unwritable(lock: WorkspaceLock, url: str) -> None:
        raise OSError("disk full")

    store = asyncio.run(SqliteStore.open(tmp_path / "state"))
    source = workspaces(stack, store)
    gate.opened.set()
    workspace_id = asyncio.run(flagged_and_closed(source, root))
    gate.opened.clear()
    gate.reached.clear()
    monkeypatch.setattr(WorkspaceLock, "announce", unwritable)
    serving = threading.Thread(target=lambda: refused_served(source, root))
    serving.start()
    assert gate.reached.wait(5)
    source.url = "ws://127.0.0.1:7433/"
    gate.opened.set()
    serving.join()
    served = asyncio.run(WorkspaceRegistry(store).served())
    asyncio.run(store.close())

    assert free(root) and source.locks == ()
    assert served == [(workspace_id, str(root))]


async def flagged_and_closed(source: ServedWorkspaces, root: Path) -> str:
    """The id of the workspace at ``root``, opened with ``source``, so flagged served, then
    closed, leaving its flag."""
    host = await source.open(str(root))
    await host.close()
    await source.close(host.workspace_id)
    return host.workspace_id


def refused_served(source: ServedWorkspaces, root: Path) -> None:
    """Serve the workspace at ``root`` from the start with ``source``, refused as unavailable."""
    with pytest.raises(WorkspaceUnavailable, match=r"^Couldn't write the workspace lock "):
        source.served(root)


def failing_with(failure: Exception) -> Refusal:
    """What has opening the workspace's view of the store fail with ``failure``."""

    def failing(root: Path, monkeypatch: pytest.MonkeyPatch) -> Backend:
        async def fails(store: SqliteStore, root: Path, *, owned: bool) -> None:
            raise failure

        monkeypatch.setattr(served_workspaces, "open_workspace_store", fails)
        return FLAGS

    return failing


failing_store = failing_with(StoreError("The store failed."))
failing_import = failing_with(ImportBlocked("Couldn't import /sessions: it's unreadable."))
failing_recovery = failing_with(RecoveryFailed("/parked.jsonl", "it's unreadable"))


def chat_directories(tmp_path: Path, root: Path) -> Directories:
    return Directories(root, tmp_path / "state", tmp_path / "config")


@pytest.mark.parametrize(
    "refusal",
    [invalid_config, unmakeable_lock, failing_store, failing_import, failing_recovery, outside_git],
)
def test_chat_and_a_frontend_add_refuse_a_workspace_saying_the_same_and_let_the_lock_go(
    refusal: Refusal,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = repository(tmp_path)
    flags = refusal(root, monkeypatch)
    with pytest.raises(typer.Exit) as exited:
        open_backend(flags, chat_directories(tmp_path, root), pick_session=False)
    chat_free = refusal is unmakeable_lock or free(root)
    store = asyncio.run(SqliteStore.open(tmp_path / "state"))
    with ExitStack() as stack, pytest.raises(WorkspaceUnavailable) as refused:
        asyncio.run(workspaces(stack, store, flags).open(str(root)))
    asyncio.run(store.close())

    assert exited.value.exit_code == 2 and chat_free
    assert capsys.readouterr().err == f"{refused.value}\n"


def test_chat_opens_a_repository_git_has_no_identity_for_unflagged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repository(tmp_path)
    flags = missing_identity(root, monkeypatch)

    chat = open_backend(flags, chat_directories(tmp_path, root), pick_session=False)
    try:
        held = not free(root)
        served = asyncio.run(WorkspaceRegistry(chat.store).served())
    finally:
        asyncio.run(chat.store.close())
        chat.lock.close()

    assert held and served == [] and chat.owner is None
