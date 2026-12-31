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


class SyncFailingOnce(FakeCheckouts):
    """Checkouts whose first read of a work's files fails as the mirror's sync fetch can."""

    def __init__(self) -> None:
        super().__init__()
        self.sync_failures = 0

    async def read_files(
        self, path: str, base: str, names: Collection[str], max_bytes: int
    ) -> CopyChanges | FilesTooLarge:
        if self.sync_failures > 0:
            self.sync_failures -= 1
            raise TreeFailed(SYNC_FAILURE)
        return await super().read_files(path, base, names, max_bytes)


def claims_after_a_sync_failure(checkouts: SyncFailingOnce, replies: Replies) -> Script:
    """A coder whose work leaves the config alone and claims while the mirror's sync fails once."""

    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        checkouts.sync_failures = 1
        replies.note("complete_task", await call("complete_task", summary="Change the code"))
        return "completed"

    return script


async def test_a_sync_failure_on_work_leaving_the_config_alone_doesnt_fail_the_claim_on_it() -> (
    None
):
    checkouts, steps, replies = SyncFailingOnce(), NamedSteps(), Replies()
    config = write_config(SMOKE)
    checkouts.commit_files = lambda commit: {CONFIG_PATH: config}
    script = claims_after_a_sync_failure(checkouts, replies)
    host, _, _ = session_for(
        script,
        habitat_checkouts=HabitatCheckouts(checkouts, LOCAL_MIRROR),
        verification=Verification(steps),
        task_checks=(SMOKE,),
    )
    await asyncio.wait_for(run(host), 5)

    claims = replies.of("complete_task")
    assert checkouts.sync_failures == 0
    assert not any(CONFIG_PATH in reply for reply in claims), claims
