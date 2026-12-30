from datetime import UTC, datetime

import pytest

from orbit.agent.application.landing import Lander, Landing, Rechecks, RecheckUnmade
from orbit.agent.application.ports import Merge, SpecCopyFailed, StoreFailed, TreeFailed
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.proofs import Proof, StoredProof
from orbit.execution import ignore_change
from orbit.protocol import TaskSpec
from tests.agent_fakes import STEP, FakeTree, RecheckBinds, Steps, verified, verifier_of
from tests.history_tree import ROOT
from tests.keeper_fakes import Published


async def land(tree: FakeTree, steps: Steps | None, binds: RecheckBinds) -> Landing:
    seen = Published()
    tasks = Tasks(TaskBoard(), seen)
    task_id = tasks.board.add(TaskSpec(prompt="Add a flag."))
    await tree.prepare(False)
    verifier = None if steps is None else verifier_of(verified(steps), tasks, seen)
    lander = Lander(tree, Rechecks(verifier, binds, ignore_change), seen, None)
    return await lander.land(task_id, "Add a flag", ROOT, "c0")


async def test_a_landing_that_isnt_rebased_makes_no_recheck_binds() -> None:
    binds = RecheckBinds()

    landed = await land(FakeTree(), Steps(), binds)

    assert landed.result == "merged"
    assert binds.entered == []


async def test_a_rebased_landing_rechecks_its_checkout_holding_binds_made_for_it() -> None:
    binds, steps = RecheckBinds(), Steps(True)

    landed = await land(FakeTree(Merge("rebased")), steps, binds)

    assert landed.result == "merged"
    assert steps.runs == [STEP.name]
    assert binds.entered == binds.left == [ROOT]
    assert binds.beneath == ["kept"]


async def test_a_rebased_landing_failing_its_recheck_lets_go_of_its_binds() -> None:
    binds = RecheckBinds()

    landed = await land(FakeTree(Merge("rebased")), Steps(False), binds)

    assert landed.failure is not None
    assert binds.entered == binds.left == [ROOT]


async def test_a_rebased_landing_of_an_unverified_role_makes_no_recheck_binds() -> None:
    binds = RecheckBinds()

    landed = await land(FakeTree(Merge("rebased")), None, binds)

    assert landed.result == "merged"
    assert binds.entered == []


PROOF = Proof(
    session_id="s1",
    batch="batch-1",
    finding="F1",
    commit="c1",
    kind="test",
    files={"spec/bug-regression/test_parse.py": "def test_parse(): ...\n"},
    command=("uv", "run", "pytest", "spec/bug-regression/test_parse.py"),
    place=None,
    note="",
    output="1 failed",
    at=datetime(2026, 3, 14, tzinfo=UTC),
)


async def test_a_rebased_landing_runs_the_proofs_its_recheck_holds_before_its_checks() -> None:
    binds, steps = RecheckBinds(proofs=(StoredProof(1, PROOF),)), Steps(True, True)

    landed = await land(FakeTree(Merge("rebased")), steps, binds)

    assert landed.result == "merged"
    assert steps.runs == ["Proof F1 of batch-1", STEP.name]


async def test_a_rebased_landing_whose_proof_fails_again_isnt_merged() -> None:
    binds, steps = RecheckBinds(proofs=(StoredProof(1, PROOF),)), Steps(False)

    landed = await land(FakeTree(Merge("rebased")), steps, binds)

    assert landed.merged is None
    assert landed.failure is not None
    assert steps.runs == ["Proof F1 of batch-1"]


@pytest.mark.parametrize(
    "failure",
    [SpecCopyFailed("disk full"), TreeFailed("disk full"), StoreFailed("disk full")],
    ids=["copy", "tree", "store"],
)
async def test_a_rebased_landing_whose_recheck_copy_cant_be_made_fails_keeping_its_work(
    failure: Exception,
) -> None:
    tree, steps = FakeTree(Merge("rebased")), Steps(True)

    landed = await land(tree, steps, RecheckBinds(failure=failure))

    assert landed.merged is None
    assert isinstance(landed.failure, RecheckUnmade)
    assert "copy of the spec folder" in landed.failure.reason
    assert "disk full" in landed.failure.reason
    assert tree.branch in landed.failure.reason
    assert tree.commits == ["Add a flag"]
    assert steps.runs == []
