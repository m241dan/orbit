import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any

from orbit.agent.application.ports import Reply
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.reviews import ReviewLimits
from orbit.agent.domain.tools import (
    COMPLETE_TASK,
    DISMISS_FINDING,
    GET_TASK,
    GIVE_UP,
    REPORT_PROGRESS,
    SUGGEST_TASK,
    VERIFY_FINDING,
)
from orbit.agent.domain.triggers import Trigger
from orbit.protocol import BUGS_REVIEWER, REVIEWER, TaskState, TurnEndReason
from tests.agent_fakes import (
    LINT,
    ROLES,
    TRIGGERS,
    Call,
    Script,
    board_of,
    build_lens,
    checking,
    lane_of,
    session_for,
    with_orbit_tools,
    work_lane_of,
)
from tests.merge_hold_helpers import LandingTree, SetSteps

TESTS = "tests-reviewer"
MERGE_TOOLS = (GET_TASK, COMPLETE_TASK, REPORT_PROGRESS, GIVE_UP, SUGGEST_TASK, DISMISS_FINDING)


ROLES_WITH_LENSES = {
    **ROLES,
    BUGS_REVIEWER: build_lens(blocking=True),
    TESTS: build_lens(blocking=False),
    REVIEWER: with_orbit_tools(ROLES[REVIEWER], MERGE_TOOLS),
}


VERIFYING_ROLES = {
    **ROLES_WITH_LENSES,
    BUGS_REVIEWER: ROLES_WITH_LENSES[BUGS_REVIEWER].model_copy(
        update={
            "tools": ROLES_WITH_LENSES[BUGS_REVIEWER].tools.model_copy(
                update={"orbit": (*ROLES_WITH_LENSES[BUGS_REVIEWER].tools.orbit, VERIFY_FINDING)}
            )
        }
    ),
}


def lens_trigger(role: str, **options: Any) -> Trigger:
    prompt = f"Look at {{commit}} as {role}."
    return Trigger(on="task_landed", role=role, prompt=prompt, guards=("review-rounds",), **options)


OFF = {
    name: TRIGGERS[name].model_copy(update={"enabled": False}) for name in ("review", "merge-pass")
}
LENS_TRIGGERS = {
    **TRIGGERS,
    **OFF,
    "bugs": lens_trigger(BUGS_REVIEWER),
    "tests": lens_trigger(TESTS),
    "merge": Trigger(
        on="reviews_finished",
        role=REVIEWER,
        prompt="{title}\n\n{findings}",
        when={"findings": "some"},
    ),
}

Act = Callable[[Call], Awaitable[TurnEndReason | None]]


class Cast:
    """Agents acting on their tasks by prompt, whichever lane launches them first: each fetches
    its task, noting it in ``briefs``, and plays the next act of the first cue among ``acts`` its
    prompt holds with acts left, then claims it done, unless the act ends the turn itself by
    returning how."""

    def __init__(self, acts: dict[str, list[Act]]) -> None:
        self.acts = {cue: list(each) for cue, each in acts.items()}
        self.briefs: list[str] = []

    async def __call__(self, call: Call) -> TurnEndReason:
        brief = (await call("get_task")).text
        self.briefs.append(brief)
        cue = next(cue for cue, acts in self.acts.items() if cue in brief and acts)
        ended = await self.acts[cue].pop(0)(call)
        if ended is not None:
            return ended
        await call("complete_task", summary="done")
        return "completed"


def finds(*findings: tuple[str, str], gate: asyncio.Event | None = None) -> Act:
    """A lens reporting ``findings``, each a title and severity, once ``gate``, if any, is
    set."""

    async def act(call: Call) -> None:
        if gate is not None:
            await gate.wait()
        for title, severity in findings:
            await call("report_finding", title=title, body="Why.", severity=severity, kind="other")

    return act


def files(*filings: tuple[str, str, str], replies: list[Reply] | None = None) -> Script:
    async def merge(call: Call) -> TurnEndReason:
        await call("get_task")
        for title, finding, severity in filings:
            prompt = f"Please {title.lower()}."
            reply = await call(
                "suggest_task", title=title, prompt=prompt, findings=[finding], severity=severity
            )
            if replies is not None:
                replies.append(reply)
                if reply.is_error:
                    await call("dismiss_finding", finding=finding, reason="Refused.")
        await call("complete_task", summary="Merged")
        return "completed"

    return merge


def files_proven(sessions: list[WorkspaceHost]) -> Script:
    async def merge(call: Call) -> TurnEndReason:
        await call("get_task")
        lane = lane_of(sessions[0])
        lane._group_by_batch = {
            batch: replace(
                group,
                findings=tuple(replace(finding, proof="proven") for finding in group.findings),
            )
            for batch, group in lane._group_by_batch.items()
        }
        await call(
            "suggest_task",
            title="Fix the crash",
            prompt="Please fix the crash.",
            findings=["F1"],
            severity="blocking",
        )
        await call("complete_task", summary="Merged")
        return "completed"

    return merge


def status(session: WorkspaceHost, task_id: str) -> str:
    return board_of(session).get(task_id).status


def held_session(
    cast: Cast,
    *merges: Script,
    fallback_fixes: int = 3,
    tree: LandingTree | None = None,
    **options: Any,
) -> WorkspaceHost:
    defaults: dict[str, Any] = {
        "roles": ROLES_WITH_LENSES,
        "triggers": LENS_TRIGGERS,
        "review_limits": ReviewLimits(rounds=3),
    }
    verification = checking(
        (LINT,), options.pop("steps", SetSteps()), fallback_fixes=fallback_fixes
    )
    session, _, _ = session_for(
        *[cast] * 20,
        reviewers=merges,
        verification=verification,
        tree=tree or LandingTree(),
        review=True,
        **(defaults | options),
    )
    return session


CRASH = ("Crash on empty input", "blocking")
NO_TEST = ("No test for it", "normal")


def titled(session: WorkspaceHost, title: str) -> list[TaskState]:
    return [state for state in board_of(session).tasks if state.task.prompt.startswith(title)]


def waiting(session: WorkspaceHost) -> tuple[str, ...]:
    work = work_lane_of(session)
    assert work is not None
    return work.waiting_to_merge
