import sys
from functools import partial
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from orbit.agent.application.check_slots import BACKGROUND, CheckSeat, CheckSlots
from orbit.agent.application.container_steps import ContainerSite, StepImages
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.fails_before import FailsBefore, FailsBeforeSite
from orbit.agent.application.ports import ContainerPlace
from orbit.agent.application.proof_runs import ProofRuns, ProofSite
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import NO_CONTEXT, Claim, Verification, Verifier
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.checks import TestPathEntry
from orbit.agent.domain.proofs import Proof, StoredProof
from orbit.agent.domain.verification import (
    StepFailed,
    StepOutcome,
    StepPassed,
    VerificationStep,
)
from orbit.agent.external.workspace import (
    list_changed_paths,
    open_workspace_files,
    write_workspace_tree,
)
from orbit.protocol import Event, TaskSpec
from tests.agent_fakes import FakeStore, FakeTree, local_step_images
from tests.conftest import orbit_directories, tmp_path  # noqa: F401
from tests.git_repo import commit_file, git, repo  # noqa: F401
from tests.habitat_fakes import CHECKOUTS, FakeCheckouts
from tests.habitat_path import LOCAL_MIRROR, prove_habitat
from tests.local_runtime import LocalRuntime

LINT = VerificationStep("Lint", ("lint",))
PYTEST = ("uv", "run", "pytest", "-q")
ENTRY = TestPathEntry(paths=("tests/**/test_*.py",), command=PYTEST)
NEW_TEST = "tests/test_bug.py"
NEW_TEXT = "def test_bug():\n    assert parse('') == 3"
RAN_BEFORE = "New tests before the fix: uv run pytest -q"
PROOF = StoredProof(
    1,
    Proof(
        session_id="s1",
        batch="batch-1",
        finding="F1",
        commit="c1",
        kind="test",
        files={"spec/bug-regression/test_parse.py": "def test_parse():\n    assert False\n"},
        command=("uv", "run", "pytest", "spec/bug-regression/test_parse.py"),
        place=None,
        note="",
        output="1 failed",
        at=__import__("datetime").datetime(2026, 3, 14),
    ),
)


class Log:
    def __init__(self) -> None:
        self.commands: list[tuple[str, ...]] = []

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        self.commands.append(step.command)
        if step.name == RAN_BEFORE:
            return StepFailed("E   assert 2 == 3\n1 failed", 1)
        return StepPassed("ok")


class Fix:
    """A fix of a task in the git repository at ``root``, its run's start recorded in
    :attr:`starts` as the work lane records the coder tree's ``HEAD`` when the run begins."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.log = Log()
        self.tree = FakeTree()
        self.starts: dict[str, str] = {}
        self.checkouts = FakeCheckouts()
        self.slots = CheckSlots(1)
        record = prove_habitat("ws", None, ("Dockerfile",))
        run = RunSite(LocalRuntime(), addresses=RunAddresses())
        images = StepImages(ContainerSite(run, "ws", LOCAL_MIRROR, lambda: record, self.checkouts))
        self.tasks = Tasks(TaskBoard(), self.publish)
        self.task_id = self.tasks.board.add(TaskSpec(prompt="Fix parsing.", role="coder"))
        verification = Verification(
            self.log,
            write_workspace_tree,
            changed_paths=list_changed_paths,
            open_tree_files=open_workspace_files,
        )
        self.verifier = Verifier(verification, lambda: (LINT,), self.tasks, self.publish)
        self.verifier.images = local_step_images()
        self.verifier.seat = self.seat()
        store = FakeStore(workspace_id="ws")
        proofs = ProofSite(
            self.tree,
            self.checkouts,
            self.log,
            self.publish,
            self.seat(),
            images,
            partial(store.list_kept_proof_paths, "s1"),
            partial(store.list_offered_commands, "s1"),
            None,
        )
        assert verification.changed_paths is not None
        site = FailsBeforeSite(
            self.tree,
            self.starts.get,
            ProofRuns(proofs),
            verification.changed_paths,
            open_workspace_files,
            lambda: (ENTRY,),
            None,
            self.publish,
        )
        self.verifier.fails_before = FailsBefore(site).check

    def seat(self) -> CheckSeat:
        return CheckSeat(lambda: self.slots, "ws", lambda: BACKGROUND)

    async def publish(self, event: Event) -> None:
        pass

    @property
    def fresh(self) -> str:
        return f"{CHECKOUTS}/ws/fails-before-{self.task_id}"

    def start_run(self) -> None:
        self.starts[self.task_id] = git(self.root, "rev-parse", "HEAD")

    def rebase_onto(self, landed: dict[str, str]) -> str:
        """Land ``landed`` on the base beneath the fix's work, as another task's landing does
        before the fix's integrate rebases onto it, and return the new base."""
        for path, text in landed.items():
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            commit_file(self.root, path, text, f"land {path}")
        moved = git(self.root, "rev-parse", "HEAD")
        self.tree.caught_up = moved
        return moved

    async def recheck(self) -> object:
        """The landing's recheck after the rebase, with the fix's own new test in its work."""
        before = await write_workspace_tree(self.root)
        (self.root / "src.py").write_text("x = 2\n")
        (self.root / NEW_TEST).write_text(NEW_TEXT)
        return await self.verifier.check(
            self.task_id, before, str(self.root), Claim(NO_CONTEXT, proofs=(PROOF,))
        )

    @property
    def ran_before(self) -> list[tuple[str, ...]]:
        return [command for command in self.log.commands if command[: len(PYTEST)] == PYTEST]


@pytest.fixture
def fix(repo: Path) -> Fix:  # noqa: F811
    (repo / "tests").mkdir()
    commit_file(repo, "tests/test_old.py", "def test_old():\n    assert True\n", "old test")
    commit_file(repo, "src.py", "x = 1\n", "source")
    return Fix(repo)


async def test_a_fix_rechecked_after_its_landing_rebases_runs_only_its_own_new_test_on_the_new_base(
    fix: Fix,
) -> None:
    fix.start_run()
    moved = fix.rebase_onto({"src/g.py": "G = 1\n", "tests/test_g.py": "from src.g import G\n"})

    assert await fix.recheck() is None
    assert fix.ran_before == [(*PYTEST, NEW_TEST)]
    assert fix.checkouts.made == [(fix.fresh, moved)]
