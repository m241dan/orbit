from dataclasses import replace

from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.scenario_judging import ScenarioJudgement
from orbit.agent.domain.scenario_writing import REPAIRS_STOPPED
from orbit.agent.domain.scenarios import (
    ScenarioStatus,
    StoredScenario,
    approve_scenario,
    record_scenario_run,
)
from orbit.protocol import (
    ARBITER,
    CODER,
    SCENARIO_FIX_ORIGIN,
    ApproveScenarios,
    Notice,
    ScenarioChanged,
    TaskSpec,
    TaskState,
)
from tests.agent_fakes import FakeStore, FakeTree, Steps, session_for, verified
from tests.attach_fakes import OPEN
from tests.attach_fakes import workspace as host_over
from tests.connection_helpers import joined, received, say
from tests.scenario_helpers import SCENARIO

OPEN_SCENARIO = replace(SCENARIO, session_id=OPEN)
WORDS = "A login with an expired token is let in; it should be refused."
FIX_PROMPT = "Make S1's behaviour hold: A late login is refused\n\nFix it."


def roles_of(host: WorkspaceHost, role: str) -> list[TaskState]:
    return [state for state in host._board.tasks if state.task.role == role]


def record_failure(stored: StoredScenario) -> StoredScenario:
    return record_scenario_run(stored, "failed")


async def add_draft(host: WorkspaceHost, status: ScenarioStatus) -> int:
    added = await host.scenarios.add(OPEN_SCENARIO)
    assert isinstance(added, StoredScenario)
    if status == "failing":
        await host.scenarios.change(added.id, record_failure)
    return added.id


async def approve(host: WorkspaceHost, *ids: int) -> None:
    connection = await joined(host, "owner", read=True)
    await say(connection, "approve", ApproveScenarios(scenario_ids=ids))
    await received(connection)


async def test_approving_a_failing_draft_queues_one_arbiter_and_a_passing_one_none() -> None:
    host = host_over(FakeStore())
    failing = await add_draft(host, "failing")
    waiting = await add_draft(host, "waiting")

    await approve(host, failing, waiting)
    await approve(host, failing)
    await host.close()

    [arbiter] = roles_of(host, ARBITER)
    assert arbiter.task.prompt.startswith("Judge hidden scenario S1: A late login is refused")


async def test_the_hosts_judging_caps_fixes_at_the_verification_setting() -> None:
    host, _, _ = session_for(
        tree=FakeTree(),
        store=FakeStore(),
        verification=verified(Steps(), fallback_fixes=2),
    )
    host.start_background()
    added = await host.scenarios.add(replace(SCENARIO, session_id="session-1"))
    assert isinstance(added, StoredScenario)
    await host.scenarios.change(added.id, approve_scenario)
    await host.scenarios.change(added.id, record_failure)
    judge = host._desk.judge_scenario
    assert judge is not None
    connection = await joined(host, "owner", read=True)
    await received(connection)

    for _ in range(4):
        await judge(ScenarioJudgement(added.id, "code", WORDS))
        for fix in roles_of(host, CODER):
            host._board.finish(fix.id, "completed", SCENARIO.at)

    notices = [event for event in await received(connection) if isinstance(event, Notice)]
    await host.close()
    assert len(roles_of(host, CODER)) == 2
    assert [notice.message.startswith("S1 still fails after 2 fixes") for notice in notices] == [
        True
    ]


async def test_the_hosts_scenarios_go_out_with_the_verification_settings_fix_limit() -> None:
    host, _, _ = session_for(
        tree=FakeTree(),
        store=FakeStore(),
        verification=verified(Steps(), fallback_fixes=5),
    )
    connection = await joined(host, "owner", read=True)
    await received(connection)

    await host.scenarios.add(replace(SCENARIO, session_id="session-1"))

    [changed] = [
        event for event in await received(connection) if isinstance(event, ScenarioChanged)
    ]
    [shown] = host.scenarios.snapshot
    await host.close()
    assert (changed.fix_limit, shown.fix_limit, changed.write_limit) == (5, 5, 3)


async def test_the_hosts_repairs_save_why_orbit_stopped_repairing_a_scenario() -> None:
    host, _, _ = session_for(tree=FakeTree(), store=FakeStore(), verification=verified(Steps()))
    added = await host.scenarios.add(replace(SCENARIO, session_id="session-1", write_attempts=3))
    assert isinstance(added, StoredScenario)
    await host.scenarios.change(added.id, approve_scenario)
    await host.scenarios.change(added.id, record_failure)
    judge = host._desk.judge_scenario
    assert judge is not None

    await judge(ScenarioJudgement(added.id, "scenario", WORDS))

    stored = host.scenarios.find(added.id)
    await host.close()
    assert stored is not None and stored.scenario.stopped == REPAIRS_STOPPED


async def test_a_fix_landing_through_the_hosts_triggers_leaves_its_scenario_waiting() -> None:
    host = host_over(FakeStore())
    scenario_id = await add_draft(host, "failing")
    task_id = host._board.add(TaskSpec(prompt=FIX_PROMPT, role=CODER))
    state = host._board.get(task_id).model_copy(
        update={"origin": SCENARIO_FIX_ORIGIN, "status": "completed"}
    )

    await host._triggers.landed(state, "abc123")
    await host.close()

    stored = host.scenarios.find(scenario_id)
    assert stored is not None and stored.scenario.status == "waiting"


async def test_the_hosts_confirmed_failures_reach_its_arbiter() -> None:
    host = host_over(FakeStore())
    scenario_id = await add_draft(host, "failing")
    await host.scenarios.change(scenario_id, approve_scenario)

    await host._scenario_runs._confirmed([scenario_id])
    await host.close()

    assert len(roles_of(host, ARBITER)) == 1


async def test_the_hosts_scenarios_tell_its_judging_a_held_failure_is_over() -> None:
    host, _, _ = session_for(
        tree=FakeTree(),
        store=FakeStore(),
        verification=verified(Steps(), fallback_fixes=0),
    )
    added = await host.scenarios.add(replace(SCENARIO, session_id="session-1"))
    assert isinstance(added, StoredScenario)
    await host.scenarios.change(added.id, approve_scenario)
    await host.scenarios.change(added.id, record_failure)
    judge = host._desk.judge_scenario
    assert judge is not None
    await judge(ScenarioJudgement(added.id, "code", WORDS))
    await host.scenarios.change(added.id, lambda stored: record_scenario_run(stored, "passed"))
    await host.scenarios.change(added.id, record_failure)

    await host._scenario_runs._confirmed([added.id])
    await host.close()

    assert len(roles_of(host, ARBITER)) == 1


async def test_the_hosts_scenarios_tell_its_judging_a_failure_ended_in_a_run_is_over() -> None:
    host, _, _ = session_for(
        tree=FakeTree(),
        store=FakeStore(),
        verification=verified(Steps(), fallback_fixes=0),
    )
    added = await host.scenarios.add(replace(SCENARIO, session_id="session-1"))
    assert isinstance(added, StoredScenario)
    await host.scenarios.change(added.id, approve_scenario)
    await host.scenarios.change(added.id, record_failure)
    judge = host._desk.judge_scenario
    assert judge is not None
    await judge(ScenarioJudgement(added.id, "code", WORDS))
    await host.scenarios.change_many(
        {added.id: lambda stored: record_scenario_run(stored, "passed")}
    )
    await host.scenarios.change(added.id, record_failure)

    await host._scenario_runs._confirmed([added.id])
    await host.close()

    assert len(roles_of(host, ARBITER)) == 1
