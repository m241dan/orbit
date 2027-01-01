import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime

import pytest

from orbit.agent.application.appeals import Appeals
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.landing import (
    HabitatGuard,
    Lander,
    LandingRead,
    LandingRefusals,
    Rechecks,
    Refusal,
)
from orbit.agent.application.merge_holds import HoldParts, MergeHolds
from orbit.agent.application.ports import Merge, ReadFailed, TreeFailed
from orbit.agent.application.run_mounts import HandedFiles, RunMounts
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import NO_CLAIM, Claim, Verifier
from orbit.agent.application.work_lane import WorkLane
from orbit.agent.domain.appeals import NO_APPEALS_BOOK, Appeal, AppealBook
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.changed_files import ChangedFiles
from orbit.agent.domain.checks import CONFIG_PATH
from orbit.agent.domain.fix_chains import list_fixed_chain
from orbit.agent.domain.habitat_waits import MissingTool
from orbit.agent.domain.habitats import (
    HABITAT_CONFIG_REFUSAL,
    HABITAT_DOCKERFILE_REFUSAL,
    DetectionView,
    HabitatOrigin,
    refuse_habitat_change,
    start_habitat,
)
from orbit.agent.domain.merge_holds import BlockingTask, FindingFix
from orbit.agent.domain.proofs import (
    SPEC_MARKER,
    OfferedCommand,
    Proof,
    ProofsUnread,
    StoredProof,
    list_offered_commands,
)
from orbit.agent.domain.spec_folder import (
    SPEC_SETTING_REFUSAL,
    SpecChange,
    SpecCommands,
    TrackedFile,
    read_spec_commands,
    refuse_spec_change,
    word_session_proofs_unread,
    word_spec_added,
    word_spec_created,
    word_spec_refusal,
    word_spec_unwritten,
    write_spec_marker,
)
from orbit.agent.domain.trees import Tree
from orbit.agent.domain.verification import FixTarget, Killed, StepFailure
from orbit.execution import ignore_change
from orbit.protocol import BUGS_REVIEWER, Notice, TaskMerged, TaskSpec
from tests.agent_fakes import (
    ROLES,
    FakeHalt,
    FakeStore,
    FakeTree,
    RecheckBinds,
    appeals_for,
    beside_for,
    checking,
    claims_done,
    desk_for,
    place_contract,
)
from tests.habitat_fakes import FakeCheckouts, FakeSpecCopies, PlacedSteps, uploads_at
from tests.habitat_rebuild_helpers import habitat_rebuilds
from tests.history_tree import ROOT, HistoryTree
from tests.keeper_fakes import Published
from tests.merge_hold_helpers import NO_REVIEW
from tests.pair_pods import PairedMail
from tests.waiting import eventually

MARKER = f"spec/{SPEC_MARKER}"
DOCKERFILE = "Dockerfile"
ROOTED = HabitatOrigin("repository", DOCKERFILE, None)
SPEC_TEST = "spec/bug-regression/test_x.py"
SPEC_TEXT = "def test_x():\n    assert x() == 1\n"
CONFIG = "[verification]\nsteps = []\n"
CRASH = BlockingTask(BUGS_REVIEWER, "1a2b3c4d", "Fix the crash", None)
PROOF = Proof(
    session_id="s1",
    batch="batch-1",
    finding="F1",
    commit="c0",
    kind="test",
    files={SPEC_TEST: SPEC_TEXT},
    command=("uv", "run", "pytest", SPEC_TEST),
    place=None,
    note="",
    output="1 failed",
    at=datetime(2026, 12, 26, tzinfo=UTC),
)


class PassingVerifier(Verifier):
    """Passes every claim, as if its spec folder and proofs were checked and held."""

    async def check(
        self,
        task_id: str,
        before: Tree,
        root: str,
        claim: Claim = NO_CLAIM,
        fixing: FixTarget | None = None,
    ) -> StepFailure | Killed | MissingTool | None:
        return None


