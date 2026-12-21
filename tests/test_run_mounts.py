"""Role workspaces while habitats are enabled, against real throwaway repositories: each a
checkout of the workspace's mirror bound at its own path, with the mirror bound read-only, a
run's own checkout dropped after it, however it ends; or none, working in an empty workroom among
the checkouts, bound at ``/work`` and dropped after it the same way; a paired task's contract's
files written once and bound read-only."""

import asyncio
import os
from pathlib import Path

import pytest

from orbit.agent.application.ports import ContractFilesFailed, TreeFailed
from orbit.agent.application.role_workspace import place_for, workspace_for
from orbit.agent.application.run_mounts import RunMounts, RunPlace
from orbit.agent.domain.containers import BindMount
from orbit.agent.domain.mounts import CONTRACT_TARGET, NO_CHECKOUT_WORKDIR, UPLOADS_TARGET
from orbit.agent.domain.pairs import Contract
from orbit.agent.domain.roles import Workspace
from orbit.agent.domain.runner_checks import RunnerAccepted
from orbit.agent.domain.runner_rules import check_spec
from orbit.agent.domain.turn_specs import TurnFacts, TurnSpecParts, build_turn_spec
from orbit.agent.external.checkout_tree import CheckoutCoderTree
from orbit.agent.external.contract_files import ContractFiles
from orbit.agent.external.file_uploads import make_uploads
from orbit.agent.external.git_checkouts import GitCheckouts
from orbit.agent.external.git_mirror import GitMirror
from orbit.agent.external.git_tree import GitCoderTree
from orbit.protocol import GIT_FAILED, ErrorOccurred, Event
from tests.agent_fakes import FakeTempDirs, FakeTree, desk_for
from tests.git_repo import git
from tests.habitat_fakes import FakeCheckouts, uploads_at
from tests.habitat_path import LOCAL_HABITATS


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
        self.contracts = state / "contracts"
        mounts = RunMounts(
            "ws1",
            checkouts,
            self.mirror,
            lambda: make_uploads(str(repo)),
            ContractFiles(self.contracts).write,
        )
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


async def test_a_run_in_none_works_in_an_empty_workroom_among_the_checkouts_bound_at_work(
    habitats: Habitats,
) -> None:
    path = str(habitats.checkouts_dir / "workroom-1")
    async with place_for("none", habitats.desk) as place:
        bind = BindMount(path, NO_CHECKOUT_WORKDIR, "writable")
        assert place == RunPlace(path, NO_CHECKOUT_WORKDIR, (bind,))
        assert list(Path(path).iterdir()) == []
        Path(path, "notes.md").write_text("draft\n")
    assert NO_CHECKOUT_WORKDIR == "/work"
    assert not Path(path).exists()
    assert habitats.temp_dirs.made == []


async def test_a_contained_planner_with_no_checkout_is_accepted_by_the_runner(
    habitats: Habitats, repo: Path, state: Path
) -> None:
    (repo / ".orbit" / "uploads").mkdir(parents=True)
    roots = (*(str(state / name) for name in ("checkouts", "homes", "mirrors")), str(repo))
    async with place_for("none", habitats.desk, mounts_for="conversational-planner") as place:
        turn = TurnFacts("ws1", "t1", "planner", "turn-1", "chat-1")
        spec = build_turn_spec(TurnSpecParts("sha256:slice", place.binds, {}, turn, None))
        real_sources = {bind.source: os.path.realpath(bind.source) for bind in spec.binds}
        assert check_spec(spec, roots, real_sources, "local") == RunnerAccepted()
        assert place.binds[-1] == BindMount(habitats.uploads, UPLOADS_TARGET, "read-only")


async def test_a_runs_workroom_is_dropped_when_the_run_fails(habitats: Habitats) -> None:
    with pytest.raises(RuntimeError, match="broke"):
        async with place_for("none", habitats.desk) as place:
            assert Path(place.root).is_dir()
            raise RuntimeError("broke")
    assert not Path(place.root).exists()


