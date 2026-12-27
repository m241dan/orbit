import asyncio
from contextlib import suppress
from typing import Any

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.outcomes import Outcome
from orbit.agent.application.ports import Reply
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.agent_task import REPAIR_FINISHING
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.repairs import (
    NO_REPAIRS,
    NOT_REPAIRING,
    REPAIRING_ONLY,
    Referral,
    RepairRequest,
)
from orbit.agent.domain.tools import (
    ATTACH_PROOF,
    CANNOT_PROVE,
    REFER_APPEAL,
    REPAIR_PROOF,
    choose_prover_job,
)
from orbit.agent.domain.trees import NotTaken
from orbit.execution import ignore_awaited
from orbit.protocol import APPEAL_ORIGIN, PROVER, REVIEW_ORIGIN, TaskSpec, TurnEndReason
from tests.agent_fakes import RUN_PLACE, Call, Script, ScriptedLauncher, build_desk
from tests.waiting import eventually

TEST = "spec/bug-regression/test_parse.py"
REPAIRING = {"appeal": "A1", "files": [TEST], "note": "Imported parse."}
REFERRING = {"appeal": "A1", "reason": "It would assert another value."}
ATTACHING = {"finding": "F1", "kind": "test", "files": [TEST], "command": ["pytest", TEST]}


class RepairHooks:
    """Answers ``repair_proof`` and ``refer_appeal`` with ``reply``, noting what each got; a repair
    is answered once :attr:`gate`, if set, opens."""

    def __init__(self, reply: Reply) -> None:
        self.reply = reply
        self.repairs: list[tuple[str, RepairRequest, str]] = []
        self.referrals: list[tuple[str, Referral]] = []
        self.gate: asyncio.Event | None = None

    async def repair(self, task_id: str, request: RepairRequest, copy_root: str) -> Reply:
        self.repairs.append((task_id, request, copy_root))
        if self.gate is not None:
            await self.gate.wait()
        return self.reply

    async def refer(self, task_id: str, referral: Referral) -> Reply:
        self.referrals.append((task_id, referral))
        return self.reply


class Heard:
    def __init__(self) -> None:
        self.brief = ""
        self.replies: list[Reply] = []


