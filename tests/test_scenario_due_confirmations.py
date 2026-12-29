import asyncio

from orbit.agent.domain.containers import ContainerSpec
from orbit.agent.domain.scenarios import approve_scenario
from orbit.agent.domain.verification import StepFailed, StepOutcome, StepPassed
from orbit.tracing import AttributeKey, SpanEventName, SpanName
from tests.agent_fakes import FakeStore, draw_seeds
from tests.scenario_helpers import MARKER, ScenarioSetRun
from tests.waiting import eventually

FAILED = StepFailed(f"E   AssertionError: {MARKER}", 1)
HIDDEN_FOLDER_TARGET = "/.orbit-hidden"


def is_hidden_step(spec: ContainerSpec) -> bool:
    return any(bind.target.endswith(HIDDEN_FOLDER_TARGET) for bind in spec.binds)


def list_hidden_envs(run: ScenarioSetRun[FakeStore]) -> list[dict[str, str]]:
    return [dict(spec.env) for _, spec in run.runtime.started if is_hidden_step(spec)]


async def fire_onto_due_confirmation(
    run: ScenarioSetRun[FakeStore], confirming: StepOutcome
) -> tuple[int, int]:
    run.draw_seed = draw_seeds(11, 22, 33, 44, 55)
    failing = await run.add()
    await run.scenarios.change(failing, approve_scenario)
    other = await run.add()
    run.series = {f"S{failing}": [FAILED, confirming]}
    run.gate = asyncio.Event()
    run.runs.fire("scenarios")
    await eventually(lambda: run.ran != [])
    run.halted = True
    run.gate.set()
    await run.ended(1)
    await run.fired(2)
    run.runs.fire("landing")
    await run.fired(3)
    run.halted = False
    run.firing.restart()
    await run.ended(2)
    return failing, other


def list_seeds_by_run(run: ScenarioSetRun[FakeStore]) -> list[list[str]]:
    seeds = [env["ORBIT_SCENARIO_SEED"] for env in list_hidden_envs(run)]
    return [sorted(seeds[:2]), sorted(seeds[2:])]


def flaky_ids(run: ScenarioSetRun[FakeStore]) -> list[object]:
    return [
        dict(event.attributes or {})[AttributeKey.SCENARIO_ID]
        for span in run.traced.spans(SpanName.CHECK_SET)
        for event in span.events
        if event.name == SpanEventName.SCENARIO_FLAKY
    ]


async def test_a_fire_taking_on_a_due_confirmation_keeps_its_seed_and_draws_one_for_others() -> (
    None
):
    run = ScenarioSetRun(FakeStore())

    failing, other = await fire_onto_due_confirmation(run, FAILED)

    assert run.firing.list_given_steps()[-1] == [f"S{failing}", f"S{other}"]
    assert list_seeds_by_run(run) == [["11", "22"], ["11", "33"]]


async def test_a_second_failure_of_a_fire_taking_on_its_due_confirmation_is_confirmed() -> None:
    run = ScenarioSetRun(FakeStore())

    failing, _ = await fire_onto_due_confirmation(run, FAILED)

    assert run.status(failing) == "failing"
    assert run.confirmed == [(failing,)]


async def test_a_pass_of_a_fire_taking_on_its_due_confirmation_is_the_confirmations_pass() -> None:
    run = ScenarioSetRun(FakeStore())

    failing, _ = await fire_onto_due_confirmation(run, StepPassed("ok"))

    assert run.status(failing) == "passing"
    assert flaky_ids(run) == [failing]
    assert run.confirmed == []
