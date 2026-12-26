from orbit.agent.application.landing import Lander, Landing
from orbit.agent.application.ports import Merge
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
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
    lander = Lander(tree, verifier, seen, None, binds)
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
