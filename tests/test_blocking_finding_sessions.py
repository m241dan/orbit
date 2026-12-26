import asyncio

from orbit.agent.application.ports import Reply
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.merge_holds import (
    FindingHold,
    word_finding_held,
    word_finding_resumed,
    word_finding_step_in,
    word_unchecked,
)
from orbit.agent.domain.merge_pass import NOT_BLOCKING
from orbit.agent.domain.reviews import ReviewLimits, pause_notice
from orbit.execution import ignore_awaited
from orbit.protocol import BUGS_REVIEWER, MergeHold
from tests.agent_fakes import (
    Call,
    board_of,
    gives_up,
    holds_of,
    snapshot_of,
    start,
)
from tests.lens_sessions import (
    CRASH,
    LENS_TRIGGERS,
    NO_TEST,
    Cast,
    files,
    finds,
    held_session,
    lens_trigger,
    status,
    titled,
    waiting,
)
from tests.merge_hold_helpers import Seen
from tests.waiting import eventually

HELD = word_finding_held(FindingHold(BUGS_REVIEWER, "c1", "Fix the crash", "", None), "queued")
VIEW = MergeHold(set=BUGS_REVIEWER, commit="c1", reason="blocking finding", finding="Fix the crash")


async def run(session: WorkspaceHost, seen: Seen) -> None:
    await start(session, "Add A.")
    await eventually(lambda: HELD in seen.notices())


async def test_a_blocking_task_holds_merges_runs_first_and_its_clean_review_lifts_the_hold() -> (
    None
):
    reviewed = asyncio.Event()
    cast = Cast(
        {
            "Add A": [ignore_awaited],
            "as bugs-reviewer": [finds(CRASH), finds(gate=reviewed), finds()],
            "as tests-reviewer": [finds(NO_TEST), finds(), finds()],
            "Please fix the crash": [ignore_awaited],
            "Please add a test": [ignore_awaited],
        }
    )
    merge = files(("Fix the crash", "F1", "blocking"), ("Add a test", "F2", "normal"))
    session = held_session(cast, merge)
    seen = Seen(session)
    await run(session, seen)

    [fix], [later] = titled(session, "Fix the crash"), titled(session, "Add a test")
    assert board_of(session).tasks[0] == fix
    assert (fix.batch, later.batch) == ("batch-2", "batch-1")
    await eventually(lambda: waiting(session) == (later.id,))
    shown = await snapshot_of(session)
    assert shown.merge_holds == (VIEW,)
    assert seen.merged() == [("1", "c1"), (fix.id, "c2")]

    reviewed.set()
    await eventually(lambda: len(seen.merged()) == 3 and waiting(session) == ())
    shown = await snapshot_of(session)
    seen.close()
    await session.close()
    assert seen.merged()[2] == (later.id, "c3")
    assert seen.notices() == [HELD, word_finding_resumed(BUGS_REVIEWER)]
    assert (shown.merge_holds, shown.waiting_to_merge) == ((), ())


async def test_a_blocking_finding_its_fixs_merge_pass_gives_up_on_keeps_merges_held() -> None:
    cast = Cast(
        {
            "Add A": [ignore_awaited],
            "as bugs-reviewer": [finds(CRASH), finds(CRASH), finds()],
            "as tests-reviewer": [finds(NO_TEST), finds(), finds()],
            "Please fix the crash": [ignore_awaited],
            "Please add a test": [ignore_awaited],
        }
    )
    merge = files(("Fix the crash", "F1", "blocking"), ("Add a test", "F2", "normal"))
    session = held_session(cast, merge, gives_up)
    seen = Seen(session)
    await run(session, seen)
    await eventually(lambda: word_unchecked(BUGS_REVIEWER) in seen.notices())
    [fix], [later] = titled(session, "Fix the crash"), titled(session, "Add a test")
    holds = holds_of(session)
    shown = await snapshot_of(session)
    seen.close()
    await session.close()

    assert holds is not None and holds.held and holds.checking == ()
    assert seen.notices() == [HELD, word_unchecked(BUGS_REVIEWER)]
    assert seen.merged() == [("1", "c1"), (fix.id, "c2")]
    assert (shown.merge_holds, shown.waiting_to_merge) == ((VIEW,), (later.id,))