async def test_a_runs_workroom_is_dropped_when_the_run_is_cancelled(habitats: Habitats) -> None:
    inside = asyncio.Event()
    entered_at: list[str] = []

    async def run() -> None:
        async with place_for("none", habitats.desk) as place:
            entered_at.append(place.root)
            inside.set()
            await asyncio.Event().wait()

    task = asyncio.create_task(run())
    await asyncio.wait_for(inside.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert entered_at == [str(habitats.checkouts_dir / "workroom-1")]
    assert not Path(entered_at[0]).exists()


async def test_a_workroom_left_under_a_runs_name_is_replaced_by_an_empty_one(
    habitats: Habitats,
) -> None:
    left = habitats.checkouts_dir / "workroom-1"
    left.mkdir(parents=True)
    (left / "old.txt").write_text("stale\n")
    async with place_for("none", habitats.desk) as place:
        assert place.root == str(left)
        assert list(left.iterdir()) == []


async def planners_place(habitats: Habitats) -> RunPlace:
    """The place the planner's conversation works in, while it runs."""
    async with place_for("checkout", habitats.desk, mounts_for="conversational-planner") as place:
        return place


async def test_the_planners_binds_include_its_uploads_read_only(
    habitats: Habitats, repo: Path
) -> None:
    (repo / ".orbit" / "uploads").mkdir(parents=True)
    place = await planners_place(habitats)
    assert place.binds[-1] == BindMount(habitats.uploads, UPLOADS_TARGET, "read-only")
    assert len(place.binds) == 3
    assert place.uploads == habitats.uploads


async def test_the_planners_missing_uploads_folder_is_made_and_bound(
    habitats: Habitats,
) -> None:
    place = await planners_place(habitats)
    assert place.binds[-1] == BindMount(habitats.uploads, UPLOADS_TARGET, "read-only")
    assert place.uploads == habitats.uploads
    assert Path(habitats.uploads).is_dir()


async def test_the_planner_binds_no_uploads_through_a_symlinked_uploads_folder(
    habitats: Habitats, repo: Path, tmp_path: Path
) -> None:
    (tmp_path / "secret").mkdir()
    (repo / ".orbit").mkdir()
    (repo / ".orbit" / "uploads").symlink_to(tmp_path / "secret")
    place = await planners_place(habitats)
    assert not any(bind.target == UPLOADS_TARGET for bind in place.binds)
    assert place.uploads is None


async def test_the_planner_binds_no_uploads_through_a_symlinked_orbit_folder(
    habitats: Habitats, repo: Path, tmp_path: Path
) -> None:
    (tmp_path / "elsewhere" / "uploads").mkdir(parents=True)
    (repo / ".orbit").symlink_to(tmp_path / "elsewhere")
    place = await planners_place(habitats)
    assert not any(bind.target == UPLOADS_TARGET for bind in place.binds)
    assert place.uploads is None


CONTRACT = Contract("c1", "p1", 2, "GET /items.", {"api/openapi.yaml": "openapi: 3.1.0\n"}, (), ())
"""A pair's contract, at its second version."""


async def test_a_paired_runs_contract_files_are_written_and_bound_read_only(
    habitats: Habitats,
) -> None:
    async with place_for("worktree", habitats.desk, contract=CONTRACT) as place:
        directory = habitats.contracts / "c1" / "2"
        assert place.binds[-1] == BindMount(str(directory), CONTRACT_TARGET, "read-only")
        assert (directory / "api" / "openapi.yaml").read_text() == "openapi: 3.1.0\n"


async def test_a_run_mounting_no_contract_binds_none(habitats: Habitats) -> None:
    place = await entered("worktree", habitats)
    assert not [bind for bind in place.binds if bind.target == CONTRACT_TARGET]


async def test_a_runs_checkouts_and_workrooms_are_numbered_from_one_count(
    habitats: Habitats,
) -> None:
    desk = habitats.desk
    async with (
        place_for("snapshot", desk) as snapshot,
        place_for("none", desk) as workroom,
        place_for("copy", desk) as copy,
    ):
        roots = (snapshot.root, workroom.root, copy.root)
    assert roots == tuple(
        str(habitats.checkouts_dir / name) for name in ("snapshot-1", "workroom-2", "copy-3")
    )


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


class GatedDrops(FakeCheckouts):
    """Checkouts whose drops each set :attr:`dropping` and wait for :attr:`gate` before they
    drop."""

    def __init__(self) -> None:
        super().__init__()
        self.dropping = asyncio.Event()
        self.gate = asyncio.Event()

    async def drop(self, path: str) -> None:
        self.dropping.set()
        await self.gate.wait()
        await super().drop(path)


class Faked:
    """A desk with habitats enabled whose checkouts are ``checkouts``, over a fake tree."""

    def __init__(
        self, checkouts: FakeCheckouts, uploads: str | None = "/src/app/.orbit/uploads"
    ) -> None:
        self.events: list[Event] = []
        self.tree = FakeTree()
        mirror = "/state/mirrors/ws1.git"
        mounts = RunMounts("ws1", checkouts, mirror, uploads_at(uploads))
        self.desk = desk_for(self.publish, tree=self.tree, root="/src/app", mounts=mounts)

    async def publish(self, event: Event) -> None:
        self.events.append(event)


async def test_a_worktree_run_that_keeps_prepares_the_coders_tree_keeping() -> None:
    faked = Faked(FakeCheckouts())
    async with place_for("worktree", faked.desk, keep=True) as place:
        assert place.root == FakeTree.path
    assert faked.tree.prepared == [True]


async def test_a_worktree_run_prepares_the_coders_tree_afresh_by_default() -> None:
    faked = Faked(FakeCheckouts())
    async with place_for("worktree", faked.desk):
        pass
    assert faked.tree.prepared == [False]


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


async def test_a_run_cancelled_while_its_checkout_drops_still_completes_the_drop() -> None:
    checkouts = GatedDrops()
    faked = Faked(checkouts)

    async def run() -> None:
        async with place_for("copy", faked.desk):
            pass

    task = asyncio.create_task(run())
    await asyncio.wait_for(checkouts.dropping.wait(), 5)
    task.cancel()
    checkouts.gate.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert checkouts.dropped == ["/state/checkouts/ws1/copy-1"]


async def test_a_workroom_that_cant_be_dropped_is_published_and_the_run_stands() -> None:
    checkouts = FakeCheckouts(drop_failure="disk full")
    faked = Faked(checkouts)
    async with place_for("none", faked.desk) as place:
        assert checkouts.workrooms == ["/state/checkouts/ws1/workroom-1"]
    message = f"The checkout at {place.root} couldn't be dropped and is left over: disk full"
    assert faked.events == [ErrorOccurred(code=GIT_FAILED, message=message)]


async def test_a_workroom_that_cant_be_made_fails_with_nothing_to_drop() -> None:
    checkouts = FakeCheckouts(make_failure="disk full")
    with pytest.raises(TreeFailed, match="disk full"):
        async with place_for("none", Faked(checkouts).desk):
            pass
    assert (checkouts.calls, checkouts.workrooms, checkouts.dropped) == ([], [], [])


async def test_a_paired_run_where_no_contracts_are_written_fails() -> None:
    faked = Faked(FakeCheckouts())
    with pytest.raises(ContractFilesFailed, match="can't write a pair's contract"):
        async with place_for("snapshot", faked.desk, contract=CONTRACT):
            pass


async def test_a_run_with_no_checkout_binds_no_uploads_it_cant_find() -> None:
    desk = Faked(FakeCheckouts(), uploads=None).desk
    async with place_for("none", desk, mounts_for="conversational-planner") as place:
        assert place.binds == (BindMount(place.root, NO_CHECKOUT_WORKDIR, "writable"),)
        assert place.uploads is None


async def test_without_mounts_a_place_is_the_directory_with_no_binds() -> None:
    desk = desk_for(
        Faked(FakeCheckouts()).publish, tree=FakeTree(), root="/src/app", habitats=LOCAL_HABITATS
    )
    async with place_for("checkout", desk) as place:
        assert place == RunPlace("/src/app", "/src/app", ())
