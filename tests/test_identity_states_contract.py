from dataclasses import replace
from pathlib import Path

import pytest

from orbit.agent.application.ports import IdentityStateFailed, IdentityStates
from orbit.agent.domain.mounts import AGENT_IDENTITY, RunKey, find_run_conversation_root
from orbit.agent.external.identity_homes import IdentityHomes
from tests.habitat_fakes import FakeIdentityStates


@pytest.fixture(params=["fake", "homes"])
def states(request: pytest.FixtureRequest, tmp_path: Path) -> IdentityStates:
    if request.param == "fake":
        return FakeIdentityStates()
    (tmp_path / "state").mkdir()
    return IdentityHomes(tmp_path / "state", tmp_path / "own")


RUN = RunKey("serve-1", "ws1", "agent-1")


async def test_a_runs_folder_is_under_the_identitys_root_by_orbit_workspace_run_and_runtime(
    states: IdentityStates,
) -> None:
    root = await states.prepare(AGENT_IDENTITY, "claude")

    folder = await states.prepare_run_conversation(AGENT_IDENTITY, "claude", RUN)

    assert folder == find_run_conversation_root(root, RUN, "claude")


async def test_one_run_gets_one_folder_and_two_runs_or_orbits_two(states: IdentityStates) -> None:
    first = await states.prepare_run_conversation(AGENT_IDENTITY, "claude", RUN)
    again = await states.prepare_run_conversation(AGENT_IDENTITY, "claude", RUN)
    other = await states.prepare_run_conversation(
        AGENT_IDENTITY, "claude", replace(RUN, run_id="agent-2")
    )
    elsewhere = await states.prepare_run_conversation(
        AGENT_IDENTITY, "claude", replace(RUN, orbit_id="chat-1")
    )

    assert first == again
    assert len({first, other, elsewhere}) == 3


@pytest.mark.parametrize(
    "run",
    [replace(RUN, workspace_id="../x"), replace(RUN, run_id="a/b"), replace(RUN, orbit_id="")],
)
async def test_an_orbit_workspace_or_run_that_isnt_one_path_segment_is_refused(
    states: IdentityStates, run: RunKey
) -> None:
    with pytest.raises(IdentityStateFailed):
        await states.prepare_run_conversation(AGENT_IDENTITY, "claude", run)
    with pytest.raises(IdentityStateFailed):
        await states.remove_run_conversation(AGENT_IDENTITY, run)


async def test_removing_the_runs_of_an_orbit_that_isnt_one_path_segment_is_refused(
    states: IdentityStates,
) -> None:
    with pytest.raises(IdentityStateFailed):
        await states.remove_run_conversations(AGENT_IDENTITY, "..")


async def test_removing_run_folders_that_arent_there_is_no_error(states: IdentityStates) -> None:
    await states.remove_run_conversation(AGENT_IDENTITY, RUN)
    await states.remove_run_conversations(AGENT_IDENTITY, "serve-1")


async def test_a_run_folder_can_be_made_again_after_it_and_every_other_of_its_orbit_is_removed(
    states: IdentityStates,
) -> None:
    folder = await states.prepare_run_conversation(AGENT_IDENTITY, "kiro", RUN)

    await states.remove_run_conversation(AGENT_IDENTITY, RUN)
    remade = await states.prepare_run_conversation(AGENT_IDENTITY, "kiro", RUN)
    await states.remove_run_conversations(AGENT_IDENTITY, "serve-1")

    assert remade == folder
    assert await states.prepare_run_conversation(AGENT_IDENTITY, "kiro", RUN) == folder


async def test_removing_dead_runs_keeps_a_held_chats_run_folder_and_finds_none_once_it_is_gone(
    states: IdentityStates,
) -> None:
    run = replace(RUN, orbit_id="chat-1")
    folder = await states.prepare_run_conversation(AGENT_IDENTITY, "claude", run)

    await states.remove_dead_run_conversations(AGENT_IDENTITY)
    kept = await states.prepare_run_conversation(AGENT_IDENTITY, "claude", run)
    await states.remove_run_conversation(AGENT_IDENTITY, run)
    await states.remove_dead_run_conversations(AGENT_IDENTITY)

    assert kept == folder
    assert await states.prepare_run_conversation(AGENT_IDENTITY, "claude", run) == folder


async def test_removing_dead_runs_where_there_are_none_is_no_error(states: IdentityStates) -> None:
    await states.remove_dead_run_conversations(AGENT_IDENTITY)
