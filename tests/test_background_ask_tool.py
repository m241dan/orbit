from datetime import timedelta
from typing import Any

import pytest

from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.ports import Reply
from orbit.agent.application.verifier import Verification
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.background_tests import (
    BACKGROUND_OFF_ANSWER,
    BACKGROUND_TESTS_OFF,
    NotInUse,
    StartAsk,
    word_ask_accepted,
    word_asked_started,
)
from orbit.protocol import (
    STARTUP_TASK,
    Notice,
    Settings,
    TaskSpec,
    TurnEndReason,
)
from tests.agent_fakes import (
    ROLES,
    ROOMY_HABITAT,
    STEP,
    Call,
    Script,
    SeenLine,
    plan,
    run,
    served,
    session_for,
    steps_chat,
    with_orbit_tools,
)
from tests.background_fakes import HeldBackground, background_set
from tests.waiting import eventually

FUZZ_OFF = background_set("fuzz", "off")


def asks(replies: list[Reply], **arguments: Any) -> Script:
    async def script(call: Call) -> TurnEndReason:
        replies.append(await call("run_background_tests", **arguments))
        return "completed"

    return script


def idle_host(
    steps: HeldBackground, monkeypatch: pytest.MonkeyPatch, *turns: Script
) -> WorkspaceHost:
    """A workspace not in use, with the background set fuzz switched off, its steps run by
    ``steps`` and its planner playing ``turns``."""
    host, _, launcher = session_for(
        verification=Verification(steps),
        sets=(FUZZ_OFF,),
        task_checks=(STEP,),
        workspace="/src/a",
        workspace_id="a",
    )
    monkeypatch.setattr(host, "find_use_state", NotInUse)
    launcher.planner_turns = list(turns)
    return host


def served_roomy(host: WorkspaceHost) -> ControlPlane:
    return served(host, parts=PlaneParts(habitat=ROOMY_HABITAT))


async def test_the_planner_asking_for_a_switched_off_set_starts_its_round(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    steps = HeldBackground("Fuzz")
    replies: list[Reply] = []
    host = idle_host(steps, monkeypatch, asks(replies, sets=["fuzz"]))
    plane = served_roomy(host)
    await plane.start()

    events = await plan(host, "Fuzz it overnight.")
    await eventually(lambda: steps.started == ["Fuzz"])
    agents = host.background_tests.find_agents("a")
    await plane.close()

    assert replies == [Reply(word_ask_accepted(StartAsk(("fuzz",), timedelta(hours=8))))]
    assert [(agent.agent_id, agent.role, agent.task_id) for agent in agents] == [
        ("background-fuzz", "checker", STARTUP_TASK)
    ]
    assert Notice(message=word_asked_started(["fuzz"], timedelta(hours=8))) in events


async def test_the_planners_hours_reach_the_run_it_starts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    steps = HeldBackground("Fuzz")
    replies: list[Reply] = []
    host = idle_host(steps, monkeypatch, asks(replies, sets=["fuzz"], hours=2))
    plane = served_roomy(host)
    await plane.start()

    events = await plan(host, "Fuzz it for two hours.")
    await eventually(lambda: steps.started == ["Fuzz"])
    await plane.close()

    assert replies == [Reply(word_ask_accepted(StartAsk(("fuzz",), timedelta(hours=2))))]
    assert Notice(message=word_asked_started(["fuzz"], timedelta(hours=2))) in events


async def test_the_planner_asking_for_no_hours_stops_the_round_going(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    steps = HeldBackground("Fuzz")
    replies: list[Reply] = []
    host = idle_host(
        steps,
        monkeypatch,
        asks(replies, sets=["fuzz"], hours=2),
        asks(replies, sets=["fuzz"], hours=0),
    )
    plane = served_roomy(host)
    await plane.start()

    await plan(host, "Fuzz it for two hours.")
    await eventually(lambda: steps.started == ["Fuzz"])
    await plan(host, "Stop fuzzing.")
    await eventually(lambda: steps.cancelled == ["Fuzz"])
    await plane.close()

    assert replies[1] == Reply("Stopped fuzz.")


async def test_a_turned_off_plane_refuses_the_planners_ask(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    steps = HeldBackground("Fuzz")
    replies: list[Reply] = []
    host = idle_host(steps, monkeypatch, asks(replies, sets=["fuzz"], hours=1))
    plane = served_roomy(host)
    plane.turn_off_background_tests()
    await plane.start()

    await plan(host, "Fuzz it.")
    await plane.close()

    assert replies == [Reply(BACKGROUND_TESTS_OFF, is_error=True)]
    assert steps.started == []


async def test_a_coder_cant_ask_for_background_tests() -> None:
    replies: list[Reply] = []

    async def codes(call: Call) -> TurnEndReason:
        await call("get_task")
        replies.append(await call("run_background_tests", sets=["fuzz"]))
        return "completed"

    host, _, _ = session_for(codes, sets=(FUZZ_OFF,))
    await run(host, TaskSpec(prompt="Add a flag."))
    await host.close()

    assert replies == [Reply("Your role (coder) can't use run_background_tests.", is_error=True)]


async def test_a_planner_whose_desk_no_host_serves_is_refused_as_when_turned_off() -> None:
    replies: list[Reply] = []
    chat, _, _ = steps_chat(asks(replies, sets=["fuzz"]))

    async for _ in chat.run_turn("turn", "Fuzz it.", Settings(), SeenLine()):
        pass

    assert replies == [Reply(BACKGROUND_TESTS_OFF, is_error=True)]


async def test_another_conversational_role_granted_the_tool_cant_use_it() -> None:
    replies: list[Reply] = []
    experimenter = with_orbit_tools(ROLES["experimenter"], ("run_background_tests",))
    roles = {**ROLES, "experimenter": experimenter}
    chat, _, _ = steps_chat(asks(replies, sets=["fuzz"]), roles=roles, role="experimenter")

    async for _ in chat.run_turn("turn", "Fuzz it.", Settings(), SeenLine()):
        pass

    assert replies == [
        Reply("Your role (experimenter) can't use run_background_tests.", is_error=True)
    ]


def test_a_host_no_plane_serves_refuses_as_when_turned_off() -> None:
    host, _, _ = session_for(sets=(FUZZ_OFF,))

    assert host.background_tests.ask(host, ["fuzz"], timedelta(hours=1)) == BACKGROUND_OFF_ANSWER