async def test_a_blocking_task_filed_again_is_the_next_fix_then_past_the_limit_a_normal_one() -> (
    None
):
    cast = Cast(
        {
            "Add A": [ignore_awaited],
            "as bugs-reviewer": [finds(CRASH), finds(CRASH), finds(CRASH)],
            "as tests-reviewer": [finds(), finds(), finds()],
            "Fix the crash": [ignore_awaited, ignore_awaited, ignore_awaited],
        }
    )
    titles = ("Fix the crash", "Fix the crash again", "Fix the crash once more")
    merges = [files((title, "F1", "blocking")) for title in titles]
    session = held_session(cast, *merges, fallback_fixes=2)
    seen = Seen(session)
    await run(session, seen)
    step_in = word_finding_step_in(BUGS_REVIEWER, 2)
    await eventually(lambda: step_in in seen.notices())
    [first], [again], [normal] = (titled(session, f"{title}\n") for title in titles)
    await eventually(lambda: waiting(session) == (normal.id,))
    shown = await snapshot_of(session)
    order = [state.id for state in board_of(session).tasks]
    seen.close()
    await session.close()

    assert seen.notices() == [HELD, step_in]
    assert order[:2] == [again.id, first.id]
    assert order[-1] == normal.id
    assert [(t.batch, t.round) for t in (first, again, normal)] == [
        ("batch-2", 1),
        ("batch-4", 2),
        ("batch-5", 3),
    ]
    assert [merged for merged, _ in seen.merged()] == ["1", first.id, again.id]
    assert shown.merge_holds == (VIEW,)


async def test_a_fix_whose_batch_is_at_the_last_round_cant_be_checked_and_stays_held() -> None:
    cast = Cast(
        {
            "Add A": [ignore_awaited],
            "as bugs-reviewer": [finds(CRASH)],
            "as tests-reviewer": [finds()],
            "Please fix the crash": [ignore_awaited],
        }
    )
    session = held_session(
        cast, files(("Fix the crash", "F1", "blocking")), review_limits=ReviewLimits(rounds=1)
    )
    seen = Seen(session)
    await run(session, seen)
    await eventually(lambda: word_unchecked(BUGS_REVIEWER) in seen.notices())
    holds = holds_of(session)
    [fix] = titled(session, "Fix the crash")
    seen.close()
    await session.close()

    assert holds is not None and holds.held
    assert seen.notices() == [HELD, pause_notice(1), word_unchecked(BUGS_REVIEWER)]
    assert [merged for merged, _ in seen.merged()] == ["1", fix.id]


async def test_a_fix_whose_lens_doesnt_review_batches_cant_be_checked_and_stays_held() -> None:
    cast = Cast(
        {
            "Add A": [ignore_awaited],
            "as bugs-reviewer": [finds(CRASH)],
            "as tests-reviewer": [finds(), finds()],
            "Please fix the crash": [ignore_awaited],
        }
    )
    commits_only = lens_trigger(BUGS_REVIEWER, when={"review": "commit"})
    session = held_session(
        cast,
        files(("Fix the crash", "F1", "blocking")),
        triggers={**LENS_TRIGGERS, "bugs": commits_only},
    )
    seen = Seen(session)
    await run(session, seen)
    await eventually(lambda: word_unchecked(BUGS_REVIEWER) in seen.notices())
    seen.close()
    await session.close()

    assert seen.notices() == [HELD, word_unchecked(BUGS_REVIEWER)]


async def test_a_fix_that_gives_up_cant_be_checked_and_stays_held() -> None:
    async def gives_up(call: Call) -> None:
        await call("give_up", reason="blocked")

    cast = Cast(
        {
            "Add A": [ignore_awaited],
            "as bugs-reviewer": [finds(CRASH)],
            "as tests-reviewer": [finds()],
            "Please fix the crash": [gives_up],
        }
    )
    session = held_session(cast, files(("Fix the crash", "F1", "blocking")))
    seen = Seen(session)
    await run(session, seen)
    await eventually(lambda: word_unchecked(BUGS_REVIEWER) in seen.notices())
    seen.close()
    await session.close()

    assert seen.notices() == [HELD, word_unchecked(BUGS_REVIEWER)]


async def test_a_blocking_task_whose_findings_are_all_normal_is_refused() -> None:
    replies: list[Reply] = []
    cast = Cast(
        {
            "Add A": [ignore_awaited],
            "as bugs-reviewer": [finds(NO_TEST)],
            "as tests-reviewer": [finds()],
        }
    )
    session = held_session(cast, files(("Add a test", "F1", "blocking"), replies=replies))
    await start(session, "Add A.")
    await eventually(lambda: len(replies) == 1)
    await eventually(lambda: status(session, "4") == "completed")
    holds = holds_of(session)
    await session.close()

    assert [(reply.text, reply.is_error) for reply in replies] == [(NOT_BLOCKING, True)]
    assert holds is not None and not holds.held