@dataclass
class SpecLanding:
    lane: WorkLane
    tasks: Tasks
    task_ids: list[str]
    tree: HistoryTree
    holds: MergeHolds
    seen: Published
    copies: FakeSpecCopies
    landed: list[tuple[StoredProof, ...]]
    desk: AgentDesk
    session: list[StoredProof]
    unread: list[str]
    appeals: Appeals

    async def run(self) -> None:
        assert await asyncio.wait_for(self.lane.run(), 5) == "finished"

    def told(self) -> list[tuple[str, str, str]]:
        merges = (event for event in self.seen.events if isinstance(event, TaskMerged))
        return [(merge.task_id, merge.result, merge.detail) for merge in merges]

    def notices(self) -> list[str]:
        return [event.message for event in self.seen.events if isinstance(event, Notice)]

    def write_puts(self) -> None:
        """Have each put of Orbit's copy write its files into the next commit the tree makes."""

        self.copies.on_put = self.tree.take_put

    def drop_folder(self) -> None:
        self.tree.lasting = {CONFIG_PATH: CONFIG}
        self.tree.tracked = {ROOT: [CONFIG_PATH]}
        self.tree.files = {}


def spec_tree(changes: tuple[tuple[str, ...], ...], texts: Mapping[str, str]) -> HistoryTree:
    tree = HistoryTree(*changes)
    tree.lasting = {MARKER: "[bug-regression]\n", CONFIG_PATH: CONFIG, DOCKERFILE: "FROM python\n"}
    tree.tracked = {ROOT: [CONFIG_PATH, MARKER]}
    tree.texts = dict(texts)
    tree.files = {(ROOT, MARKER): "[bug-regression]\n"}
    return tree


async def carry(
    proofs: Mapping[str, tuple[StoredProof, ...]], board: TaskBoard, task_id: str
) -> tuple[StoredProof, ...]:
    """The proofs ``task_id`` carries, its own and those of every task it fixes, as the session's
    store gives them."""
    carrying = list_fixed_chain(task_id, board.find)
    return tuple(stored for each in carrying for stored in proofs.get(each, ()))


async def spec_landing(
    *changes: tuple[str, ...],
    texts: Mapping[str, str] | None = None,
    carried: Mapping[int, tuple[StoredProof, ...]] | None = None,
    spec_folder: str | None = None,
    habitat: HabitatOrigin | None = None,
) -> SpecLanding:
    seen = Published()
    tree = spec_tree(changes, texts or {})
    tasks = Tasks(TaskBoard(), seen)
    task_ids = [tasks.board.add(TaskSpec(prompt=f"Task {n}.")) for n in range(len(changes))]
    copies = FakeSpecCopies()
    handed = HandedFiles(place_contract, copies)
    desk = desk_for(
        seen,
        *([claims_done] * len(changes)),
        tree=tree,
        triggers=NO_REVIEW,
        spec_folder=spec_folder,
        mounts=RunMounts("ws", FakeCheckouts(), "/state/mirrors/ws.git", uploads_at(None), handed),
    )
    proofs = {task_ids[number]: each for number, each in (carried or {}).items()}
    desk.carried_proofs = lambda task_id: carry(proofs, tasks.board, task_id)
    landed: list[tuple[StoredProof, ...]] = []

    async def land(given: Sequence[StoredProof]) -> None:
        landed.append(tuple(given))

    desk.land_proofs = land
    session: list[StoredProof] = []
    unread: list[str] = []

    async def list_session() -> tuple[OfferedCommand, ...]:
        if unread:
            raise ReadFailed(unread[0])
        return list_offered_commands(session)

    desk.session_commands = list_session
    verifier = PassingVerifier(
        checking((), PlacedSteps()).verification, lambda: (), tasks, seen, tree
    )
    hold_parts = HoldParts(
        tasks,
        lambda: ROLES,
        tree,
        Published(),
        FakeStore(),
        FakeHalt(),
        ignore_change,
        ignore_change,
    )
    holds = MergeHolds((), 3, hold_parts)
    rebuilds = None if habitat is None else await habitat_rebuilds(tree, seen, habitat, None)
    appeals = appeals_for(desk, tasks)
    beside = beside_for(desk, tasks, habitats=rebuilds, holds=holds, appeals=appeals)
    lane = WorkLane(desk, tasks, verifier, beside)
    holds.released = lane.release
    return SpecLanding(
        lane, tasks, task_ids, tree, holds, seen, copies, landed, desk, session, unread, appeals
    )


async def test_a_coder_adding_a_spec_file_through_git_is_refused_and_set_aside() -> None:
    landing = await spec_landing(("src/a.py", SPEC_TEST), texts={SPEC_TEST: SPEC_TEXT})

    await landing.run()

    state = landing.tasks.board.get(landing.task_ids[0])
    assert (state.status, state.reason) == ("unverified", word_spec_refusal(SPEC_TEST))
    assert landing.tree.base == ROOT
    assert landing.tree.tip == ROOT
    assert landing.tree.set_asides == [(ROOT, "c1")]
    assert landing.told() == []


