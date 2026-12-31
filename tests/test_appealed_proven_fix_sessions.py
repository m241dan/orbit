from dataclasses import dataclass, field
from datetime import UTC, datetime

from orbit.agent.application.ports import ContainerPlace, Reply
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.finding_verdicts import OWN_FINDINGS_HEADING, RETIRED_PROOF
from orbit.agent.domain.merge_holds import AnyHold, word_finding_resumed, word_unchecked
from orbit.agent.domain.proofs import Proof
from orbit.agent.domain.reviews import ReviewLimits
from orbit.agent.domain.template_variables import OWN_FINDINGS
from orbit.agent.domain.tools import ANSWER_APPEAL, APPEAL_SPEC, VERIFY_FINDING
from orbit.agent.domain.verification import StepFailed, StepOutcome, VerificationStep
from orbit.execution import ignore_awaited
from orbit.protocol import BUGS_REVIEWER, TaskStatus, TurnEndReason
from tests.agent_fakes import (
    LINT,
    Call,
    FakeStore,
    Script,
    checking,
    holds_of,
    lane_of,
    session_for,
    start,
    turns_of,
)
from tests.lens_sessions import (
    CRASH,
    LENS_TRIGGERS,
    VERIFYING_ROLES,
    Act,
    Cast,
    files_proven,
    finds,
    titled,
)
from tests.merge_hold_helpers import LandingTree, Seen, SetSteps
from tests.waiting import eventually

TEST_FILE = "spec/bug-regression/test_crash.py"
REMOVE_NOTE = "Its hidden variant asserts the old behaviour."
RESUMED = word_finding_resumed(BUGS_REVIEWER)
UNCHECKED = word_unchecked(BUGS_REVIEWER)
BRIEFING_TRIGGERS = {
    **LENS_TRIGGERS,
    "bugs": LENS_TRIGGERS["bugs"].model_copy(
        update={"prompt": f"Look at {{commit}} as {BUGS_REVIEWER}.\n\n{{{OWN_FINDINGS}}}"}
    ),
}


class FailingProofOnce(SetSteps):
    """A step runner failing the first run of a proof's step, so the fix's coder runs, and
    otherwise running as :class:`SetSteps` does."""

    def __init__(self) -> None:
        super().__init__()
        self.failed = False

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        if step.name.startswith("Proof F1") and not self.failed:
            self.failed = True
            return StepFailed("1 failed", 1)
        return await super().__call__(step, root, place)


@dataclass
class Flow:
    """A proven finding's fix whose proof's test is appealed and removed while it runs: the
    replies to the appeal, its answer and the lens's verdicts, the session and its store; when
    ``forget_group``, the filing batch's review group is out of memory while the answer is
    given."""

    forget_group: bool = False
    verdicts: list[Reply] = field(default_factory=list)
    appealed: list[Reply] = field(default_factory=list)
    answered: list[Reply] = field(default_factory=list)
    sessions: list[WorkspaceHost] = field(default_factory=list)
    store: FakeStore = field(default_factory=FakeStore)


def find_filing(session: WorkspaceHost) -> tuple[str, str]:
    [(batch, commit)] = [
        (batch, group.job.commits[0])
        for batch, group in lane_of(session)._group_by_batch.items()
        if any(finding.id == "F1" for finding in group.findings)
    ]
    return batch, commit


def build_proof(batch: str, commit: str) -> Proof:
    return Proof(
        session_id="session-1",
        batch=batch,
        finding="F1",
        commit=commit,
        kind="test",
        files={TEST_FILE: "def test_crash():\n    assert parse('') == 3\n"},
        command=("uv", "run", "pytest", TEST_FILE),
        place=None,
        note="Why.",
        output="1 failed",
        at=datetime(2026, 12, 31, tzinfo=UTC),
    )


def proves_and_files(flow: Flow) -> Script:
    filing = files_proven(flow.sessions)

    async def merge(call: Call) -> TurnEndReason:
        await flow.store.save_proof(build_proof(*find_filing(flow.sessions[0])))
        return await filing(call)

    return merge


def appeals_its_proof(flow: Flow) -> Act:
    async def act(call: Call) -> TurnEndReason:
        reason = "The test asserts what the plan changes."
        flow.appealed.append(
            await call(APPEAL_SPEC, test=TEST_FILE, kind="behaviour", reason=reason)
        )
        return "completed"

    return act


