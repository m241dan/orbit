import asyncio
from typing import Any

import pytest

from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import Merge
from orbit.agent.application.verifier import Verification
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.added_checks import (
    MAX_CONFIG_BYTES,
    word_checks_unloadable,
    word_config_unread,
    word_set_step_unchecked,
    word_unrun_set_steps,
)
from orbit.agent.domain.checks import CONFIG_PATH, ConfiguredChecks
from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.protocol import Event, TaskMerged
from tests.added_check_rig import (
    SMOKE,
    SOAK,
    TYPES,
    NamedSteps,
    Replies,
    write_config,
    writes_config,
)
from tests.agent_fakes import FakeTree, claims_done, load_project_checks, run, session_for, statuses
from tests.habitat_fakes import FakeCheckouts
from tests.habitat_path import LOCAL_HABITATS, LOCAL_MIRROR
from tests.recipe_trees import CommittingTree

LISTED = LOCAL_HABITATS.model_copy(update={"pod_commands": ("w1",)})


def host_for(
    checkouts: FakeCheckouts, steps: NamedSteps, *scripts: Any, **options: Any
) -> WorkspaceHost:
    """A host whose base, and every commit the work shares with it, configures the task checks
    in ``options``, ``Smoke`` alone unless they name others."""
    configured = {"task_checks": (SMOKE,), **options}
    config = write_config(*configured["task_checks"])
    checkouts.commit_files = lambda commit: {CONFIG_PATH: config}
    host, _, _ = session_for(
        *scripts,
        habitat_checkouts=HabitatCheckouts(checkouts, LOCAL_MIRROR),
        verification=Verification(steps),
        **configured,
    )
    return host


def merged(events: list[Event]) -> list[str]:
    return [e.task_id for e in events if isinstance(e, TaskMerged) and e.result == "merged"]


@pytest.mark.parametrize("habitats", [LOCAL_HABITATS, LISTED], ids=["unlisted", "listed"])
async def test_a_claim_adding_a_failing_check_fails_on_it_and_doesnt_land(
    habitats: HabitatSettings,
) -> None:
    checkouts, steps, replies = FakeCheckouts(), NamedSteps({TYPES.command}), Replies()
    script = writes_config(checkouts, write_config(SMOKE, TYPES), replies)
    host = host_for(checkouts, steps, script, path_habitats=habitats, workspace_id="w1")
    events = await asyncio.wait_for(run(host), 5)

    assert steps.names[:2] == ["Smoke", "Types"]
    [reply] = replies.of("complete_task")
    assert reply.startswith("Fix the failed verification step: Types\n")
    assert merged(events) == []
    assert statuses(events)[0] == "unverified"


async def test_a_claim_adding_a_passing_check_lands_and_the_next_task_runs_it_as_configured() -> (
    None
):
    checkouts, steps, replies = FakeCheckouts(), NamedSteps(), Replies()
    tree = CommittingTree(checkouts, {CONFIG_PATH: write_config(SMOKE)})

    def read_checks(root: str) -> ConfiguredChecks:
        return load_project_checks(root, tree.read_at(tree.base)[CONFIG_PATH])

    script = writes_config(checkouts, write_config(SMOKE, TYPES), replies)
    host = host_for(checkouts, steps, script, claims_done, tree=tree, read_checks=read_checks)
    checkouts.commit_files = tree.read_at
    events = await asyncio.wait_for(run(host), 5)
    assert merged(events) == ["1"]
    assert steps.names == ["Smoke", "Types"]
    assert host.agents is not None and host.agents.checks.task_checks == (SMOKE, TYPES)

    later = await asyncio.wait_for(run(host), 5)

    assert merged(later) == ["2"]
    assert steps.names == ["Smoke", "Types", "Smoke", "Types"]


async def test_a_claim_removing_a_failing_check_still_fails_on_it() -> None:
    checkouts, steps, replies = FakeCheckouts(), NamedSteps({TYPES.command}), Replies()
    script = writes_config(checkouts, write_config(SMOKE), replies)
    host = host_for(checkouts, steps, script, task_checks=(SMOKE, TYPES))
    events = await asyncio.wait_for(run(host), 5)

    [reply] = replies.of("complete_task")
    assert reply.startswith("Fix the failed verification step: Types\n")
    assert merged(events) == []


async def test_a_claim_whose_config_doesnt_load_fails_with_the_load_error() -> None:
    checkouts, steps, replies = FakeCheckouts(), NamedSteps(), Replies()
    script = writes_config(checkouts, "[[verification.steps]\n", replies)
    host = host_for(checkouts, steps, script)
    events = await asyncio.wait_for(run(host), 5)

    [reply] = replies.of("complete_task")
    assert reply.startswith(f"Fix the failed verification step: {CONFIG_PATH}\n")
    assert f"{FakeTree.path}/{CONFIG_PATH}: Expected ']]'" in reply
    assert steps.runs == []
    assert merged(events) == []


async def test_a_claim_whose_config_is_too_large_to_read_fails_naming_its_size() -> None:
    checkouts, steps, replies = FakeCheckouts(), NamedSteps(), Replies()
    script = writes_config(checkouts, "#" * (MAX_CONFIG_BYTES + 1), replies)
    host = host_for(checkouts, steps, script)
    events = await asyncio.wait_for(run(host), 5)

    [reply] = replies.of("complete_task")
    assert f"it holds {MAX_CONFIG_BYTES + 1} bytes, past {MAX_CONFIG_BYTES}" in reply
    assert merged(events) == []