async def test_a_guarded_coder_adding_a_spec_file_is_refused_and_set_aside() -> None:
    landing = await spec_landing(
        ("src/a.py", SPEC_TEST), texts={SPEC_TEST: SPEC_TEXT}, habitat=ROOTED
    )

    await landing.run()

    state = landing.tasks.board.get(landing.task_ids[0])
    assert (state.status, state.reason) == ("unverified", word_spec_refusal(SPEC_TEST))
    assert landing.tree.base == ROOT
    assert landing.tree.set_asides == [(ROOT, "c1")]
    assert landing.told() == []


async def test_a_landing_changing_the_dockerfile_and_a_spec_file_gives_the_habitats_reason() -> (
    None
):
    landing = await spec_landing(
        (DOCKERFILE, SPEC_TEST), texts={SPEC_TEST: SPEC_TEXT}, habitat=ROOTED
    )

    await landing.run()

    state = landing.tasks.board.get(landing.task_ids[0])
    assert (state.status, state.reason) == ("unverified", HABITAT_DOCKERFILE_REFUSAL)
    assert landing.tree.base == ROOT
    assert landing.tree.set_asides == [(ROOT, "c1")]


async def test_a_coder_adding_a_carried_proofs_file_lands() -> None:
    landing = await spec_landing(
        ("src/a.py", SPEC_TEST),
        texts={SPEC_TEST: SPEC_TEXT + "\n"},
        carried={0: (StoredProof(1, PROOF),)},
    )

    await landing.run()

    assert landing.tasks.board.get(landing.task_ids[0]).status == "completed"
    assert landing.tree.base == "c1"
    assert landing.tree.set_asides == []


async def test_a_coder_changing_a_proofs_file_from_its_text_is_refused() -> None:
    landing = await spec_landing(
        (SPEC_TEST,),
        texts={SPEC_TEST: "def test_x():\n    pass\n"},
        carried={0: (StoredProof(1, PROOF),)},
    )

    await landing.run()

    state = landing.tasks.board.get(landing.task_ids[0])
    assert (state.status, state.reason) == ("unverified", word_spec_refusal(SPEC_TEST))
    assert landing.tree.base == ROOT


async def test_a_spec_file_added_to_a_project_without_the_folder_or_proofs_lands() -> None:
    landing = await spec_landing((SPEC_TEST,), texts={SPEC_TEST: SPEC_TEXT})
    landing.tree.lasting = {CONFIG_PATH: CONFIG}
    landing.tree.tracked = {ROOT: [CONFIG_PATH]}

    await landing.run()

    assert landing.tasks.board.get(landing.task_ids[0]).status == "completed"
    assert landing.tree.base == "c1"


async def test_a_change_under_the_configured_spec_folder_is_refused() -> None:
    owned = "checks/bug-regression/test_x.py"
    landing = await spec_landing((owned,), texts={owned: SPEC_TEXT}, spec_folder="checks")
    landing.tree.lasting = {CONFIG_PATH: CONFIG, "checks/orbit.toml": "[bug-regression]\n"}
    landing.tree.tracked = {ROOT: [CONFIG_PATH, "checks/orbit.toml"]}
    landing.tree.files = {(ROOT, "checks/orbit.toml"): "[bug-regression]\n"}

    await landing.run()

    state = landing.tasks.board.get(landing.task_ids[0])
    assert (state.status, state.reason) == ("unverified", word_spec_refusal(owned))


async def test_a_change_under_spec_lands_when_another_folder_is_configured() -> None:
    landing = await spec_landing((SPEC_TEST,), texts={SPEC_TEST: SPEC_TEXT}, spec_folder="checks")

    await landing.run()

    assert landing.tasks.board.get(landing.task_ids[0]).status == "completed"


async def test_a_landing_changing_the_spec_folder_setting_is_refused() -> None:
    landing = await spec_landing(
        (CONFIG_PATH,), texts={CONFIG_PATH: CONFIG + '\n[spec]\nfolder = "mine"\n'}
    )

    await landing.run()

    state = landing.tasks.board.get(landing.task_ids[0])
    assert (state.status, state.reason) == ("unverified", SPEC_SETTING_REFUSAL)
    assert landing.tree.base == ROOT


