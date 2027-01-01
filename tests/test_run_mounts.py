import asyncio
import os
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from opentelemetry.trace import StatusCode

from orbit.agent.application.ports import (
    ContractFilesFailed,
    ReadFailed,
    SpecCopies,
    SpecCopyFailed,
    TreeFailed,
)
from orbit.agent.application.role_workspace import (
    RunTask,
    enter_recheck_binds,
    enter_review_place,
    place_for,
)
from orbit.agent.application.run_mounts import (
    NO_SPEC_COPY_FILES,
    HandedFiles,
    RunMounts,
    RunPlace,
)
from orbit.agent.domain.containers import BindMount
from orbit.agent.domain.mounts import (
    CODER,
    CONTRACT_TARGET,
    NO_CHECKOUT_WORKDIR,
    UPLOADS_TARGET,
    SpecMount,
)
from orbit.agent.domain.pairs import Contract
from orbit.agent.domain.proofs import (
    OfferedCommand,
    Proof,
    StoredProof,
    list_offered_commands,
    list_spec_candidates,
)
from orbit.agent.domain.roles import Workspace
from orbit.agent.domain.runner_checks import RunnerAccepted
from orbit.agent.domain.runner_rules import check_spec
from orbit.agent.domain.spec_folder import (
    SpecCommands,
    SpecExclusion,
    TrackedFile,
    read_spec_commands,
    word_spec_copy_proofs_unread,
)
from orbit.agent.domain.turn_specs import TurnFacts, TurnSpecParts, build_turn_spec
from orbit.agent.external.checkout_tree import CheckoutCoderTree
from orbit.agent.external.contract_files import ContractFiles
from orbit.agent.external.file_uploads import make_uploads
from orbit.agent.external.git_checkouts import GitCheckouts
from orbit.agent.external.git_mirror import GitMirror
from orbit.agent.external.git_tree import IGNORE_HEADER, GitCoderTree
from orbit.agent.external.spec_copy_files import SpecCopyFiles
from orbit.protocol import CODER as CODER_ROLE
from orbit.protocol import GIT_FAILED, PROVER, ErrorOccurred, Event
from tests.agent_fakes import FakeTree, desk_for
from tests.git_repo import commit_file, git
from tests.habitat_fakes import FakeCheckouts, FakeSpecCopies, uploads_at
from tests.telemetry_helpers import Traced

pytestmark = pytest.mark.usefixtures("git_identity")


class Habitats:
    def __init__(self, repo: Path, state: Path, spec_folder: str | None = None) -> None:
        mirror = GitMirror(state, "ws1", str(repo))
        checkouts = GitCheckouts(state, lambda _: mirror)
        tree = CheckoutCoderTree(GitCoderTree(str(repo)), mirror, checkouts, "ws1")
        self.tree = tree
        self.mirror = str(mirror.path)
        self.uploads = str(repo / ".orbit" / "uploads")
        self.checkouts_dir = state / "checkouts" / "ws1"
        self.events: list[Event] = []
        self.contracts = state / "contracts"
        mounts = RunMounts(
            "ws1",
            checkouts,
            self.mirror,
            lambda: make_uploads(str(repo)),
            HandedFiles(ContractFiles(self.contracts).write, SpecCopyFiles()),
        )
        self.desk = desk_for(
            self.publish, tree=tree, root=str(repo), mounts=mounts, spec_folder=spec_folder
        )

    async def publish(self, event: Event) -> None:
        self.events.append(event)


@pytest.fixture
def habitats(repo: Path, state: Path) -> Habitats:
    return Habitats(repo, state)


async def entered(where: Workspace, habitats: Habitats) -> RunPlace:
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
            start=git(repo, "rev-parse", "HEAD"),
            checkout=path,
        )
        assert git(Path(path), "rev-parse", "HEAD") == git(repo, "rev-parse", "HEAD")
        assert (Path(path) / "a.txt").read_text() == "one\n"
    assert not Path(path).exists()


@pytest.mark.parametrize("where", ["snapshot", "none"])
async def test_a_runs_directory_is_dropped_when_the_run_fails(
    habitats: Habitats, where: Workspace
) -> None:
    with pytest.raises(RuntimeError, match="broke"):
        async with place_for(where, habitats.desk) as place:
            assert Path(place.root).is_dir()
            raise RuntimeError("broke")
    assert not Path(place.root).exists()


