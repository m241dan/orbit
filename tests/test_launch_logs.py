"""Each launch an agent is handed, a task's run or a planner's turn, sent as an
``orbit.agent.launch`` log record under the agent's process span, with what it was told."""

import asyncio
import json
from collections.abc import Mapping
from typing import Any

from opentelemetry.sdk._logs import ReadableLogRecord
from opentelemetry.sdk.trace import ReadableSpan

from orbit.agent import ControlPlane, PlaneParts
from orbit.agent.application.agent_trace import PROCESS_SPAN
from orbit.agent.application.content_trace import LAUNCH_RECORD
from orbit.agent.application.ports import AgentLaunch
from orbit.agent.domain.layers import PACKAGE
from orbit.agent.domain.skills import Skill, SkillFile, SkillLibrary
from orbit.protocol import CODER, PLANNER, AgentStarted, SendMessage
from tests.agent_fakes import (
    ROLES,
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
from tests.telemetry_helpers import Traced


def skill(name: str) -> Skill:
    """The skill ``name``, whose body and only file name it."""
    files = {"SKILL.md": SkillFile(text=name, layer=PACKAGE, location=f"/s/{name}/SKILL.md")}
    return Skill(name=name, description=f"{name}.", body=f"Be {name}.\n", files=files)


LIBRARY = SkillLibrary(skills={name: skill(name) for name in ("code-style", "security")})
"""The skills a coder is given by its role."""


def attributes(record: ReadableLogRecord) -> Mapping[str, Any]:
    return record.log_record.attributes or {}


def body(record: ReadableLogRecord) -> Any:
    return json.loads(str(record.log_record.body))


def ids(span: ReadableSpan) -> tuple[int, int]:
    """``span``'s trace and span id."""
    assert span.context is not None
    return span.context.trace_id, span.context.span_id


def record_ids(record: ReadableLogRecord) -> tuple[int | None, int | None]:
    return record.log_record.trace_id, record.log_record.span_id


def told(launch: AgentLaunch, skills: list[str]) -> dict[str, Any]:
    """The body of the record of ``launch``, delivering ``skills``."""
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
    [process] = traced.spans(PROCESS_SPAN)
    [record] = traced.records(LAUNCH_RECORD)
    assert body(record) == told(launch, ["code-style", "security"])
    assert f"You are {started.agent_id}" in body(record)["prompt"]
    assert "Be security." in body(record)["instructions"]
    assert dict(attributes(record)) == {
        "orbit.agent.id": started.agent_id,
        "orbit.task.id": started.task_id,
        "orbit.role": CODER,
        "orbit.runtime": "claude",
        "orbit.workspace.id": session.workspace_id,
        "orbit.session.id": launch.session_id,
    }
    assert record_ids(record) == ids(process)


async def test_each_planner_turn_is_a_launch_record_with_its_prompt_and_no_task() -> None:
    traced = Traced()
    host, _, launcher = session_for(telemetry=traced.telemetry)
    plane = ControlPlane([host], parts=PlaneParts(telemetry=traced.telemetry))
    launcher.planner_turns = [proposes_two, proposes_two]
    await send(plane, SendMessage(agent=PLANNER, text="Plan."))
    await events_until(plane, idle("planner"))
    await send(plane, SendMessage(agent=PLANNER, text="Again."))
    await events_until(plane, idle("planner"))
    await close(plane)

    first, second = traced.records(LAUNCH_RECORD)
    processes = sorted(traced.spans(PROCESS_SPAN), key=lambda span: span.start_time or 0)
    assert [body(first)["prompt"], body(second)["prompt"]] == [
        launch.prompt for launch in launcher.launches
    ]
    assert "Plan." in body(first)["prompt"]
    assert "Again." in body(second)["prompt"]
    assert [record_ids(first), record_ids(second)] == [ids(process) for process in processes]
    assert {attributes(first)["orbit.role"], attributes(second)["orbit.role"]} == {PLANNER}
    assert "orbit.task.id" not in {**attributes(first), **attributes(second)}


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
    [record] = traced.records(LAUNCH_RECORD)
    assert attributes(record)["orbit.runtime"] == "kiro"
    assert body(record)["prompt"] == launch.prompt