async def test_a_landing_changing_other_config_keeps_landing() -> None:
    landing = await spec_landing((CONFIG_PATH,), texts={CONFIG_PATH: CONFIG + "fix_attempts = 2\n"})

    await landing.run()

    assert landing.tasks.board.get(landing.task_ids[0]).status == "completed"


async def land_seeing(
    tree: FakeTree, changed: list[str], habitat: HabitatGuard = "unguarded"
) -> list[LandingRead]:
    seen: list[LandingRead] = []

    async def refuse_none(change: LandingRead) -> str | None:
        seen.append(change)
        return None

    await tree.prepare(False)
    tree.changed = {FakeTree.base: changed}
    refusals = LandingRefusals(refuse_none, None, habitat)
    lander = Lander(tree, Rechecks(None, RecheckBinds(), ignore_change), Published(), refusals)
    landed = await lander.land("1", "Add a flag", ROOT, FakeTree.base)
    assert landed.result == "merged"
    return seen


async def test_a_landing_changing_no_spec_path_reads_no_spec_files() -> None:
    tree = FakeTree()

    seen = await land_seeing(tree, ["src/a.py"])

    assert seen == [LandingRead(SpecChange(ChangedFiles(("src/a.py",))))]
    assert (tree.asked_under, tree.asked_found, tree.asked_read) == ([], [], [])


async def test_a_landing_changing_a_spec_path_reads_its_text_at_the_start_and_head() -> None:
    tree = FakeTree()
    tree.tracked = {FakeTree.base: [MARKER, SPEC_TEST, "src/a.py"]}
    tree.files = {(FakeTree.base, SPEC_TEST): "old", ("c1", SPEC_TEST): "new"}

    [change] = await land_seeing(tree, [SPEC_TEST, "src/a.py"])
    spec = change.spec

    assert spec.listed == (MARKER, SPEC_TEST)
    assert spec.work == {SPEC_TEST: "new"}
    assert spec.base == {SPEC_TEST: "old"}
    assert tree.asked_under == [(FakeTree.base, frozenset({"spec", "orbit-spec"}))]


async def test_a_guarded_landing_changing_a_spec_path_reads_its_files_and_dockerfiles() -> None:
    tree = FakeTree()
    tree.tracked = {
        FakeTree.base: [MARKER, SPEC_TEST, "Dockerfile"],
        "c1": [MARKER, SPEC_TEST, "Containerfile"],
    }
    tree.files = {(FakeTree.base, SPEC_TEST): "old", ("c1", SPEC_TEST): "new"}

    [change] = await land_seeing(tree, [SPEC_TEST, "Dockerfile", "Containerfile"], "guarded")
    spec = change.spec

    assert spec.listed == (MARKER, SPEC_TEST)
    assert spec.work == {SPEC_TEST: "new"}
    assert spec.base == {SPEC_TEST: "old"}
    assert change.start == DetectionView(frozenset({"Dockerfile", SPEC_TEST}))
    assert change.head == DetectionView(frozenset({"Containerfile", SPEC_TEST}))


async def refuse_habitat_then_spec(change: LandingRead) -> str | None:
    record = start_habitat("w1", ROOTED, ())
    habitat = refuse_habitat_change(change.habitat, record)
    return habitat or refuse_spec_change(change.spec, None, (), (), {})


@pytest.mark.parametrize(
    ("after", "refusal"),
    [
        (CONFIG + '[habitat]\ntarget = "dev"\n', HABITAT_CONFIG_REFUSAL),
        (CONFIG + '[spec]\nfolder = "mine"\n', SPEC_SETTING_REFUSAL),
    ],
)
async def test_a_guarded_landing_changing_the_config_reads_it_once_at_each_commit(
    after: str, refusal: str
) -> None:
    tree = FakeTree()
    tree.tracked = {FakeTree.base: [CONFIG_PATH, DOCKERFILE]}
    tree.files = {(FakeTree.base, CONFIG_PATH): CONFIG, ("c1", CONFIG_PATH): after}
    await tree.prepare(False)
    tree.changed = {FakeTree.base: [CONFIG_PATH]}
    refusals = LandingRefusals(refuse_habitat_then_spec, None, "guarded")
    lander = Lander(tree, Rechecks(None, RecheckBinds(), ignore_change), Published(), refusals)

    landed = await lander.land("1", "Change the config", ROOT, FakeTree.base)

    assert landed.failure == Refusal(refusal)
    once_per_check = [FakeTree.base, "c1"]
    read = [commit for commit, paths in tree.asked_read if CONFIG_PATH in paths]
    assert read == once_per_check * 2


