from dataclasses import replace

from orbit.agent.application.ports import Reply
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.merge_holds import (
    FindingHold,
    word_finding_held,
    word_finding_rechecked,
    word_finding_resumed,
    word_unchecked,
)
from orbit.agent.domain.tools import VERIFY_FINDING
from orbit.execution import ignore_awaited
from orbit.protocol import BUGS_REVIEWER, RunTasks, TurnEndReason
from tests.agent_fakes import Call, Script, errs, holds_of, lane_of, send, start, turns_of
from tests.lens_sessions import (
    CRASH,
    ROLES_WITH_LENSES,
    Act,
    Cast,
    finds,
    held_session,
    titled,
)
from tests.merge_hold_helpers import Seen
from tests.waiting import eventually

HELD = word_finding_held(FindingHold(BUGS_REVIEWER, "c1", "Fix the crash", "", None), "queued")
UNCHECKED = word_unchecked(BUGS_REVIEWER)
RECHECKED = word_finding_rechecked(BUGS_REVIEWER)
RESUMED = word_finding_resumed(BUGS_REVIEWER)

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


def verifies_crash(replies: list[Reply]) -> Act:
    async def act(call: Call) -> None:
        replies.append(
            await call(VERIFY_FINDING, id="F1", verdict="resolved", note="It's fixed now.")
        )

    return act


def files_proven(sessions: list[WorkspaceHost]) -> Script:
    """A merge pass filing the crash into a blocking fix, its finding proven as a prover would
    have left it."""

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


async def test_a_proven_findings_errored_fix_rerun_lifts_its_hold_once_its_lens_verifies_it() -> (
    None
):
    replies: list[Reply] = []
    sessions: list[WorkspaceHost] = []
    cast = Cast(
        {
            "Add A": [ignore_awaited],
            "as bugs-reviewer": [finds(CRASH), verifies_crash(replies), finds()],
            "as tests-reviewer": [finds(), finds(), finds()],
            "Please fix the crash": [errs, ignore_awaited],
        }
    )
    session = held_session(cast, files_proven(sessions), roles=VERIFYING_ROLES)
    sessions.append(session)
    seen = Seen(session)
    await start(session, "Add A.")
    await eventually(lambda: UNCHECKED in seen.notices())
    [fix] = titled(session, "Fix the crash")
    assert fix.status == "error"
    held = holds_of(session)
    assert held is not None
    assert [getattr(hold, "proof", None) for hold in held.holds] == ["proven"]
    await eventually(lambda: not turns_of(session).running)
    await send(session, RunTasks())
    await eventually(lambda: RESUMED in seen.notices() or seen.notices().count(UNCHECKED) == 2)
    holds = holds_of(session)
    seen.close()
    await session.close()

    assert replies and not replies[0].is_error, replies
    assert seen.notices() == [HELD, UNCHECKED, RECHECKED, RESUMED]
    assert holds is not None and not holds.held
