import pytest

from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.ports import TreeFailed
from orbit.agent.application.role_workspace import enter_review_place, place_for
from orbit.agent.domain.roles import Workspace
from orbit.execution import ignore_awaited
from orbit.protocol.habitats import NOT_A_REPOSITORY, word_work_refusal
from tests.agent_fakes import NO_TREE, desk_for

REFUSAL = f"^{word_work_refusal(NOT_A_REPOSITORY)}$".replace(".", r"\.")


def desk_in_directory() -> AgentDesk:
    desk = desk_for(ignore_awaited, tree=NO_TREE)
    assert (desk.agents.tree, desk.agents.mounts) == (None, None)
    return desk


@pytest.mark.parametrize("where", ["worktree", "snapshot", "checkout", "none", "copy"])
async def test_in_a_plain_directory_no_place_is_made_for_a_run_whatever_its_workspace(
    where: Workspace,
) -> None:
    with pytest.raises(TreeFailed, match=REFUSAL):
        async with place_for(where, desk_in_directory()):
            pytest.fail("A place was made.")


@pytest.mark.parametrize("where", ["snapshot", "copy"])
async def test_in_a_plain_directory_no_place_is_made_for_a_review_of_a_commit(
    where: Workspace,
) -> None:
    with pytest.raises(TreeFailed, match=REFUSAL):
        async with enter_review_place(desk_in_directory(), where, "c1"):
            pytest.fail("A place was made.")