async def test_stacked_work_where_a_waiting_task_changed_a_spec_file_is_refused() -> None:
    landing = await spec_landing((SPEC_TEST,), ("src/b.py",), texts={SPEC_TEST: SPEC_TEXT})
    await landing.holds.hold_finding(CRASH, FindingFix("9", "batch-1", "queued"))
    await landing.run()

    await landing.holds.release()
    await eventually(lambda: not landing.lane.waiting_to_merge)

    refusal = word_spec_refusal(SPEC_TEST)
    assert landing.tree.base == ROOT
    assert landing.tree.set_asides == [(ROOT, "c2")]
    assert landing.told() == [
        (landing.task_ids[0], "blocked", refusal),
        (landing.task_ids[1], "blocked", refusal),
    ]


async def test_waiting_work_adding_a_spec_path_that_isnt_a_file_is_refused() -> None:
    landing = await spec_landing(("spec/sub",), ("src/b.py",))
    landing.tree.unreadable = frozenset({"spec/sub"})
    await landing.holds.hold_finding(CRASH, FindingFix("9", "batch-1", "queued"))
    await landing.run()

    await landing.holds.release()
    await eventually(lambda: not landing.lane.waiting_to_merge)

    refusal = word_spec_refusal("spec/sub")
    assert landing.tree.base == ROOT
    assert landing.tree.set_asides == [(ROOT, "c2")]
    assert [detail for _, _, detail in landing.told()] == [refusal, refusal]


@pytest.mark.parametrize("carrier", [0, 1])
async def test_stacked_work_matching_a_proof_one_stacked_task_carries_lands(carrier: int) -> None:
    landing = await spec_landing(
        (SPEC_TEST,),
        ("src/b.py",),
        texts={SPEC_TEST: SPEC_TEXT},
        carried={carrier: (StoredProof(1, PROOF),)},
    )
    await landing.holds.hold_finding(CRASH, FindingFix("9", "batch-1", "queued"))
    await landing.run()

    await landing.holds.release()
    await eventually(lambda: not landing.lane.waiting_to_merge)

    assert landing.tree.base == "c2"
    assert [result for _, result, _ in landing.told()] == ["merged", "merged"]


FOLDER = ("uv", "run", "pytest", "spec/bug-regression")
GIVING = StoredProof(1, replace(PROOF, folder_command=FOLDER))
OTHER_TEST = "spec/bug-regression/test_y.py"
SECOND = StoredProof(
    2, replace(PROOF, finding="F2", files={OTHER_TEST: "def test_y():\n    assert y()\n"})
)
CREATED = word_spec_created(MARKER, SpecCommands({"bug-regression": FOLDER}))


async def folderless_landing(
    *changes: tuple[str, ...], carried: Mapping[int, tuple[StoredProof, ...]]
) -> SpecLanding:
    landing = await spec_landing(*changes, carried=carried)
    landing.drop_folder()
    landing.write_puts()
    return landing


async def test_a_fix_carrying_a_test_proof_lands_it_and_a_new_marker_in_its_one_commit() -> None:
    landing = await folderless_landing(("src/a.py",), carried={0: (GIVING,)})

    await landing.run()

    assert landing.tasks.board.get(landing.task_ids[0]).status == "completed"
    assert landing.tree.base == "c1"
    assert landing.tree.ancestry("c1") == ["c1"]
    assert landing.tree.touched["c1"] == ("src/a.py", SPEC_TEST, MARKER)
    assert landing.tree.texts[SPEC_TEST] == SPEC_TEXT
    assert read_spec_commands(landing.tree.texts[MARKER]) == SpecCommands(
        {"bug-regression": FOLDER}
    )
    assert [(checkout, folder) for checkout, folder, _ in landing.copies.puts] == [
        (FakeTree.path, "spec")
    ]
    assert landing.landed == [(GIVING,)]
    assert landing.notices() == [CREATED]


