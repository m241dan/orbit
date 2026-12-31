import asyncio
from collections.abc import Callable, Collection, Sequence

import pytest

from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import CopyChanges, FilesTooLarge, Merge, TreeFailed
from orbit.agent.application.verifier import Verification
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.checks import CONFIG_PATH
from orbit.agent.domain.unchecked_work import word_steps_unlisted, word_unchecked_reply
from orbit.protocol import TaskMerged, TurnEndReason
from tests.added_check_rig import SMOKE, NamedSteps, Replies, write_config, writes_config
from tests.agent_fakes import Call, FakeTree, Script, board_of, run, session_for
from tests.habitat_fakes import FakeCheckouts
from tests.habitat_path import LOCAL_MIRROR

SYNC_FAILURE = "fatal: cannot lock ref 'refs/heads/main'"


def host_for(
    checkouts: FakeCheckouts, steps: NamedSteps, script: Script, tree: FakeTree | None = None
) -> WorkspaceHost:
    """A host whose base, and every commit the work shares with it, configures ``Smoke``."""
    config = write_config(SMOKE)
    checkouts.commit_files = lambda commit: {CONFIG_PATH: config}
    host, _, _ = session_for(
        script,
        habitat_checkouts=HabitatCheckouts(checkouts, LOCAL_MIRROR),
        verification=Verification(steps),
        task_checks=(SMOKE,),
        tree=tree or FakeTree(),
    )
    return host


def calls_while_git_fails(
    fail: Callable[[], None], replies: Replies, checks: Sequence[str | None] = ()
) -> Script:
    """A coder whose work leaves the config alone and who, once ``fail`` has git fail before
    the work's changes are known, calls ``run_check`` for each of ``checks`` and claims."""

    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        for step in checks:
            fail()
            asked = {} if step is None else {"step": step}
            replies.note("run_check", await call("run_check", **asked))
        fail()
        replies.note("complete_task", await call("complete_task", summary="Change the code"))
        return "completed"

    return script


def fail_base_commit(tree: FakeTree) -> Callable[[], None]:
    def fail() -> None:
        tree.failures["base_commit"] = TreeFailed(SYNC_FAILURE)

    return fail


def fail_sync(checkouts: FakeCheckouts) -> Callable[[], None]:
    def fail() -> None:
        checkouts.read_failure = SYNC_FAILURE

    return fail


async def test_a_claim_whose_base_cant_be_found_keeps_the_work_unchecked_spending_no_fix() -> None:
    checkouts, steps, replies, tree = FakeCheckouts(), NamedSteps(), Replies(), FakeTree()
    script = calls_while_git_fails(fail_base_commit(tree), replies)
    host = host_for(checkouts, steps, script, tree=tree)
    events = await asyncio.wait_for(run(host), 5)

    [reply] = replies.of("complete_task")
    assert reply == word_unchecked_reply(SYNC_FAILURE)
    assert board_of(host).get("1").attempt == 0
    assert not any(isinstance(event, TaskMerged) for event in events)


async def test_a_claim_whose_mirror_cant_sync_keeps_the_work_unchecked_spending_no_fix() -> None:
    checkouts, steps, replies = FakeCheckouts(), NamedSteps(), Replies()
    script = calls_while_git_fails(fail_sync(checkouts), replies)
    host = host_for(checkouts, steps, script)
    await asyncio.wait_for(run(host), 5)

    [reply] = replies.of("complete_task")
    assert reply == word_unchecked_reply(SYNC_FAILURE)
    assert board_of(host).get("1").attempt == 0


@pytest.mark.parametrize("step", ["Smoke", None], ids=["one", "pass"])
async def test_run_check_while_the_base_cant_be_found_names_no_config(step: str | None) -> None:
    checkouts, steps, replies, tree = FakeCheckouts(), NamedSteps(), Replies(), FakeTree()
    script = calls_while_git_fails(fail_base_commit(tree), replies, (step,))
    host = host_for(checkouts, steps, script, tree=tree)
    await asyncio.wait_for(run(host), 5)

    [reply] = replies.of("run_check")
    assert SYNC_FAILURE in reply
    assert CONFIG_PATH not in reply
    assert steps.runs == []


async def test_run_check_while_the_mirror_cant_sync_is_refused_and_the_run_carries_on() -> None:
    checkouts, steps, replies = FakeCheckouts(), NamedSteps(), Replies()
    script = calls_while_git_fails(fail_sync(checkouts), replies, ("Smoke",))
    host = host_for(checkouts, steps, script)
    await asyncio.wait_for(run(host), 5)

    assert replies.of("run_check") == [word_steps_unlisted(SYNC_FAILURE)]
    assert replies.of("complete_task") == [word_unchecked_reply(SYNC_FAILURE)]
    assert steps.runs == []


def asks_for_the_task_while_the_mirror_cant_sync(
    checkouts: FakeCheckouts, replies: Replies
) -> Script:
    async def script(call: Call) -> TurnEndReason:
        checkouts.read_failure = SYNC_FAILURE
        replies.note("get_task", await call("get_task"))
        checkouts.read_failure = None
        replies.note("get_task", await call("get_task"))
        replies.note("complete_task", await call("complete_task", summary="Change the code"))
        return "completed"

    return script


async def test_get_task_while_the_mirror_cant_sync_names_git_and_the_run_carries_on() -> None:
    checkouts, steps, replies = FakeCheckouts(), NamedSteps(), Replies()
    script = asks_for_the_task_while_the_mirror_cant_sync(checkouts, replies)
    host = host_for(checkouts, steps, script)
    await asyncio.wait_for(run(host), 5)

    [refused, task] = replies.of("get_task")
    assert refused == word_steps_unlisted(SYNC_FAILURE)
    assert "Smoke" in task
    [claim] = replies.of("complete_task")
    assert claim.startswith("All verification steps passed")
    assert steps.names == ["Smoke"]


class SyncFailingAfterRebase(FakeCheckouts):
    """Checkouts whose reads of a work's files against ``base-2``, the base after its rebase,
    fail as the mirror's sync can."""

    async def read_files(
        self, path: str, base: str, names: Collection[str], max_bytes: int
    ) -> CopyChanges | FilesTooLarge:
        if base == "base-2":
            raise TreeFailed(SYNC_FAILURE)
        return await super().read_files(path, base, names, max_bytes)


async def test_a_recheck_whose_mirror_cant_sync_is_unmade_not_a_config_failure() -> None:
    checkouts, steps, replies = SyncFailingAfterRebase(), NamedSteps(), Replies()
    tree = FakeTree(Merge("rebased"), Merge("merged"))
    tree.rebased_bases = ["base-2"]
    script = writes_config(checkouts, None, replies)
    host = host_for(checkouts, steps, script, tree=tree)
    events = await asyncio.wait_for(run(host), 5)

    task = board_of(host).get("1")
    assert not any(isinstance(event, TaskMerged) for event in events)
    assert task.status == "unverified"
    assert task.reason.startswith("Orbit couldn't tell from git what the work changed")
    assert task.reason.endswith(f"it is on {tree.branch}: {SYNC_FAILURE}")
    assert CONFIG_PATH not in task.reason_detail
    assert steps.names == ["Smoke"]
