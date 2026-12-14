"""Role workspaces while habitats are enabled, against real throwaway repositories: each a
checkout of the workspace's mirror bound at its own path, with the mirror bound read-only, a
run's own checkout dropped after it, however it ends; or none, working in ``/work``."""

import asyncio
from pathlib import Path

import pytest

from orbit.agent.application.role_workspace import place_for, workspace_for
from orbit.agent.application.run_mounts import NO_CHECKOUT_WORKDIR, RunMounts, RunPlace
from orbit.agent.domain.containers import BindMount
from orbit.agent.domain.mounts import UPLOADS_TARGET
from orbit.agent.domain.roles import Workspace
from orbit.agent.external.checkout_tree import CheckoutCoderTree
from orbit.agent.external.git_checkouts import GitCheckouts
from orbit.agent.external.git_mirror import GitMirror
from orbit.agent.external.git_tree import GitCoderTree
from orbit.protocol import GIT_FAILED, ErrorOccurred, Event
from tests.agent_fakes import FakeTempDirs, FakeTree, desk_for
from tests.git_repo import git
from tests.habitat_fakes import FakeCheckouts


@pytest.fixture(autouse=True)
def git_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    """An identity for commits in checkouts, which a repository's own config doesn't reach."""
    for name in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{name}_NAME", "Orbit")
        monkeypatch.setenv(f"GIT_{name}_EMAIL", "orbit@example.com")


class Habitats:
    """A desk over ``repo`` with habitats enabled: the coder's tree and the runs' checkouts made
    from the workspace ``ws1``'s mirror in ``state``, temporary directories that record what was
    made and removed, and the events published."""

    def __init__(self, repo: Path, state: Path) -> None:
        mirror = GitMirror(state, "ws1", str(repo))
        checkouts = GitCheckouts(state, lambda _: mirror)
        tree = CheckoutCoderTree(GitCoderTree(str(repo)), mirror, checkouts, "ws1")
        self.mirror = str(mirror.path)
        self.uploads = str(repo / ".orbit" / "uploads")
        self.checkouts_dir = state / "checkouts" / "ws1"
        self.temp_dirs = FakeTempDirs()
        self.events: list[Event] = []
        mounts = RunMounts("ws1", checkouts, self.mirror, self.uploads)
        self.desk = desk_for(
            self.publish, tree=tree, root=str(repo), temp_dirs=self.temp_dirs, mounts=mounts
        )

    async def publish(self, event: Event) -> None:
        self.events.append(event)


@pytest.fixture
def habitats(repo: Path, state: Path) -> Habitats:
    return Habitats(repo, state)


async def entered(where: Workspace, habitats: Habitats) -> RunPlace:
    """The place a run whose role works ``where`` works in, while it runs."""
    async with place_for(where, habitats.desk) as place:
        return place


async def test_a_snapshot_run_reads_a_fresh_checkout_of_the_base_and_the_mirror(
    habitats: Habitats, repo: Path
) -> None:
    async with place_for("snapshot", habitats.desk) as place:
        path = str(habitats.checkouts_dir / "snapshot-1")
        assert place == RunPlace(
            path,
            path,
            (
                BindMount(path, path, "read-only"),
                BindMount(habitats.mirror, habitats.mirror, "read-only"),
            ),
        )
        assert git(Path(path), "rev-parse", "HEAD") == git(repo, "rev-parse", "HEAD")
        assert (Path(path) / "a.txt").read_text() == "one\n"
    assert not Path(path).exists()


async def test_a_snapshot_runs_checkout_is_dropped_when_the_run_fails(
    habitats: Habitats,
) -> None:
    with pytest.raises(RuntimeError, match="broke"):
        async with place_for("snapshot", habitats.desk) as place:
            assert Path(place.root).is_dir()
            raise RuntimeError("broke")
    assert not Path(place.root).exists()