async def test_a_base_marker_not_a_utf8_file_lands_orbits_fresh_marker_over_it() -> None:
    landing = await spec_landing(("src/a.py",), carried={0: (GIVING,)})
    landing.tree.lasting = {CONFIG_PATH: CONFIG}
    landing.tree.files = {}
    landing.tree.raw[ROOT, MARKER] = TrackedFile(MARKER, "symlink", b"../orbit.toml")
    landing.write_puts()

    await landing.run()

    assert landing.tasks.board.get(landing.task_ids[0]).status == "completed"
    assert landing.tree.touched["c1"] == ("src/a.py", SPEC_TEST, MARKER)
    assert read_spec_commands(landing.tree.texts[MARKER]) == SpecCommands(
        {"bug-regression": FOLDER}
    )
    assert landing.notices() == [CREATED]


async def test_a_second_fix_lands_its_proof_leaving_the_marker_with_no_second_notice() -> None:
    landing = await folderless_landing(
        ("src/a.py",), ("src/b.py",), carried={0: (GIVING,), 1: (SECOND,)}
    )

    await landing.run()

    assert landing.tree.base == "c2"
    assert landing.tree.touched["c2"] == ("src/b.py", OTHER_TEST)
    assert landing.landed == [(GIVING,), (SECOND,)]
    assert landing.notices() == [CREATED]


async def test_a_task_without_proofs_puts_nothing_into_the_spec_folder() -> None:
    landing = await spec_landing(("src/a.py",))

    await landing.run()

    assert landing.tree.base == "c1"
    assert landing.copies.puts == []
    assert landing.landed == []
    assert landing.notices() == []


async def test_a_refused_landing_leaves_its_proofs_confirmed_and_the_base_without_the_folder() -> (
    None
):
    stray = "spec/bug-regression/test_z.py"
    landing = await folderless_landing(("src/a.py", stray), carried={0: (GIVING,)})
    landing.tree.texts[stray] = "def test_z():\n    pass\n"

    await landing.run()

    state = landing.tasks.board.get(landing.task_ids[0])
    assert (state.status, state.reason) == ("unverified", word_spec_refusal(stray))
    assert landing.tree.base == ROOT
    assert landing.landed == []
    assert landing.notices() == []


async def test_a_landing_that_fails_to_merge_leaves_its_proofs_confirmed() -> None:
    landing = await folderless_landing(("src/a.py",), carried={0: (GIVING,)})
    landing.tree.merges = [Merge("conflict", "src/a.py conflicts.")]

    await landing.run()

    assert landing.tree.base == ROOT
    assert landing.landed == []
    assert landing.notices() == []


async def test_proofs_that_cant_be_put_into_the_folder_keep_the_task_from_landing() -> None:
    landing = await folderless_landing(("src/a.py",), carried={0: (GIVING,)})
    landing.copies.put_failure = "disk full"

    await landing.run()

    state = landing.tasks.board.get(landing.task_ids[0])
    assert (state.status, state.reason) == ("unverified", word_spec_unwritten("disk full"))
    assert landing.tree.commits == []
    assert landing.landed == []


async def test_a_fix_lands_its_marker_from_a_confirmed_proof_no_task_carries() -> None:
    landing = await folderless_landing(("src/a.py",), carried={0: (SECOND,)})
    landing.session.extend([GIVING, SECOND])

    await landing.run()

    assert landing.tasks.board.get(landing.task_ids[0]).status == "completed"
    assert landing.tree.touched["c1"] == ("src/a.py", OTHER_TEST, MARKER)
    assert read_spec_commands(landing.tree.texts[MARKER]) == SpecCommands(
        {"bug-regression": FOLDER}
    )
    assert landing.notices() == [CREATED]


async def test_a_fix_whose_sessions_proofs_cant_be_read_doesnt_land() -> None:
    landing = await folderless_landing(("src/a.py",), carried={0: (GIVING,)})
    landing.unread.append("database is locked")

    await landing.run()

    state = landing.tasks.board.get(landing.task_ids[0])
    reason = word_session_proofs_unread("database is locked")
    assert (state.status, state.reason) == ("unverified", reason)
    assert landing.copies.puts == []
    assert landing.tree.commits == []
    assert landing.landed == []


async def test_held_back_work_whose_sessions_proofs_cant_be_read_at_release_is_set_aside() -> None:
    landing = await folderless_landing(("src/a.py",), ("src/b.py",), carried={0: (GIVING,)})
    await landing.holds.hold_finding(CRASH, FindingFix("9", "batch-1", "queued"))
    await landing.run()
    landing.unread.append("database is locked")

    await landing.holds.release()
    await eventually(lambda: not landing.lane.waiting_to_merge)

    reason = word_session_proofs_unread("database is locked")
    assert landing.tree.base == ROOT
    assert [detail for _, _, detail in landing.told()] == [reason, reason]
    assert landing.landed == []