@pytest.mark.parametrize(("where", "name"), [("copy", "copy-1"), ("none", "workroom-1")])
async def test_a_runs_directory_is_dropped_when_the_run_is_cancelled(
    habitats: Habitats, where: Workspace, name: str
) -> None:
    inside = asyncio.Event()
    entered_at: list[str] = []

    async def run() -> None:
        async with place_for(where, habitats.desk) as place:
            entered_at.append(place.root)
            inside.set()
            await asyncio.Event().wait()

    task = asyncio.create_task(run())
    await asyncio.wait_for(inside.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert entered_at == [str(habitats.checkouts_dir / name)]
    assert not Path(entered_at[0]).exists()


async def test_a_copy_run_writes_in_its_own_checkout_dropped_after(habitats: Habitats) -> None:
    async with place_for("copy", habitats.desk) as place:
        path = str(habitats.checkouts_dir / "copy-1")
        assert place.root == path
        assert place.binds[0] == BindMount(path, path, "writable")
        (Path(path) / "b.txt").write_text("two\n")
    assert not Path(path).exists()


async def test_a_copy_review_reads_and_writes_the_reviewed_commit_not_the_base(
    habitats: Habitats, repo: Path
) -> None:
    reviewed = git(repo, "rev-parse", "HEAD")
    commit_file(repo, "a.txt", "changed\n", "Change a")
    async with enter_review_place(habitats.desk, "copy", reviewed) as place:
        path = str(habitats.checkouts_dir / "copy-1")
        assert (place.root, place.binds[0]) == (path, BindMount(path, path, "writable"))
        assert git(Path(path), "rev-parse", "HEAD") == reviewed
        assert (Path(path) / "a.txt").read_text() == "one\n"
        (Path(path) / "b.txt").write_text("two\n")
    assert not Path(path).exists()
    assert not (repo / "b.txt").exists()
    async with enter_review_place(habitats.desk, "copy", reviewed) as again:
        assert not (Path(again.root) / "b.txt").exists()


@pytest.mark.parametrize("where", ["snapshot", "worktree", "checkout", "none"])
async def test_any_other_review_reads_the_reviewed_commit_read_only(
    habitats: Habitats, repo: Path, where: Workspace
) -> None:
    reviewed = git(repo, "rev-parse", "HEAD")
    commit_file(repo, "a.txt", "changed\n", "Change a")
    async with enter_review_place(habitats.desk, where, reviewed) as place:
        path = str(habitats.checkouts_dir / "snapshot-1")
        assert (place.root, place.binds[0]) == (path, BindMount(path, path, "read-only"))
        assert (Path(path) / "a.txt").read_text() == "one\n"
    assert not Path(path).exists()


async def test_a_snapshot_review_reads_held_work_on_no_branch_of_the_repository(
    habitats: Habitats, repo: Path
) -> None:
    coder = Path(await habitats.tree.prepare(keep=False))
    (coder / "held.txt").write_text("held\n")
    await habitats.tree.commit("Held work")
    held = await habitats.tree.head()

    async with enter_review_place(habitats.desk, "snapshot", held) as place:
        assert git(Path(place.root), "rev-parse", "HEAD") == held
        assert (Path(place.root) / "held.txt").read_text() == "held\n"
    assert git(repo, "branch", "--contains", held) == ""


@pytest.mark.parametrize("where", ["copy", "snapshot"])
async def test_a_reviews_checkout_is_dropped_when_the_review_fails(
    habitats: Habitats, repo: Path, where: Workspace
) -> None:
    reviewed = git(repo, "rev-parse", "HEAD")
    with pytest.raises(RuntimeError, match="broke"):
        async with enter_review_place(habitats.desk, where, reviewed) as place:
            assert Path(place.root).is_dir()
            raise RuntimeError("broke")
    assert not Path(place.root).exists()


@pytest.mark.parametrize("where", ["copy", "snapshot"])
async def test_a_reviews_checkout_is_dropped_when_the_review_is_cancelled(
    habitats: Habitats, repo: Path, where: Workspace
) -> None:
    reviewed = git(repo, "rev-parse", "HEAD")
    inside = asyncio.Event()
    entered_at: list[str] = []

    async def review() -> None:
        async with enter_review_place(habitats.desk, where, reviewed) as place:
            entered_at.append(place.root)
            inside.set()
            await asyncio.Event().wait()

    task = asyncio.create_task(review())
    await asyncio.wait_for(inside.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert entered_at == [str(habitats.checkouts_dir / f"{where}-1")]
    assert not Path(entered_at[0]).exists()


async def test_a_checkout_run_reads_its_own_checkout_of_the_base(habitats: Habitats) -> None:
    place = await entered("checkout", habitats)
    path = str(habitats.checkouts_dir / "checkout-1")
    assert place.binds[0] == BindMount(path, path, "read-only")
    assert not Path(path).exists()


async def test_a_worktree_run_writes_in_the_coders_checkout_kept_after(
    habitats: Habitats, repo: Path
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
        start=git(repo, "rev-parse", "HEAD"),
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


async def test_a_paired_runs_contract_files_are_written_and_bound_read_only(
    habitats: Habitats,
) -> None:
    async with place_for("worktree", habitats.desk, task=RunTask(CODER, CONTRACT)) as place:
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


async def test_each_run_gets_a_checkout_of_its_own(habitats: Habitats) -> None:
    desk = habitats.desk
    async with place_for("snapshot", desk) as first, place_for("snapshot", desk) as second:
        assert (first.root, second.root) == (
            str(habitats.checkouts_dir / "snapshot-1"),
            str(habitats.checkouts_dir / "snapshot-2"),
        )


class GatedDrops(FakeCheckouts):
    """Each drop sets :attr:`dropping` and waits for :attr:`gate`."""

    def __init__(self) -> None:
        super().__init__()
        self.dropping = asyncio.Event()
        self.gate = asyncio.Event()

    async def drop(self, path: str) -> None:
        self.dropping.set()
        await self.gate.wait()
        await super().drop(path)


class Faked:
    def __init__(
        self,
        checkouts: FakeCheckouts,
        uploads: str | None = "/src/app/.orbit/uploads",
        spec_copies: SpecCopies = NO_SPEC_COPY_FILES,
        spec_folder: str | None = None,
    ) -> None:
        self.events: list[Event] = []
        self.tree = FakeTree()
        mirror = "/state/mirrors/ws1.git"
        handed = HandedFiles(spec_copies=spec_copies)
        mounts = RunMounts("ws1", checkouts, mirror, uploads_at(uploads), handed)
        self.desk = desk_for(
            self.publish, tree=self.tree, root="/src/app", mounts=mounts, spec_folder=spec_folder
        )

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


@pytest.mark.parametrize("where", ["copy", "none"])
async def test_a_directory_that_cant_be_dropped_is_published_and_the_run_stands(
    where: Workspace,
) -> None:
    checkouts = FakeCheckouts(drop_failure="disk full")
    faked = Faked(checkouts)
    async with place_for(where, faked.desk) as place:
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


async def test_a_workroom_that_cant_be_made_fails_with_nothing_to_drop() -> None:
    checkouts = FakeCheckouts(make_failure="disk full")
    with pytest.raises(TreeFailed, match="disk full"):
        async with place_for("none", Faked(checkouts).desk):
            pass
    assert (checkouts.calls, checkouts.workrooms, checkouts.dropped) == ([], [], [])


async def test_a_paired_run_where_no_contracts_are_written_fails() -> None:
    faked = Faked(FakeCheckouts())
    with pytest.raises(ContractFilesFailed, match="can't write a pair's contract"):
        async with place_for("snapshot", faked.desk, task=RunTask(CODER, CONTRACT)):
            pass


async def test_a_run_with_no_checkout_binds_no_uploads_it_cant_find() -> None:
    desk = Faked(FakeCheckouts(), uploads=None).desk
    async with place_for("none", desk, mounts_for="conversational-planner") as place:
        assert place.binds == (BindMount(place.root, NO_CHECKOUT_WORKDIR, "writable"),)
        assert place.uploads is None


SPEC_FILE = "spec/bug-regression/test_parse.py"
SPEC_TEXT = "def test_parse():\n    assert parse('') == 3\n"
BINARY = b"\x89PNG\r\n\x1a\n\xff\xfe\x00"
PROOF = Proof(
    session_id="auth",
    batch="batch-1",
    finding="F1",
    commit="c1",
    kind="test",
    files={SPEC_FILE: SPEC_TEXT},
    command=("uv", "run", "pytest", SPEC_FILE),
    place=None,
    note="",
    output="",
    at=datetime(2026, 3, 14, tzinfo=UTC),
)
CARRYING = RunTask(CODER_ROLE, proofs=(StoredProof(1, PROOF),))


async def test_a_coder_carrying_a_proof_gets_orbits_copy_bound_read_only_over_spec(
    habitats: Habitats,
) -> None:
    async with place_for("worktree", habitats.desk, task=CARRYING) as place:
        copy = habitats.checkouts_dir / "spec-copy-1"
        assert place.binds[-1] == BindMount(str(copy), f"{place.root}/spec", "read-only")
        assert (copy / "bug-regression" / "test_parse.py").read_text() == SPEC_TEXT
    assert not copy.exists()


async def test_a_proof_bringing_its_folder_command_shows_orbits_marker_in_the_copy(
    habitats: Habitats,
) -> None:
    command = ("uv", "run", "pytest", "spec/bug-regression")
    proof = replace(PROOF, folder_command=command)
    task = RunTask(CODER_ROLE, proofs=(StoredProof(1, proof),))
    async with place_for("worktree", habitats.desk, task=task):
        marker = habitats.checkouts_dir / "spec-copy-1" / "orbit.toml"
        assert read_spec_commands(marker.read_text()) == SpecCommands({"bug-regression": command})


FOLDER_COMMAND = ("uv", "run", "pytest", "spec/bug-regression")
COMMAND_GIVER = StoredProof(1, replace(PROOF, finding="F0", folder_command=FOLDER_COMMAND))
COMMANDLESS = RunTask(CODER_ROLE, proofs=(StoredProof(2, PROOF),))


async def list_session() -> tuple[OfferedCommand, ...]:
    return list_offered_commands((COMMAND_GIVER, *COMMANDLESS.proofs))


async def fail_session_read() -> tuple[OfferedCommand, ...]:
    raise ReadFailed("database is locked")


def read_copied_marker(habitats: Habitats) -> Path:
    return habitats.checkouts_dir / "spec-copy-1" / "orbit.toml"


async def test_the_copy_shows_orbits_marker_with_a_session_proofs_folder_command(
    habitats: Habitats,
) -> None:
    habitats.desk.session_commands = list_session
    async with place_for("worktree", habitats.desk, task=COMMANDLESS):
        marker = read_copied_marker(habitats).read_text()
        assert read_spec_commands(marker) == SpecCommands({"bug-regression": FOLDER_COMMAND})


async def test_a_copy_whose_sessions_proofs_cant_be_read_shows_the_carried_ones_alone(
    habitats: Habitats,
) -> None:
    traced = Traced()
    habitats.desk.session_commands = fail_session_read
    with traced.telemetry.span("outer"):
        async with place_for("worktree", habitats.desk, task=COMMANDLESS):
            assert not read_copied_marker(habitats).exists()

    [span] = traced.spans("outer")
    assert span.status.status_code is StatusCode.ERROR
    assert span.status.description == word_spec_copy_proofs_unread("database is locked")


async def test_a_copy_for_a_task_without_proofs_reads_no_session_proofs(
    habitats: Habitats,
) -> None:
    traced = Traced()
    habitats.desk.session_commands = fail_session_read
    with traced.telemetry.span("outer"):
        async with place_for("worktree", habitats.desk, task=RunTask(CODER_ROLE)):
            assert not read_copied_marker(habitats).exists()

    [span] = traced.spans("outer")
    assert span.status.status_code is not StatusCode.ERROR


async def test_a_checkout_without_the_folder_gets_an_empty_one_git_ignores(
    habitats: Habitats,
) -> None:
    async with place_for("worktree", habitats.desk, task=CARRYING) as place:
        root = Path(place.root)
        assert list((root / "spec").iterdir()) == []
        (root / "spec" / "made.txt").write_text("as the mount shows it\n")
        assert git(root, "status", "--porcelain", "--untracked-files=all") == ""
        assert "/spec/" in (root / ".git" / "info" / "exclude").read_text().splitlines()


def read_exclude(checkout: Path) -> str:
    return (checkout / ".git" / "info" / "exclude").read_text()


async def test_the_folders_ignore_is_dropped_with_the_copy_when_the_run_ends(
    habitats: Habitats,
) -> None:
    async with place_for("worktree", habitats.desk, task=RunTask(CODER_ROLE)) as place:
        before = read_exclude(Path(place.root))
    async with place_for("worktree", habitats.desk, task=CARRYING) as place:
        assert "/spec/" in read_exclude(Path(place.root)).splitlines()
    assert read_exclude(Path(place.root)) == before


async def test_the_folders_ignore_is_dropped_with_the_copy_when_the_run_fails(
    habitats: Habitats,
) -> None:
    async with place_for("worktree", habitats.desk, task=RunTask(CODER_ROLE)) as place:
        before = read_exclude(Path(place.root))
    with pytest.raises(RuntimeError, match="broke"):
        async with place_for("worktree", habitats.desk, task=CARRYING) as place:
            raise RuntimeError("broke")
    assert read_exclude(Path(place.root)) == before


async def test_a_later_run_without_proofs_commits_what_its_agent_writes_under_spec(
    habitats: Habitats, repo: Path
) -> None:
    async with place_for("worktree", habitats.desk, task=CARRYING):
        pass
    async with place_for("worktree", habitats.desk, task=RunTask(CODER_ROLE)) as place:
        (Path(place.root) / "spec" / "bug-regression").mkdir(parents=True, exist_ok=True)
        (Path(place.root) / "spec" / "bug-regression" / "test_y.py").write_text("x = 1\n")
        tree = habitats.desk.agents.tree
        assert tree is not None
        assert await tree.commit("Add a regression test")
        assert (await tree.integrate()).result == "merged"
    assert git(repo, "show", "HEAD:spec/bug-regression/test_y.py") == "x = 1"


def leave_spec_exclude(checkout: Path) -> None:
    exclude = checkout / ".git" / "info" / "exclude"
    exclude.write_text(f"{exclude.read_text()}{IGNORE_HEADER}\n/spec/\n")


async def kept_checkout(habitats: Habitats) -> Path:
    async with place_for("worktree", habitats.desk, task=RunTask(CODER_ROLE)) as place:
        return Path(place.root)


async def test_a_run_without_proofs_after_a_killed_orbit_commits_what_its_agent_writes_under_spec(
    habitats: Habitats, repo: Path
) -> None:
    checkout = await kept_checkout(habitats)
    before = read_exclude(checkout)
    leave_spec_exclude(checkout)
    async with place_for("worktree", habitats.desk, task=RunTask(CODER_ROLE)) as place:
        assert read_exclude(checkout) == before
        (Path(place.root) / "spec" / "bug-regression").mkdir(parents=True)
        (Path(place.root) / "spec" / "bug-regression" / "test_y.py").write_text("x = 1\n")
        tree = habitats.desk.agents.tree
        assert tree is not None
        assert await tree.commit("Add a regression test")
        assert (await tree.integrate()).result == "merged"
    assert git(repo, "show", "HEAD:spec/bug-regression/test_y.py") == "x = 1"


async def test_a_users_own_spec_line_outside_orbits_header_survives_a_run_without_proofs(
    habitats: Habitats,
) -> None:
    checkout = await kept_checkout(habitats)
    exclude = checkout / ".git" / "info" / "exclude"
    exclude.write_text(f"/spec/\n{IGNORE_HEADER}\n/spec/\n")
    async with place_for("worktree", habitats.desk, task=RunTask(CODER_ROLE)):
        assert read_exclude(checkout) == "/spec/\n"


async def test_a_run_carrying_proofs_after_a_killed_orbit_seats_one_line_and_unseats_it(
    habitats: Habitats,
) -> None:
    checkout = await kept_checkout(habitats)
    before = read_exclude(checkout)
    leave_spec_exclude(checkout)
    async with place_for("worktree", habitats.desk, task=CARRYING):
        assert read_exclude(checkout).splitlines().count("/spec/") == 1
    assert read_exclude(checkout) == before


async def test_a_recheck_after_a_killed_orbit_clears_the_left_line_and_unseats_its_own(
    habitats: Habitats,
) -> None:
    checkout = await kept_checkout(habitats)
    before = read_exclude(checkout)
    leave_spec_exclude(checkout)
    async with enter_recheck_binds(habitats.desk, CARRYING, str(checkout)):
        assert read_exclude(checkout).splitlines().count("/spec/") == 1
    assert read_exclude(checkout) == before


async def test_the_folders_ignore_is_dropped_when_a_recheck_fails(
    habitats: Habitats,
) -> None:
    async with place_for("worktree", habitats.desk, task=RunTask(CODER_ROLE)) as place:
        before = read_exclude(Path(place.root))
        with pytest.raises(RuntimeError, match="broke"):
            async with enter_recheck_binds(habitats.desk, CARRYING, place.root):
                assert "/spec/" in read_exclude(Path(place.root)).splitlines()
                raise RuntimeError("broke")
        assert read_exclude(Path(place.root)) == before


async def test_the_bases_spec_folder_is_copied_whole_under_the_proofs_files(
    habitats: Habitats, repo: Path
) -> None:
    (repo / "spec" / "bug-regression").mkdir(parents=True)
    (repo / "spec" / "orbit.toml").write_text("[bug-regression]\n\n")
    (repo / SPEC_FILE).write_text("old\n")
    git(repo, "add", "spec")
    git(repo, "commit", "-q", "-m", "Add the spec folder")
    async with place_for("worktree", habitats.desk, task=CARRYING) as place:
        copy = habitats.checkouts_dir / "spec-copy-1"
        assert (copy / "orbit.toml").read_text() == "[bug-regression]\n\n"
        assert (copy / "bug-regression" / "test_parse.py").read_text() == SPEC_TEXT
        exclude = (Path(place.root) / ".git" / "info" / "exclude").read_text()
        assert "/spec/" not in exclude.splitlines()


async def test_the_bases_spec_folder_is_copied_byte_for_byte_with_executables_and_symlinks(
    habitats: Habitats, repo: Path
) -> None:
    (repo / "spec" / "fixtures").mkdir(parents=True)
    (repo / "spec" / "orbit.toml").write_text("[lint]\n")
    (repo / "spec" / "fixtures" / "image.png").write_bytes(BINARY)
    (repo / "spec" / "run.sh").write_text("echo ran\n")
    (repo / "spec" / "run.sh").chmod(0o755)
    (repo / "spec" / "linked.png").symlink_to("fixtures/image.png")
    git(repo, "add", "spec")
    git(repo, "commit", "-q", "-m", "Add the spec folder")
    async with place_for("worktree", habitats.desk, task=RunTask(CODER_ROLE)):
        copy = habitats.checkouts_dir / "spec-copy-1"
        assert (copy / "fixtures" / "image.png").read_bytes() == BINARY
        assert (copy / "run.sh").stat().st_mode & 0o111 == 0o111
        assert os.readlink(copy / "linked.png") == "fixtures/image.png"
        assert (copy / "linked.png").read_bytes() == BINARY


async def test_a_submodule_under_the_spec_folder_is_left_out_of_the_copy(
    habitats: Habitats, repo: Path
) -> None:
    (repo / "spec").mkdir()
    commit_file(repo, "spec/orbit.toml", "[lint]\n", "Add the spec folder")
    commit = git(repo, "rev-parse", "HEAD")
    git(repo, "update-index", "--add", "--cacheinfo", f"160000,{commit},spec/vendored")
    git(repo, "commit", "-q", "-m", "Add a submodule")
    async with place_for("worktree", habitats.desk, task=CARRYING):
        copy = habitats.checkouts_dir / "spec-copy-1"
        assert sorted(path.name for path in copy.iterdir()) == ["bug-regression", "orbit.toml"]


async def test_a_spec_folder_another_tool_owns_leaves_orbits_copy_in_orbit_spec(
    habitats: Habitats, repo: Path
) -> None:
    (repo / "spec").mkdir()
    (repo / "orbit-spec").mkdir()
    commit_file(repo, "spec/foo_spec.rb", "describe\n", "Add RSpec")
    commit_file(repo, "orbit-spec/orbit.toml", "[lint]\n", "Add Orbit's spec folder")
    async with place_for("worktree", habitats.desk, task=RunTask(CODER_ROLE)) as place:
        copy = habitats.checkouts_dir / "spec-copy-1"
        assert place.binds[-1] == BindMount(str(copy), f"{place.root}/orbit-spec", "read-only")
        assert sorted(path.name for path in copy.iterdir()) == ["orbit.toml"]


@pytest.mark.parametrize(
    ("configured", "tracked", "folder"),
    [
        (None, ["spec/orbit.toml", "src/app.py"], "spec"),
        (None, ["spec/foo_spec.rb", "orbit-spec/orbit.toml", "src/app.py"], "orbit-spec"),
        ("checks", ["checks/orbit.toml", "spec/orbit.toml", "src/app.py"], "checks"),
    ],
)
async def test_the_spec_folder_is_found_without_listing_the_whole_tree(
    configured: str | None, tracked: list[str], folder: str
) -> None:
    copies = FakeSpecCopies()
    faked = Faked(FakeCheckouts(), spec_copies=copies, spec_folder=configured)
    tree = faked.tree
    tree.failures["tracked_files"] = TreeFailed("git ls-tree failed: the whole tree")
    tree.tracked[tree.base] = tracked
    tree.files.update({(tree.base, path): f"{path}\n" for path in tracked})
    async with place_for("worktree", faked.desk, task=RunTask(CODER_ROLE)):
        pass
    marker = f"{folder}/orbit.toml"
    [(_, written)] = copies.written
    assert written == SpecMount(
        folder, {}, "tracked", (TrackedFile(marker, "file", f"{marker}\n".encode()),)
    )
    assert [folders for _, folders in tree.asked_under] == [
        frozenset(list_spec_candidates(configured)),
        frozenset({folder}),
    ]


async def test_a_coder_in_a_project_with_a_spec_folder_gets_its_copy_without_proofs(
    habitats: Habitats, repo: Path
) -> None:
    (repo / "spec").mkdir()
    commit_file(repo, "spec/orbit.toml", "[lint]\n", "Add the spec folder")
    async with place_for("worktree", habitats.desk, task=RunTask(CODER_ROLE)) as place:
        copy = habitats.checkouts_dir / "spec-copy-1"
        assert place.binds[-1] == BindMount(str(copy), f"{place.root}/spec", "read-only")
        assert (copy / "orbit.toml").read_text() == "[lint]\n"


async def test_a_configured_spec_folder_is_where_orbits_copy_is_bound(
    repo: Path, state: Path
) -> None:
    habitats = Habitats(repo, state, spec_folder="checks")
    proof = replace(PROOF, files={"checks/bug-regression/test_parse.py": SPEC_TEXT})
    task = RunTask(CODER_ROLE, proofs=(StoredProof(1, proof),))
    async with place_for("worktree", habitats.desk, task=task) as place:
        copy = habitats.checkouts_dir / "spec-copy-1"
        assert place.binds[-1] == BindMount(str(copy), f"{place.root}/checks", "read-only")
        assert (Path(place.root) / "checks").is_dir()


@pytest.mark.parametrize(
    ("where", "task"),
    [
        ("worktree", RunTask(CODER_ROLE)),
        ("copy", RunTask(PROVER, proofs=CARRYING.proofs)),
        ("snapshot", CARRYING),
    ],
    ids=["no spec folder or proofs", "prover", "snapshot"],
)
async def test_a_run_without_a_copy_to_mount_binds_none_and_leaves_the_checkout(
    habitats: Habitats, where: Workspace, task: RunTask
) -> None:
    async with place_for(where, habitats.desk, task=task) as place:
        assert not [bind for bind in place.binds if bind.target.endswith("/spec")]
        assert not (Path(place.root) / "spec").exists()
    assert not (habitats.checkouts_dir / "spec-copy-1").exists()


async def test_a_review_place_for_a_copy_role_gets_the_reviewed_commits_spec_folder(
    habitats: Habitats, repo: Path
) -> None:
    (repo / "spec").mkdir()
    commit_file(repo, "spec/orbit.toml", "[lint]\n", "Add the spec folder")
    reviewed = git(repo, "rev-parse", "HEAD")
    commit_file(repo, "spec/orbit.toml", "[bug-regression]\n", "Change the spec folder")
    async with enter_review_place(habitats.desk, "copy", reviewed, RunTask(CODER_ROLE)) as place:
        copy = habitats.checkouts_dir / "spec-copy-2"
        assert place.binds[-1] == BindMount(str(copy), f"{place.root}/spec", "read-only")
        assert (copy / "orbit.toml").read_text() == "[lint]\n"


async def test_a_run_mounting_a_copy_where_none_can_be_written_fails() -> None:
    faked = Faked(FakeCheckouts())
    with pytest.raises(SpecCopyFailed, match="can't write Orbit's copy of the spec folder"):
        async with place_for("worktree", faked.desk, task=CARRYING):
            pass


async def test_a_copy_that_cant_be_written_is_dropped_and_fails_the_run() -> None:
    checkouts = FakeCheckouts()
    faked = Faked(checkouts, spec_copies=FakeSpecCopies(failure="disk full"))
    with pytest.raises(SpecCopyFailed, match="disk full"):
        async with place_for("worktree", faked.desk, task=CARRYING):
            pass
    assert checkouts.dropped == ["/state/checkouts/ws1/spec-copy-1"]


async def test_a_copy_is_written_then_its_folder_seated_in_the_checkout() -> None:
    copies = FakeSpecCopies()
    faked = Faked(FakeCheckouts(), spec_copies=copies)
    async with place_for("worktree", faked.desk, task=CARRYING):
        pass
    assert copies.written == [
        ("/state/checkouts/ws1/spec-copy-1", SpecMount("spec", PROOF.files, "excluded"))
    ]
    assert copies.cleared == [(FakeTree.path, ("/spec/", "/orbit-spec/"))]
    assert copies.seated == [(FakeTree.path, "spec", "excluded")]
    assert copies.unseated == [(FakeTree.path, "spec", "excluded")]


async def test_a_copy_that_cant_be_written_leaves_its_folder_unseated() -> None:
    copies = FakeSpecCopies(failure="disk full")
    faked = Faked(FakeCheckouts(), spec_copies=copies)
    with pytest.raises(SpecCopyFailed, match="disk full"):
        async with place_for("worktree", faked.desk, task=CARRYING):
            pass
    assert copies.unseated == []


async def test_a_folder_that_cant_be_unseated_is_published_and_the_copy_still_dropped() -> None:
    checkouts = FakeCheckouts()
    copies = FakeSpecCopies()
    copies.unseat_failure = "exclude is busy"
    faked = Faked(checkouts, spec_copies=copies)
    async with place_for("worktree", faked.desk, task=CARRYING):
        pass
    message = f"Git in {FakeTree.path} may still ignore spec: exclude is busy"
    assert faked.events == [ErrorOccurred(code=GIT_FAILED, message=message)]
    assert checkouts.dropped == ["/state/checkouts/ws1/spec-copy-1"]


@pytest.mark.parametrize("step", ["seat", "unseat"])
async def test_without_spec_copies_no_folder_is_seated_either(step: str) -> None:
    with pytest.raises(SpecCopyFailed, match="can't write Orbit's copy of the spec folder"):
        await getattr(NO_SPEC_COPY_FILES, step)(FakeTree.path, "spec", "excluded")


async def test_without_spec_copies_no_hidden_files_are_written() -> None:
    with pytest.raises(SpecCopyFailed, match="can't write Orbit's copy of the spec folder"):
        await NO_SPEC_COPY_FILES.write_hidden("/state/checkouts/ws1/hidden-set-1", {"x.py": "x"})


async def test_without_spec_copies_no_proof_is_put_into_a_checkout() -> None:
    mounts = RunMounts("ws1", FakeCheckouts(), "/state/mirrors/ws1.git", uploads_at(None))
    with pytest.raises(SpecCopyFailed, match="can't write Orbit's copy of the spec folder"):
        await mounts.put_spec_files(FakeTree.path, "spec", {"spec/orbit.toml": "[lint]\n"})


async def test_putting_spec_files_hands_them_to_the_spec_copies() -> None:
    copies = FakeSpecCopies()
    handed = HandedFiles(spec_copies=copies)
    mounts = RunMounts("ws1", FakeCheckouts(), "/state/mirrors/ws1.git", uploads_at(None), handed)
    await mounts.put_spec_files(FakeTree.path, "spec", {"spec/orbit.toml": "[lint]\n"})
    assert copies.puts == [(FakeTree.path, "spec", {"spec/orbit.toml": "[lint]\n"})]


async def test_a_recheck_binds_a_copy_of_the_base_as_it_is_now_with_the_carried_proofs(
    habitats: Habitats, repo: Path
) -> None:
    async with place_for("worktree", habitats.desk, task=CARRYING) as place:
        (repo / "spec").mkdir()
        commit_file(repo, "spec/orbit.toml", "[lint]\n", "Add the spec folder")
        async with enter_recheck_binds(habitats.desk, CARRYING, place.root) as binds:
            copy = habitats.checkouts_dir / "spec-copy-2"
            assert binds == (BindMount(str(copy), f"{place.root}/spec", "read-only"),)
            assert (copy / "orbit.toml").read_text() == "[lint]\n"
            assert (copy / "bug-regression" / "test_parse.py").read_text() == SPEC_TEXT
        assert not copy.exists()
        assert (habitats.checkouts_dir / "spec-copy-1").exists()


async def test_a_rechecks_copy_is_dropped_when_the_recheck_fails(habitats: Habitats) -> None:
    async with place_for("worktree", habitats.desk, task=CARRYING) as place:
        with pytest.raises(RuntimeError, match="broke"):
            async with enter_recheck_binds(habitats.desk, CARRYING, place.root):
                raise RuntimeError("broke")
        assert not (habitats.checkouts_dir / "spec-copy-2").exists()


async def test_a_recheck_of_a_paired_task_binds_its_contract_beside_the_copy(
    habitats: Habitats,
) -> None:
    task = replace(CARRYING, contract=CONTRACT)
    async with (
        place_for("worktree", habitats.desk, task=task) as place,
        enter_recheck_binds(habitats.desk, task, place.root) as binds,
    ):
        directory = habitats.contracts / "c1" / "2"
        copy = habitats.checkouts_dir / "spec-copy-2"
        assert binds == (
            BindMount(str(directory), CONTRACT_TARGET, "read-only"),
            BindMount(str(copy), f"{place.root}/spec", "read-only"),
        )


async def test_a_recheck_with_no_copy_to_mount_makes_and_binds_nothing() -> None:
    checkouts = FakeCheckouts()
    faked = Faked(checkouts)
    task = RunTask(CODER_ROLE)
    async with enter_recheck_binds(faked.desk, task, FakeTree.path) as binds:
        assert binds == ()
    assert checkouts.workrooms == []


async def test_a_prover_is_never_given_a_copy_to_recheck_against() -> None:
    checkouts = FakeCheckouts()
    faked = Faked(checkouts, spec_copies=FakeSpecCopies())
    task = RunTask(PROVER, proofs=CARRYING.proofs)
    async with enter_recheck_binds(faked.desk, task, FakeTree.path) as binds:
        assert binds == ()
    assert checkouts.workrooms == []


async def test_an_untracked_spec_folder_holding_stray_files_is_ignored_in_the_checkout(
    habitats: Habitats,
) -> None:
    async with place_for("worktree", habitats.desk, task=RunTask(CODER_ROLE)) as place:
        checkout = Path(place.root)
    (checkout / "spec").mkdir()
    (checkout / "spec" / "stray.py").write_text("x\n")
    async with place_for("worktree", habitats.desk, keep=True, task=CARRYING) as place:
        assert (Path(place.root) / "spec" / "stray.py").read_text() == "x\n"
        assert git(checkout, "status", "--porcelain", "--untracked-files=all") == ""


@pytest.mark.parametrize(
    ("tracked", "exclusion"),
    [(["spec/orbit.toml", "src/app.py"], "tracked"), (["src/app.py"], "excluded")],
    ids=["tracked", "untracked"],
)
async def test_the_folder_is_seated_as_the_base_tracks_it(
    tracked: list[str], exclusion: SpecExclusion
) -> None:
    copies = FakeSpecCopies()
    faked = Faked(FakeCheckouts(), spec_copies=copies)
    faked.tree.tracked[faked.tree.base] = tracked
    faked.tree.files.update({(faked.tree.base, path): f"{path}\n" for path in tracked})
    async with place_for("worktree", faked.desk, task=CARRYING):
        pass
    assert copies.seated == [(FakeTree.path, "spec", exclusion)]


async def test_a_run_whose_leftovers_cant_be_cleared_fails_before_any_copy_is_made() -> None:
    checkouts = FakeCheckouts()
    copies = FakeSpecCopies()
    copies.clear_failure = "exclude is busy"
    faked = Faked(checkouts, spec_copies=copies)
    with pytest.raises(SpecCopyFailed, match="exclude is busy"):
        async with place_for("worktree", faked.desk, task=RunTask(CODER_ROLE)):
            pass
    assert checkouts.workrooms == []


async def test_a_recheck_clears_the_leftovers_of_the_configured_folder() -> None:
    copies = FakeSpecCopies()
    faked = Faked(FakeCheckouts(), spec_copies=copies, spec_folder="checks")
    async with enter_recheck_binds(faked.desk, RunTask(CODER_ROLE), FakeTree.path):
        pass
    assert copies.cleared == [(FakeTree.path, ("/checks/",))]


async def test_a_run_in_a_checkout_of_its_own_clears_nothing() -> None:
    copies = FakeSpecCopies()
    faked = Faked(FakeCheckouts(), spec_copies=copies)
    async with place_for("snapshot", faked.desk, task=RunTask(CODER_ROLE)):
        pass
    assert copies.cleared == []


async def test_without_spec_copies_there_are_no_leftovers_to_clear() -> None:
    faked = Faked(FakeCheckouts())
    async with place_for("worktree", faked.desk, task=RunTask(CODER_ROLE)) as place:
        assert place.root == FakeTree.path