async def test_an_added_set_step_isnt_run_and_the_reply_says_so() -> None:
    checkouts, steps, replies = FakeCheckouts(), NamedSteps(), Replies()
    script = writes_config(checkouts, write_config(SMOKE, SOAK), replies)
    host = host_for(checkouts, steps, script)
    events = await asyncio.wait_for(run(host), 5)

    [reply] = replies.of("complete_task")
    assert reply.endswith(f"\n\n{word_unrun_set_steps(['Soak'])}")
    assert steps.names == ["Smoke"]
    assert merged(events) == ["1"]


async def test_run_check_lists_and_runs_an_added_step_but_not_a_set_step() -> None:
    checkouts, steps, replies = FakeCheckouts(), NamedSteps(), Replies()
    checks = ("Types", "Nope", "Soak", None)
    script = writes_config(checkouts, write_config(SMOKE, TYPES, SOAK), replies, checks)
    host = host_for(checkouts, steps, script)
    await asyncio.wait_for(run(host), 5)

    one, unknown, in_set, whole = replies.of("run_check")
    assert "Types" in one and "passed" in one
    assert unknown == "No step by that name; the steps are: `Smoke`, `Types`."
    assert in_set == word_set_step_unchecked("Soak")
    assert "Types" in whole
    assert steps.names[:3] == ["Types", "Smoke", "Types"]


async def test_a_recheck_at_landing_runs_the_added_check_again() -> None:
    checkouts, steps, replies = FakeCheckouts(), NamedSteps({TYPES.command}, 1), Replies()
    tree = FakeTree(Merge("rebased"), Merge("merged"))
    script = writes_config(checkouts, write_config(SMOKE, TYPES), replies)
    host = host_for(checkouts, steps, script, tree=tree)
    events = await asyncio.wait_for(run(host), 5)

    assert steps.names[:4] == ["Smoke", "Types", "Smoke", "Types"]
    assert merged(events) == []


def refuse_to_load(root: str, text: str) -> ConfiguredChecks:
    raise AssertionError(f"Loaded {root}'s config though the work left it alone.")


async def test_work_leaving_the_config_alone_is_verified_as_configured() -> None:
    checkouts, steps, replies = FakeCheckouts(), NamedSteps(), Replies()
    script = writes_config(checkouts, None, replies, (None,))
    host = host_for(checkouts, steps, script, load_checks=refuse_to_load)
    events = await asyncio.wait_for(run(host), 5)

    assert steps.names == ["Smoke", "Smoke"]
    assert merged(events) == ["1"]


async def test_a_step_the_base_dropped_since_the_work_started_isnt_added_by_the_work() -> None:
    checkouts, steps, replies = FakeCheckouts(), NamedSteps({TYPES.command}), Replies()
    script = writes_config(checkouts, write_config(SMOKE, TYPES), replies)
    host = host_for(checkouts, steps, script)
    started = write_config(SMOKE, TYPES)
    checkouts.commit_files = lambda commit: {CONFIG_PATH: started}
    events = await asyncio.wait_for(run(host), 5)

    assert "Types" not in steps.names
    assert merged(events) == ["1"]


async def test_the_claim_and_the_recheck_compare_with_the_base_each_reads_then() -> None:
    checkouts, steps, replies = FakeCheckouts(), NamedSteps(), Replies()
    tree = FakeTree(Merge("rebased"), Merge("merged"))
    tree.rebased_bases = ["base-2"]
    script = writes_config(checkouts, write_config(SMOKE, TYPES), replies)
    host = host_for(checkouts, steps, script, tree=tree)
    events = await asyncio.wait_for(run(host), 5)

    assert merged(events) == ["1"]
    assert checkouts.read_bases == [FakeTree.base, FakeTree.base, "base-2"]
    assert checkouts.committed_reads == [FakeTree.base, "base-2"]
    assert steps.names == ["Smoke", "Types", "Smoke", "Types"]


async def test_a_claim_on_work_git_cant_read_fails_naming_gits_failure() -> None:
    checkouts, steps, replies = FakeCheckouts(), NamedSteps(), Replies()
    script = writes_config(checkouts, write_config(SMOKE, TYPES), replies)
    checkouts.copy_read_failure = "fatal: bad object"
    host = host_for(checkouts, steps, script)
    events = await asyncio.wait_for(run(host), 5)

    [reply] = replies.of("complete_task")
    assert reply.startswith(f"Fix the failed verification step: {CONFIG_PATH}\n")
    assert word_config_unread("fatal: bad object") in reply
    assert merged(events) == []


async def test_run_check_on_work_git_cant_read_runs_the_configured_step_naming_gits_failure() -> (
    None
):
    checkouts, steps, replies = FakeCheckouts(), NamedSteps(), Replies()
    script = writes_config(checkouts, write_config(SMOKE, TYPES), replies, ("Smoke", None))
    checkouts.copy_read_failure = "fatal: bad object"
    host = host_for(checkouts, steps, script)
    await asyncio.wait_for(run(host), 5)

    unread = word_checks_unloadable(word_config_unread("fatal: bad object"))
    one, whole = replies.of("run_check")
    assert "Smoke" in one and one.endswith(f"\n\n{unread}")
    assert whole.endswith(f"\n\n{unread}")
    assert steps.names[:2] == ["Smoke", "Smoke"]