async def test_proofs_of_held_back_work_land_once_it_merges() -> None:
    landing = await folderless_landing(("src/a.py",), ("src/b.py",), carried={0: (GIVING,)})
    await landing.holds.hold_finding(CRASH, FindingFix("9", "batch-1", "queued"))
    await landing.run()
    assert landing.landed == []

    await landing.holds.release()
    await eventually(lambda: not landing.lane.waiting_to_merge)

    assert landing.tree.base == "c2"
    assert landing.landed == [(GIVING,)]
    assert landing.notices() == [CREATED]


async def test_a_created_marker_git_cant_read_after_the_merge_sends_no_notice() -> None:
    landing = await folderless_landing(("src/a.py",), carried={0: (GIVING,)})

    async def break_reads(given: Sequence[StoredProof]) -> None:
        landing.tree.failures["find_tracked"] = TreeFailed("git ls-tree failed")

    landing.desk.land_proofs = break_reads

    await landing.run()

    assert landing.tasks.board.get(landing.task_ids[0]).status == "completed"
    assert landing.tree.base == "c1"
    assert landing.notices() == []


RUFF = ("ruff", "check", "--config", "spec/lint/ruff.toml")
RULE_FILE = "spec/lint/ruff.toml"
LINTING = StoredProof(
    3,
    replace(
        PROOF,
        finding="F3",
        kind="rule",
        files={RULE_FILE: "[lint]\nselect = ['S307']\n"},
        command=RUFF,
        place="src/a.py",
        folder_command=RUFF,
    ),
)


async def test_a_landing_adding_the_lint_command_to_the_marker_sends_a_notice_naming_it() -> None:
    landing = await spec_landing(("src/a.py",), carried={0: (LINTING,)})
    tests_only = write_spec_marker(SpecCommands({"bug-regression": FOLDER}))
    landing.tree.lasting = {MARKER: tests_only, CONFIG_PATH: CONFIG}
    landing.tree.files = {(ROOT, MARKER): tests_only}
    landing.write_puts()

    await landing.run()

    assert landing.tree.touched["c1"] == ("src/a.py", RULE_FILE, MARKER)
    assert landing.notices() == [word_spec_added(MARKER, SpecCommands({"lint": RUFF}))]


LINT_ONLY = write_spec_marker(SpecCommands({"lint": RUFF}))


async def hold_paired_task_parked() -> tuple[SpecLanding, PairedMail]:
    """A paired task carrying ``GIVING`` whose work parks, with one script left for its fix, in a
    project whose spec folder refuses files no proof carries."""
    landing = await spec_landing(("src/api.py",), ("src/fix.py",), carried={0: (GIVING,)})
    landing.tree.lasting[MARKER] = LINT_ONLY
    landing.tree.files = {(ROOT, MARKER): LINT_ONLY}
    landing.write_puts()
    board = landing.tasks.board
    board.remove(landing.task_ids[1])
    mail = PairedMail({landing.task_ids[0]}, board.find)
    landing.desk.pairs = mail
    await landing.run()
    return landing, mail


async def fix_parked_pair(landing: SpecLanding) -> str:
    paired = landing.task_ids[0]
    await landing.lane.queue_pair_fix(paired, "Fix the integration.")
    await landing.run()
    [fix] = [state for state in landing.tasks.board.tasks if state.fixes == paired]
    return fix.id


async def test_a_parked_pair_tasks_commit_holds_its_proofs_copy() -> None:
    landing, mail = await hold_paired_task_parked()

    paired = landing.task_ids[0]
    assert landing.lane.is_parked(paired)
    assert mail.parked == [paired]
    assert [files for _, _, files in landing.copies.puts] == [
        {SPEC_TEST: SPEC_TEXT, MARKER: landing.tree.texts[MARKER]}
    ]
    assert landing.tree.touched["c1"] == ("src/api.py", SPEC_TEST, MARKER)
    assert landing.tree.base == ROOT
    assert landing.landed == []


async def test_a_pair_fix_lands_the_parked_tasks_spec_files_and_sets_its_proofs_landed() -> None:
    landing, _ = await hold_paired_task_parked()
    fix_id = await fix_parked_pair(landing)
    paired = landing.task_ids[0]

    assert await landing.lane.land_parked(paired) is None

    assert landing.tasks.board.get(fix_id).status == "completed"
    assert landing.told() == [(fix_id, "merged", "")]
    assert {SPEC_TEST, MARKER} <= landing.tree.contents(landing.tree.base)
    assert landing.landed == [(GIVING,)]
    assert landing.notices() == [word_spec_added(MARKER, SpecCommands({"bug-regression": FOLDER}))]