async def test_a_runs_checkout_is_dropped_when_the_run_is_cancelled(habitats: Habitats) -> None:
    inside = asyncio.Event()
    entered_at: list[str] = []

    async def run() -> None:
        async with place_for("copy", habitats.desk) as place:
            entered_at.append(place.root)
            inside.set()
            await asyncio.Event().wait()

    task = asyncio.create_task(run())
    await asyncio.wait_for(inside.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not Path(entered_at[0]).exists()


async def test_a_copy_run_writes_in_its_own_checkout_dropped_after(habitats: Habitats) -> None:
    async with place_for("copy", habitats.desk) as place:
        path = str(habitats.checkouts_dir / "copy-1")
        assert place.root == path
        assert place.binds[0] == BindMount(path, path, "writable")
        (Path(path) / "b.txt").write_text("two\n")
    assert not Path(path).exists()


async def test_a_checkout_run_reads_its_own_checkout_of_the_base(habitats: Habitats) -> None:
    place = await entered("checkout", habitats)
    path = str(habitats.checkouts_dir / "checkout-1")
    assert place.binds[0] == BindMount(path, path, "read-only")
    assert not Path(path).exists()


async def test_a_worktree_run_writes_in_the_coders_checkout_kept_after(
    habitats: Habitats,
) -> None:
    place = await entered("worktree", habitats)
    path = str(habitats.checkouts_dir / "coder")
    assert place == RunPlace(
        path,
        path,
        (
            BindMount(path, path, "writable"),
            BindMount(habitats.mirror, habitats.mirror, "read-only"),
        ),
    )
    assert Path(path, "a.txt").is_file()


async def test_a_run_in_none_works_in_work_with_no_checkout_bound(habitats: Habitats) -> None:
    async with place_for("none", habitats.desk) as place:
        assert place == RunPlace("/tmp/orbit-1", NO_CHECKOUT_WORKDIR, ())
        assert habitats.temp_dirs.removed == []
    assert NO_CHECKOUT_WORKDIR == "/work"
    assert habitats.temp_dirs.removed == ["/tmp/orbit-1"]
    assert not habitats.checkouts_dir.exists()


async def test_the_planners_binds_include_its_uploads_read_only(habitats: Habitats) -> None:
    desk = habitats.desk
    async with place_for("checkout", desk, mounts_for="conversational-planner") as place:
        assert place.binds[-1] == BindMount(habitats.uploads, UPLOADS_TARGET, "read-only")
        assert len(place.binds) == 3


async def test_a_host_run_works_in_the_checkout_the_place_names(habitats: Habitats) -> None:
    async with workspace_for("snapshot", habitats.desk) as path:
        assert path == str(habitats.checkouts_dir / "snapshot-1")
        assert Path(path, "a.txt").is_file()


async def test_each_run_gets_a_checkout_of_its_own(habitats: Habitats) -> None:
    desk = habitats.desk
    async with place_for("snapshot", desk) as first, place_for("snapshot", desk) as second:
        assert (first.root, second.root) == (
            str(habitats.checkouts_dir / "snapshot-1"),
            str(habitats.checkouts_dir / "snapshot-2"),
        )


class Faked:
    """A desk with habitats enabled whose checkouts are ``checkouts``, over a fake tree."""

    def __init__(self, checkouts: FakeCheckouts) -> None:
        self.events: list[Event] = []
        mounts = RunMounts("ws1", checkouts, "/state/mirrors/ws1.git", "/src/app/.orbit/uploads")
        self.desk = desk_for(self.publish, tree=FakeTree(), root="/src/app", mounts=mounts)

    async def publish(self, event: Event) -> None:
        self.events.append(event)


async def test_a_checkout_left_under_a_runs_name_is_dropped_before_its_made() -> None:
    checkouts = FakeCheckouts()
    checkouts.left["snapshot-1"] = "/state/checkouts/ws1/snapshot-1"
    async with place_for("snapshot", Faked(checkouts).desk) as place:
        assert checkouts.dropped == ["/state/checkouts/ws1/snapshot-1"]
        assert checkouts.made == [(place.root, "base")]


async def test_a_checkout_that_cant_be_dropped_is_published_and_the_run_stands() -> None:
    checkouts = FakeCheckouts(drop_failure="disk full")
    faked = Faked(checkouts)
    async with place_for("copy", faked.desk) as place:
        pass
    message = f"The checkout at {place.root} couldn't be dropped and is left over: disk full"
    assert faked.events == [ErrorOccurred(code=GIT_FAILED, message=message)]


async def test_with_habitats_off_a_place_is_the_directory_with_no_binds() -> None:
    desk = desk_for(Faked(FakeCheckouts()).publish, tree=FakeTree(), root="/src/app")
    async with place_for("checkout", desk) as place:
        assert place == RunPlace("/src/app", "/src/app", ())