def answers_remove(flow: Flow) -> Script:
    async def script(call: Call) -> TurnEndReason:
        lane = lane_of(flow.sessions[0])
        batch, _ = find_filing(flow.sessions[0])
        forgotten = lane._group_by_batch.pop(batch) if flow.forget_group else None
        flow.answered.append(
            await call(ANSWER_APPEAL, appeal="A1", verdict="remove", note=REMOVE_NOTE)
        )
        if forgotten is not None:
            lane._group_by_batch[batch] = forgotten
        return "completed"

    return script


def verifies(flow: Flow, verdict: str) -> Act:
    async def act(call: Call) -> None:
        flow.verdicts.append(await call(VERIFY_FINDING, id="F1", verdict=verdict, note="Seen."))

    return act


def appealed_session(flow: Flow, played: Cast) -> WorkspaceHost:
    session, _, launcher = session_for(
        *[played] * 20,
        reviewers=(proves_and_files(flow),),
        verification=checking((LINT,), FailingProofOnce(), fallback_fixes=3),
        tree=LandingTree(),
        review=True,
        store=flow.store,
        roles=VERIFYING_ROLES,
        triggers=BRIEFING_TRIGGERS,
        review_limits=ReviewLimits(rounds=3),
    )
    launcher.planner_turns = [answers_remove(flow)]
    flow.sessions.append(session)
    return session


def cast(flow: Flow, verdict: str) -> Cast:
    return Cast(
        {
            "Add A": [ignore_awaited],
            "as bugs-reviewer": [finds(CRASH), verifies(flow, verdict), finds()],
            "as tests-reviewer": [finds(), finds(), finds()],
            "Please fix the crash": [appeals_its_proof(flow), ignore_awaited],
        }
    )


@dataclass(frozen=True)
class Ended:
    holds: tuple[AnyHold, ...]
    fix: TaskStatus
    proofs: list[str]
    notices: list[str]
    lens_briefs: list[str]


async def run_flow(flow: Flow, verdict: str, until: str) -> Ended:
    played = cast(flow, verdict)
    session = appealed_session(flow, played)
    seen = Seen(session)
    await start(session, "Add A.")
    await eventually(lambda: until in seen.notices())
    await eventually(lambda: not turns_of(session).running)
    holds = holds_of(session)
    assert holds is not None
    [fix] = titled(session, "Fix the crash")
    seen.close()
    await session.close()
    return Ended(
        holds.holds,
        fix.status,
        [proof.state for proof in flow.store.finding_proofs.values()],
        seen.notices(),
        [brief for brief in played.briefs if brief.startswith("Look at c2 as bugs-reviewer")],
    )


async def test_a_proven_fix_landing_after_its_proof_was_removed_on_appeal_is_verified() -> None:
    flow = Flow()
    ended = await run_flow(flow, "resolved", RESUMED)

    assert [reply.is_error for reply in flow.appealed + flow.answered] == [False, False]
    assert (ended.fix, ended.proofs) == ("completed", ["retired"])
    [brief] = ended.lens_briefs
    assert OWN_FINDINGS_HEADING in brief and RETIRED_PROOF in brief
    assert [reply.is_error for reply in flow.verdicts] == [False]
    assert ended.holds == ()


async def test_a_proven_fix_whose_proof_was_removed_on_appeal_stays_held_when_reopened() -> None:
    flow = Flow()
    ended = await run_flow(flow, "unresolved", UNCHECKED)

    assert ended.fix == "completed"
    assert [reply.is_error for reply in flow.verdicts] == [False]
    assert RESUMED not in ended.notices
    assert len(ended.holds) == 1


async def test_a_removal_answered_with_the_filing_group_out_of_memory_is_verified_alike() -> None:
    flow = Flow(forget_group=True)
    ended = await run_flow(flow, "resolved", RESUMED)

    assert [reply.is_error for reply in flow.answered] == [False]
    assert (ended.fix, ended.proofs) == ("completed", ["retired"])
    [brief] = ended.lens_briefs
    assert OWN_FINDINGS_HEADING in brief and RETIRED_PROOF in brief
    assert [reply.is_error for reply in flow.verdicts] == [False]
    assert ended.holds == ()