def calling(heard: Heard, *calls: tuple[str, dict[str, Any]]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        heard.brief = (await call("get_task")).text
        for tool, arguments in calls:
            heard.replies.append(await call(tool, **arguments))
        return "completed"

    return script


async def run_prover(
    origin: str, hooks: RepairHooks | None, *calls: tuple[str, dict[str, Any]]
) -> tuple[Outcome, Heard, ScriptedLauncher]:
    heard = Heard()
    return await run_script(origin, hooks, calling(heard, *calls), heard)


async def run_script(
    origin: str, hooks: RepairHooks | None, script: Script, heard: Heard
) -> tuple[Outcome, Heard, ScriptedLauncher]:
    board = TaskBoard()
    task_id = board.add_first(TaskSpec(prompt="Repair A1.", role=PROVER), origin)
    desk, launcher = build_desk(ignore_awaited, script)
    desk.prover_job = lambda each: choose_prover_job(board.find(each))
    if hooks is not None:
        desk.repair_proof = hooks.repair
        desk.refer_appeal = hooks.refer
    run = AgentRun(task_id, Tasks(board, ignore_awaited), None, desk)
    outcome = await asyncio.wait_for(run.run(NotTaken(), ".", place=RUN_PLACE), 5)
    return outcome, heard, launcher


async def test_a_repair_tasks_prover_is_granted_the_repair_tools_and_not_a_findings() -> None:
    _, heard, launcher = await run_prover(APPEAL_ORIGIN, None)

    [launch] = launcher.launches
    assert REPAIR_PROOF in launch.tools and REFER_APPEAL in launch.tools
    assert ATTACH_PROOF not in launch.tools and CANNOT_PROVE not in launch.tools
    assert heard.brief.startswith(f"Repair A1.\n\n{REPAIR_FINISHING}")


async def test_a_findings_prover_is_granted_its_proof_tools_and_not_the_repair_tools() -> None:
    _, heard, launcher = await run_prover(REVIEW_ORIGIN, None)

    [launch] = launcher.launches
    assert ATTACH_PROOF in launch.tools and CANNOT_PROVE in launch.tools
    assert REPAIR_PROOF not in launch.tools and REFER_APPEAL not in launch.tools
    assert "attach_proof" in heard.brief and REPAIR_FINISHING not in heard.brief


async def test_a_repair_tasks_prover_cant_attach_a_proof_or_say_it_cant_prove_one() -> None:
    finding = {"finding": "F1", "reason": "No."}
    outcome, heard, _ = await run_prover(
        APPEAL_ORIGIN, None, (ATTACH_PROOF, ATTACHING), (CANNOT_PROVE, finding)
    )

    assert heard.replies == [Reply(REPAIRING_ONLY, is_error=True)] * 2
    assert outcome.status != "completed"


async def test_a_findings_prover_cant_repair_or_refer_an_appeal() -> None:
    hooks = RepairHooks(Reply("Confirmed."))

    _, heard, _ = await run_prover(
        REVIEW_ORIGIN, hooks, (REPAIR_PROOF, REPAIRING), (REFER_APPEAL, REFERRING)
    )

    assert heard.replies == [Reply(NOT_REPAIRING, is_error=True)] * 2
    assert hooks.repairs == [] and hooks.referrals == []


async def test_a_repair_orbit_confirms_ends_the_task_completed() -> None:
    hooks = RepairHooks(Reply("Orbit confirmed your repair."))

    outcome, heard, _ = await run_prover(APPEAL_ORIGIN, hooks, (REPAIR_PROOF, REPAIRING))

    assert heard.replies == [Reply("Orbit confirmed your repair. End your turn now.")]
    assert outcome.status == "completed"
    [(_, request, root)] = hooks.repairs
    assert (request, root) == (RepairRequest("A1", (TEST,), "Imported parse."), ".")


async def test_a_refused_repair_is_returned_and_the_prover_may_hand_it_in_again() -> None:
    hooks = RepairHooks(Reply("The test passed at c1.", is_error=True))

    _, heard, _ = await run_prover(
        APPEAL_ORIGIN, hooks, (REPAIR_PROOF, REPAIRING), (REPAIR_PROOF, REPAIRING)
    )

    assert heard.replies == [Reply("The test passed at c1.", is_error=True)] * 2
    assert len(hooks.repairs) == 2


async def test_a_referral_orbit_takes_ends_the_task_completed() -> None:
    hooks = RepairHooks(Reply("Orbit sent appeal A1 to the planner."))

    outcome, heard, _ = await run_prover(APPEAL_ORIGIN, hooks, (REFER_APPEAL, REFERRING))

    assert heard.replies == [Reply("Orbit sent appeal A1 to the planner. End your turn now.")]
    assert outcome.status == "completed"
    assert hooks.referrals == [("1", Referral("A1", "It would assert another value."))]


async def test_repairs_with_orbit_taking_none_are_refused() -> None:
    _, heard, _ = await run_prover(
        APPEAL_ORIGIN, None, (REPAIR_PROOF, REPAIRING), (REFER_APPEAL, REFERRING)
    )

    assert heard.replies == [Reply(NO_REPAIRS, is_error=True)] * 2


async def test_a_repair_with_bad_arguments_is_refused_before_the_hook() -> None:
    hooks = RepairHooks(Reply("Confirmed."))

    _, heard, _ = await run_prover(
        APPEAL_ORIGIN, hooks, (REPAIR_PROOF, {**REPAIRING, "files": []}), (REFER_APPEAL, {})
    )

    assert [reply.is_error for reply in heard.replies] == [True, True]
    assert hooks.repairs == [] and hooks.referrals == []


async def test_repairs_before_fetching_the_task_are_refused_without_the_hooks() -> None:
    hooks = RepairHooks(Reply("Confirmed."))
    heard = Heard()

    async def script(call: Call) -> TurnEndReason:
        heard.replies.append(await call(REPAIR_PROOF, **REPAIRING))
        heard.replies.append(await call(REFER_APPEAL, **REFERRING))
        return "completed"

    await run_script(APPEAL_ORIGIN, hooks, script, heard)

    assert heard.replies == [Reply("Call get_task first.", is_error=True)] * 2
    assert hooks.repairs == [] and hooks.referrals == []


async def test_a_referral_orbit_refuses_is_returned_and_the_prover_keeps_working() -> None:
    hooks = RepairHooks(Reply("The planner asked for this change.", is_error=True))

    outcome, heard, _ = await run_prover(APPEAL_ORIGIN, hooks, (REFER_APPEAL, REFERRING))

    assert heard.replies == [Reply("The planner asked for this change.", is_error=True)]
    assert outcome.status != "completed"


async def test_a_cancelled_repair_leaves_the_prover_working() -> None:
    hooks = RepairHooks(Reply("Confirmed."))
    hooks.gate = asyncio.Event()
    heard = Heard()

    async def cancels_then_repairs(call: Call) -> TurnEndReason:
        await call("get_task")
        first = asyncio.ensure_future(call(REPAIR_PROOF, **REPAIRING))
        await eventually(lambda: bool(hooks.repairs))
        first.cancel()
        with suppress(asyncio.CancelledError):
            await first
        assert hooks.gate is not None
        hooks.gate.set()
        heard.replies.append(await call(REPAIR_PROOF, **REPAIRING))
        return "completed"

    outcome, _, _ = await run_script(APPEAL_ORIGIN, hooks, cancels_then_repairs, heard)

    assert heard.replies == [Reply("Confirmed. End your turn now.")]
    assert outcome.status == "completed"
