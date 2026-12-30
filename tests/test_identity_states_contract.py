from pathlib import Path

import pytest

from orbit.agent.application.ports import IdentityStateFailed, IdentityStates
from orbit.agent.domain.mounts import AGENT_IDENTITY, find_run_conversation_root
from orbit.agent.external.identity_homes import IdentityHomes
from tests.habitat_fakes import FakeIdentityStates


@pytest.fixture(params=["fake", "homes"])
def states(request: pytest.FixtureRequest, tmp_path: Path) -> IdentityStates:
    if request.param == "fake":
        return FakeIdentityStates()
    (tmp_path / "state").mkdir()
    return IdentityHomes(tmp_path / "state", tmp_path / "own")


async def test_a_runs_folder_is_under_the_identitys_root_by_workspace_run_and_runtime(
    states: IdentityStates,
) -> None:
    root = await states.prepare(AGENT_IDENTITY, "claude")

    folder = await states.prepare_run_conversation(AGENT_IDENTITY, "claude", "ws1", "agent-1")

    assert folder == find_run_conversation_root(root, "ws1", "agent-1", "claude")


async def test_one_run_gets_one_folder_and_two_runs_two(states: IdentityStates) -> None:
    first = await states.prepare_run_conversation(AGENT_IDENTITY, "claude", "ws1", "agent-1")
    again = await states.prepare_run_conversation(AGENT_IDENTITY, "claude", "ws1", "agent-1")
    other = await states.prepare_run_conversation(AGENT_IDENTITY, "claude", "ws1", "agent-2")

    assert first == again != other


@pytest.mark.parametrize(("workspace_id", "run_id"), [("../x", "agent-1"), ("ws1", "a/b")])
async def test_a_workspace_or_run_that_isnt_one_path_segment_is_refused(
    states: IdentityStates, workspace_id: str, run_id: str
) -> None:
    with pytest.raises(IdentityStateFailed):
        await states.prepare_run_conversation(AGENT_IDENTITY, "claude", workspace_id, run_id)
    with pytest.raises(IdentityStateFailed):
        await states.remove_run_conversation(AGENT_IDENTITY, workspace_id, run_id)


async def test_removing_run_folders_that_arent_there_is_no_error(states: IdentityStates) -> None:
    await states.remove_run_conversation(AGENT_IDENTITY, "ws1", "agent-1")
    await states.remove_run_conversations(AGENT_IDENTITY)


async def test_a_run_folder_can_be_made_again_after_it_and_every_other_is_removed(
    states: IdentityStates,
) -> None:
    folder = await states.prepare_run_conversation(AGENT_IDENTITY, "kiro", "ws1", "agent-1")

    await states.remove_run_conversation(AGENT_IDENTITY, "ws1", "agent-1")
    remade = await states.prepare_run_conversation(AGENT_IDENTITY, "kiro", "ws1", "agent-1")
    await states.remove_run_conversations(AGENT_IDENTITY)

    assert remade == folder
    assert await states.prepare_run_conversation(AGENT_IDENTITY, "kiro", "ws1", "agent-1") == folder
