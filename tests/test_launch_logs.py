import asyncio
import json
from typing import Any

from opentelemetry.sdk._logs import ReadableLogRecord

from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.ports import AgentLaunch
from orbit.agent.domain.layers import PACKAGE
from orbit.agent.domain.skills import Skill, SkillFile, SkillLibrary
from orbit.protocol import CODER, PLANNER, AgentStarted, SendMessage
from orbit.tracing import RecordName, SpanName
from tests.agent_fakes import (
    ROLES,
    ROOMY_HABITAT,
    FakeHost,
    ScriptedLauncher,
    claims_done,
    close,
    events_until,
    idle,
    proposes_two,
    run,
    send,
    session_for,
)
from tests.telemetry_helpers import Traced, read_record_attributes, read_record_ids, read_span_ids


def skill(name: str) -> Skill:
    files = {"SKILL.md": SkillFile(text=name, layer=PACKAGE, location=f"/s/{name}/SKILL.md")}
    return Skill(name=name, description=f"{name}.", body=f"Be {name}.\n", files=files)


LIBRARY = SkillLibrary(skills={name: skill(name) for name in ("code-style", "security")})


def body(record: ReadableLogRecord) -> Any:
    return json.loads(str(record.log_record.body))


def told(launch: AgentLaunch, skills: list[str]) -> dict[str, Any]:
    return {
        "prompt": launch.prompt,
        "instructions": launch.instructions,
        "model": launch.settings.model,
        "effort": launch.settings.effort,
        "workspace_level": launch.settings.workspace_level,
        "web": launch.settings.web,
        "skills": skills,
        "tools": list(launch.tools),
    }


async def test_a_coders_run_is_one_launch_record_under_its_process() -> None:
    traced = Traced()
    session, _, launcher = session_for(
        claims_done, telemetry=traced.telemetry, skill_library=LIBRARY
    )
    events = await asyncio.wait_for(run(session), 5)
    await close(session)

    [started] = [e for e in events if isinstance(e, AgentStarted)]
    [launch] = launcher.launches
    [process] = traced.spans(SpanName.AGENT_PROCESS)
    [record] = traced.records(RecordName.AGENT_LAUNCH)
    assert body(record) == told(launch, ["code-style", "security"])
    assert f"You are {started.agent_id}" in body(record)["prompt"]
    assert "Be security." in body(record)["instructions"]
    assert dict(read_record_attributes(record)) == {
        "orbit.agent.id": started.agent_id,
        "orbit.task.id": started.task_id,
        "orbit.role": CODER,
        "orbit.runtime": "claude",
        "orbit.workspace.id": session.workspace_id,
        "orbit.session.id": launch.session_id,
    }
    assert read_record_ids(record) == read_span_ids(process)


async def test_each_planner_turn_is_a_launch_record_with_its_prompt_and_no_task() -> None:
    traced = Traced()
    host, _, launcher = session_for(telemetry=traced.telemetry)
    plane = ControlPlane(
        [host], parts=PlaneParts(telemetry=traced.telemetry, habitat=ROOMY_HABITAT)
    )
    launcher.planner_turns = [proposes_two, proposes_two]
    await send(plane, SendMessage(agent=PLANNER, text="Plan."))
    await events_until(plane, idle("planner"))
    await send(plane, SendMessage(agent=PLANNER, text="Again."))
    await events_until(plane, idle("planner"))
    await close(plane)

    first, second = traced.records(RecordName.AGENT_LAUNCH)
    processes = sorted(traced.spans(SpanName.AGENT_PROCESS), key=lambda span: span.start_time or 0)
    assert [body(first)["prompt"], body(second)["prompt"]] == [
        launch.prompt for launch in launcher.launches
    ]
    assert "Plan." in body(first)["prompt"]
    assert "Again." in body(second)["prompt"]
    assert [read_record_ids(first), read_record_ids(second)] == [
        read_span_ids(process) for process in processes
    ]
    assert {
        read_record_attributes(first)["orbit.role"],
        read_record_attributes(second)["orbit.role"],
    } == {PLANNER}
    assert "orbit.task.id" not in {
        **read_record_attributes(first),
        **read_record_attributes(second),
    }


async def test_a_kiro_roles_launch_record_names_its_runtime() -> None:
    traced = Traced()
    kiro = ScriptedLauncher(FakeHost(), claims_done)
    roles = {**ROLES, CODER: ROLES[CODER].model_copy(update={"runtime": "kiro"})}
    session, _, _ = session_for(
        telemetry=traced.telemetry, host=kiro.host, roles=roles, launchers={"kiro": kiro}
    )
    await asyncio.wait_for(run(session), 5)
    await close(session)

    [launch] = kiro.launches
    [record] = traced.records(RecordName.AGENT_LAUNCH)
    assert read_record_attributes(record)["orbit.runtime"] == "kiro"
    assert body(record)["prompt"] == launch.prompt
