import asyncio
from collections.abc import Collection

from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import CopyChanges, FilesTooLarge, TreeFailed
from orbit.agent.application.verifier import Verification
from orbit.agent.domain.checks import CONFIG_PATH
from orbit.protocol import TurnEndReason
from tests.added_check_rig import SMOKE, NamedSteps, Replies, write_config
from tests.agent_fakes import Call, Script, board_of, run, session_for
from tests.habitat_fakes import FakeCheckouts
from tests.habitat_path import LOCAL_MIRROR

SYNC_FAILURE = "fatal: cannot lock ref 'refs/heads/main'"


class SyncFailingPastTheFirstRead(FakeCheckouts):
    """Checkouts that, once :attr:`armed`, read a work's files once, counting it in
    :attr:`armed_reads`, and fail every later read as the mirror's sync fetch can."""

    def __init__(self) -> None:
        super().__init__()
        self.armed = False
        self.armed_reads = 0

    async def read_files(
        self, path: str, base: str, names: Collection[str], max_bytes: int
    ) -> CopyChanges | FilesTooLarge:
        if self.armed:
            self.armed_reads += 1
            if self.armed_reads > 1:
                raise TreeFailed(SYNC_FAILURE)
        return await super().read_files(path, base, names, max_bytes)


def claims_once(checkouts: SyncFailingPastTheFirstRead, replies: Replies) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        checkouts.armed = True
        replies.note("complete_task", await call("complete_task", summary="Change the code"))
        checkouts.armed = False
        return "completed"

    return script


async def test_a_claim_failing_a_step_asks_its_fix_from_the_one_read_of_the_work() -> None:
    checkouts, replies = SyncFailingPastTheFirstRead(), Replies()
    config = write_config(SMOKE)
    checkouts.commit_files = lambda commit: {CONFIG_PATH: config}
    host, _, _ = session_for(
        claims_once(checkouts, replies),
        habitat_checkouts=HabitatCheckouts(checkouts, LOCAL_MIRROR),
        verification=Verification(NamedSteps(failing={SMOKE.command})),
        task_checks=(SMOKE,),
    )
    await asyncio.wait_for(run(host), 5)

    [claim] = replies.of("complete_task")
    assert "Run that step with run_check" in claim
    assert checkouts.armed_reads == 1
    assert board_of(host).get("1").attempt >= 1
