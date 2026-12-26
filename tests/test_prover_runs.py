import asyncio

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.outcomes import Outcome
from orbit.agent.application.ports import Reply
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.proving import CannotProve
from orbit.agent.domain.trees import NotTaken
from orbit.execution import ignore_awaited
from orbit.protocol import CODER, HABITAT_BUILDER, PROVER, TaskSpec, TurnEndReason
from tests.agent_fakes import RUN_PLACE, Call, Script, build_desk

FINDING = {"finding": "F2", "reason": "The empty list can't reach parse_config."}

PROOF_FINISHING = (
    "If you can't reproduce the finding, call cannot_prove with its id and the reason; that ends"
    " your task. If you can't do the task, call give_up with the reason."
)


class Hook:
    """Answers ``cannot_prove`` with ``reply``; ``heard`` lists the task ids and calls it got."""

    def __init__(self, reply: Reply) -> None:
        self.reply = reply
        self.heard: list[tuple[str, CannotProve]] = []

    async def __call__(self, task_id: str, unproven: CannotProve) -> Reply:
        self.heard.append((task_id, unproven))
        return self.reply


async def run_task(
    role: str, script: Script, hook: Hook | None = None
) -> tuple[str, Outcome, AgentDesk]:
    tasks = TaskBoard()
    task_id = tasks.add(TaskSpec(prompt="Prove F2.", role=role))
    desk, _ = build_desk(ignore_awaited, script)
    desk.cannot_prove = hook
    run = AgentRun(task_id, Tasks(tasks, ignore_awaited), None, desk)
    outcome = await asyncio.wait_for(run.run(NotTaken(), ".", place=RUN_PLACE), 5)
    return task_id, outcome, desk


def calling_cannot_prove(replies: list[Reply], **arguments: str) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        replies.append(await call("cannot_prove", **(arguments or FINDING)))
        replies.append(await call("cannot_prove", **FINDING))
        return "completed"

    return script


async def test_a_provers_brief_ends_with_how_to_say_it_cant_prove_the_finding() -> None:
    briefs: list[str] = []

    async def fetches(call: Call) -> TurnEndReason:
        briefs.append((await call("get_task")).text)
        await call("give_up", reason="done looking")
        return "completed"

    await run_task(PROVER, fetches)
    assert briefs[0].endswith(PROOF_FINISHING)


async def test_cannot_prove_with_no_hook_is_refused_and_the_task_keeps_working() -> None:
    replies: list[Reply] = []
    _, outcome, _ = await run_task(PROVER, calling_cannot_prove(replies))
    assert replies == [Reply("Orbit isn't taking proofs.", is_error=True)] * 2
    assert outcome.status == "error"


async def test_cannot_prove_the_hook_accepts_ends_the_task_completed() -> None:
    replies: list[Reply] = []
    hook = Hook(Reply("Noted: F2 stays unproven."))
    task_id, outcome, _ = await run_task(PROVER, calling_cannot_prove(replies), hook)
    assert hook.heard == [(task_id, CannotProve("F2", FINDING["reason"]))]
    assert replies == [
        Reply("Noted: F2 stays unproven. End your turn now."),
        Reply("This task is finished. End your turn now.", is_error=True),
    ]
    assert outcome.status == "completed"


async def test_cannot_prove_the_hook_refuses_is_returned_and_the_task_keeps_working() -> None:
    replies: list[Reply] = []
    hook = Hook(Reply("F3 isn't your finding.", is_error=True))
    _, outcome, _ = await run_task(PROVER, calling_cannot_prove(replies), hook)
    assert replies == [Reply("F3 isn't your finding.", is_error=True)] * 2
    assert len(hook.heard) == 2
    assert outcome.status == "error"


async def test_cannot_prove_with_an_empty_reason_is_refused_before_the_hook() -> None:
    replies: list[Reply] = []
    hook = Hook(Reply("Noted."))
    script = calling_cannot_prove(replies, finding="F2", reason="  ")
    task_id, outcome, _ = await run_task(PROVER, script, hook)
    assert replies[0] == Reply("Say why you couldn't prove it.", is_error=True)
    assert hook.heard == [(task_id, CannotProve("F2", FINDING["reason"]))]
    assert outcome.status == "completed"


async def test_cannot_prove_before_fetching_the_task_is_refused_without_the_hook() -> None:
    replies: list[Reply] = []
    hook = Hook(Reply("Noted."))

    async def calls_first(call: Call) -> TurnEndReason:
        replies.append(await call("cannot_prove", **FINDING))
        await call("get_task")
        await call("give_up", reason="no case")
        return "completed"

    _, outcome, _ = await run_task(PROVER, calls_first, hook)
    assert replies == [Reply("Call get_task first.", is_error=True)]
    assert (hook.heard, outcome.status) == ([], "gave_up")


async def exits_at_once(call: Call) -> TurnEndReason:
    await call("get_task")
    return "completed"


async def test_a_prover_exiting_without_cannot_prove_ends_as_a_builder_exiting_unproposed() -> None:
    _, prover, _ = await run_task(PROVER, exits_at_once, Hook(Reply("Noted.")))
    _, builder, _ = await run_task(HABITAT_BUILDER, exits_at_once)
    assert (prover.status, prover.reason, prover.detail) == (
        builder.status,
        builder.reason,
        builder.detail,
    )
    assert prover.status == "error"


async def test_a_prover_giving_up_ends_given_up() -> None:
    async def gives_up(call: Call) -> TurnEndReason:
        await call("get_task")
        await call("give_up", reason="no linter or test can reach it")
        return "completed"

    _, outcome, _ = await run_task(PROVER, gives_up, Hook(Reply("Noted.")))
    assert outcome.status == "gave_up"


async def test_another_role_calling_cannot_prove_is_refused() -> None:
    replies: list[Reply] = []
    hook = Hook(Reply("Noted."))

    async def coder_calls(call: Call) -> TurnEndReason:
        await call("get_task")
        replies.append(await call("cannot_prove", **FINDING))
        await call("give_up", reason="wrong role")
        return "completed"

    await run_task(CODER, coder_calls, hook)
    assert replies == [Reply("Your role (coder) can't use cannot_prove.", is_error=True)]
    assert hook.heard == []


async def test_cannot_prove_accepted_after_orbit_gave_the_task_up_is_refused_as_finished() -> None:
    replies: list[Reply] = []
    tasks = TaskBoard()
    task_id = tasks.add(TaskSpec(prompt="Prove F2.", role=PROVER))
    desk, _ = build_desk(ignore_awaited, calling_cannot_prove(replies))
    run = AgentRun(task_id, Tasks(tasks, ignore_awaited), None, desk)

    async def gives_up_meanwhile(task: str, unproven: CannotProve) -> Reply:
        assert await run.end_given_up("Stopped by you.")
        return Reply("Noted.")

    desk.cannot_prove = gives_up_meanwhile
    outcome = await asyncio.wait_for(run.run(NotTaken(), ".", place=RUN_PLACE), 5)
    assert replies[0] == Reply("This task is finished. End your turn now.", is_error=True)
    assert outcome.status == "gave_up"
