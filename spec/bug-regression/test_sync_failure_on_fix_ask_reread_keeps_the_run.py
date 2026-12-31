import asyncio
from collections.abc import Collection

from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import CopyChanges, FilesTooLarge, TreeFailed
from orbit.agent.application.verifier import Verification
from orbit.agent.domain.checks import CONFIG_PATH
from orbit.protocol import TurnEndReason
from tests.added_check_rig import SMOKE, NamedSteps, Replies, write_config
from tests.agent_fakes import Call, Script, run, session_for
from tests.habitat_fakes import FakeCheckouts
from tests.habitat_path import LOCAL_MIRROR

SYNC_FAILURE = "fatal: cannot lock ref 'refs/heads/main'"


class SyncFailingOnSecondRead(FakeCheckouts):
    """Checkouts whose second read of a work's files, once armed, fails as the mirror's sync
    fetch can."""

    def __init__(self) -> None:
        super().__init__()
        self.reads_before_failure: int | None = None
        self.failed = 0

    async def read_files(
        self, path: str, base: str, names: Collection[str], max_bytes: int
    ) -> CopyChanges | FilesTooLarge:
        if self.reads_before_failure is not None:
            if self.reads_before_failure == 0:
                self.reads_before_failure = None
                self.failed += 1
                raise TreeFailed(SYNC_FAILURE)
            self.reads_before_failure -= 1
        return await super().read_files(path, base, names, max_bytes)


def claims_with_a_failing_step(checkouts: SyncFailingOnSecondRead, replies: Replies) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        checkouts.reads_before_failure = 1
        replies.note("complete_task", await call("complete_task", summary="Change the code"))
        return "completed"

    return script


async def test_a_sync_failure_rereading_checks_for_a_fix_ask_doesnt_crash_the_claim() -> None:
    checkouts, replies = SyncFailingOnSecondRead(), Replies()
    steps = NamedSteps(failing={SMOKE.command})
    config = write_config(SMOKE)
    checkouts.commit_files = lambda commit: {CONFIG_PATH: config}
    host, _, _ = session_for(
        claims_with_a_failing_step(checkouts, replies),
        habitat_checkouts=HabitatCheckouts(checkouts, LOCAL_MIRROR),
        verification=Verification(steps),
        task_checks=(SMOKE,),
    )
    await asyncio.wait_for(run(host), 5)

    claims = replies.of("complete_task")
    assert checkouts.failed == 1
    assert claims, claims
    assert not any("couldn't check your work" in reply for reply in claims), claims