async def test_a_pair_fix_that_fails_to_merge_leaves_the_parked_tasks_proofs_confirmed() -> None:
    landing, _ = await hold_paired_task_parked()
    await fix_parked_pair(landing)
    landing.tree.merges = [Merge("conflict", "src/api.py conflicts.")]

    assert await landing.lane.land_parked(landing.task_ids[0]) == "src/api.py conflicts."

    assert landing.tree.base == ROOT
    assert landing.landed == []


REMOVED = Appeal(
    "A1",
    "1",
    SPEC_TEST,
    "behaviour",
    "The plan drops it.",
    state="answered",
    verdict="remove",
    note="Dropped.",
    answered_by="planner",
    agreed={SPEC_TEST: None},
)


async def removed_on_appeal(appeals: AppealBook) -> SpecLanding:
    landing = await spec_landing(("src/a.py",))
    landing.appeals.restore(appeals)
    landing.tree.lasting[SPEC_TEST] = SPEC_TEXT
    landing.tree.tracked = {ROOT: [CONFIG_PATH, MARKER, SPEC_TEST]}
    landing.tree.files[(ROOT, SPEC_TEST)] = SPEC_TEXT
    landing.write_puts()
    return landing


async def test_a_test_removed_on_appeal_is_deleted_by_the_coders_landed_commit() -> None:
    landing = await removed_on_appeal(AppealBook((REMOVED,), 1))

    await landing.run()

    assert landing.tasks.board.get(landing.task_ids[0]).status == "completed"
    assert landing.tree.base == "c1"
    assert landing.tree.deleted["c1"] == {SPEC_TEST}
    assert SPEC_TEST not in await landing.tree.tracked_files("c1")
    assert [files for _, _, files in landing.copies.puts] == [{SPEC_TEST: None}]


async def test_a_landing_deleting_a_spec_test_no_appeal_removed_is_refused() -> None:
    landing = await removed_on_appeal(NO_APPEALS_BOOK)
    landing.tree.dropping = {SPEC_TEST}
    landing.tree.scripted[0] = (*landing.tree.scripted[0], SPEC_TEST)

    await landing.run()

    state = landing.tasks.board.get(landing.task_ids[0])
    assert (state.status, state.reason) == ("unverified", word_spec_refusal(SPEC_TEST))


WEAKENED_TEXT = "def test_x():\n    assert True\n"


async def landing_over_an_agents_commit(changes: tuple[str, ...]) -> SpecLanding:
    landing = await spec_landing(("src/a.py",), texts={SPEC_TEST: WEAKENED_TEXT})
    landing.tree.tracked = {ROOT: [CONFIG_PATH, MARKER, SPEC_TEST]}
    landing.tree.files[(ROOT, SPEC_TEST)] = SPEC_TEXT
    landing.tree.commit_as_agent(changes)
    return landing


async def test_a_spec_test_an_agent_weakened_in_its_own_leftover_commit_is_refused() -> None:
    landing = await landing_over_an_agents_commit((SPEC_TEST,))

    await landing.run()

    state = landing.tasks.board.get(landing.task_ids[0])
    assert (state.status, state.reason) == ("unverified", word_spec_refusal(SPEC_TEST))
    assert landing.tree.base == ROOT
    assert landing.tree.set_asides == [(ROOT, "c2")]
    assert landing.told() == []


async def test_an_agents_leftover_commit_changing_no_spec_file_lands_with_the_tasks_work() -> None:
    landing = await landing_over_an_agents_commit(("src/left.py",))
    carried = landing.desk.carried_proofs
    starts: list[str | None] = []

    async def note_work_start(task_id: str) -> tuple[StoredProof, ...] | ProofsUnread:
        starts.append(landing.lane.find_work_start(task_id))
        return await carried(task_id)

    landing.desk.carried_proofs = note_work_start

    await landing.run()

    assert landing.tasks.board.get(landing.task_ids[0]).status == "completed"
    assert {start for start in starts if start is not None} == {ROOT}
    assert landing.tree.base == "c2"
    assert landing.tree.contents("c2") == {"src/left.py", "src/a.py"}
    assert landing.tree.set_asides == []
