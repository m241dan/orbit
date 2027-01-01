import asyncio
from collections.abc import Mapping
from dataclasses import dataclass

import pytest

from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.planner import PlannerChat
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.merge_holds import HeldPiece
from orbit.agent.domain.mounts import word_stale_checkout
from orbit.agent.domain.roles import Role
from orbit.protocol import EXPERIMENTER, PLANNER, Event, Notice, Settings, TurnEndReason
from tests.agent_fakes import ROLES, Call, FakeTree, ScriptedLauncher, build_desk
from tests.habitat_fakes import FakeCheckouts
from tests.habitat_path import LOCAL_MIRROR

LANDED = "landed"
LATER = "later"
SETTINGS = Settings()


@dataclass
class Moving:
    """A conversation of ``chat`` over its ``desk``, played by ``launcher``, whose checkouts
    ``checkouts`` are made from ``tree``, publishing to ``published``."""

    chat: PlannerChat
    desk: AgentDesk
    launcher: ScriptedLauncher
    checkouts: FakeCheckouts
    tree: FakeTree
    published: list[Event]

    @property
    def path(self) -> str:
        [(path, _)] = self.checkouts.made
        return path

    def notices(self) -> list[str]:
        return [event.message for event in self.published if isinstance(event, Notice)]


async def completes(call: Call) -> TurnEndReason:
    return "completed"


def moving_chat(
    checkouts: FakeCheckouts | None = None,
    roles: Mapping[str, Role] = ROLES,
    role: str = PLANNER,
) -> Moving:
    published: list[Event] = []

    async def publish(event: Event) -> None:
        published.append(event)

    tree = FakeTree()
    made = FakeCheckouts() if checkouts is None else checkouts
    desk, launcher = build_desk(
        publish, roles=roles, tree=tree, habitat_checkouts=HabitatCheckouts(made, LOCAL_MIRROR)
    )
    launcher.planner_turns = [completes] * 4
    chat = PlannerChat(desk, Tasks(TaskBoard(), publish), lambda: ("Ruff lint",), role)
    return Moving(chat, desk, launcher, made, tree, published)


EXPERIMENTER_ROLE = ROLES[PLANNER].model_copy(update={"consults": (), "instructions": "Try."})


@pytest.mark.parametrize(
    ("role", "roles"),
    [(PLANNER, ROLES), (EXPERIMENTER, {**ROLES, EXPERIMENTER: EXPERIMENTER_ROLE})],
)
async def test_a_landing_after_a_conversations_turn_moves_its_checkout_before_the_next(
    role: str, roles: Mapping[str, Role]
) -> None:
    moving = moving_chat(roles=roles, role=role)
    await moving.chat.answer("Plan.", SETTINGS)
    moving.tree.base = LANDED

    await moving.chat.answer("Review the phase.", SETTINGS)
    await moving.chat.close()

    assert moving.checkouts.moves == [(moving.path, LANDED)]
    assert moving.checkouts.made == [(moving.path, FakeTree.base)]


async def test_a_turn_with_nothing_landed_leaves_the_checkout_unmoved() -> None:
    moving = moving_chat()
    await moving.chat.answer("Plan.", SETTINGS)

    await moving.chat.answer("Plan more.", SETTINGS)
    await moving.chat.close()

    assert moving.checkouts.moves == []


async def test_a_moved_conversation_resumes_in_the_same_directory() -> None:
    moving = moving_chat()
    await moving.chat.answer("Plan.", SETTINGS)
    moving.tree.base = LANDED

    await moving.chat.answer("Review the phase.", SETTINGS)
    await moving.chat.close()

    first, second = moving.launcher.launches
    assert moving.launcher.resumed == [None, f"conversation-{first.agent.id}"]
    assert (second.cwd, second.workdir) == (first.cwd, first.workdir)
    assert moving.notices() == []


async def test_work_waiting_behind_a_merge_hold_is_left_out_of_the_moved_checkout() -> None:
    moving = moving_chat()
    await moving.chat.answer("Plan.", SETTINGS)
    await moving.tree.prepare(False)
    await moving.tree.commit("Add A.")
    moving.desk.held_pieces = lambda: (HeldPiece(1, ("Add A.",)),)
    moving.tree.base = LANDED

    await moving.chat.answer("Review the phase.", SETTINGS)
    await moving.chat.close()

    assert moving.checkouts.heads[moving.path] == LANDED


async def test_a_landing_during_a_turn_reaches_the_checkout_only_at_the_next_turn() -> None:
    moving = moving_chat()
    seen: list[str] = []

    async def lands_midway(call: Call) -> TurnEndReason:
        seen.append(moving.checkouts.heads[moving.path])
        moving.tree.base = LATER
        seen.append(moving.checkouts.heads[moving.path])
        return "completed"

    moving.launcher.planner_turns = [completes, lands_midway, completes]
    await moving.chat.answer("Plan.", SETTINGS)
    moving.tree.base = LANDED

    await moving.chat.answer("Review the phase.", SETTINGS)
    await moving.chat.answer("Review the next.", SETTINGS)
    await moving.chat.close()

    assert seen == [LANDED, LANDED]
    assert moving.checkouts.heads[moving.path] == LATER


async def test_a_failed_move_runs_the_turn_on_the_old_checkout_with_a_notice() -> None:
    moving = moving_chat()
    await moving.chat.answer("Plan.", SETTINGS)
    moving.checkouts.move_failure = "git broke"
    moving.tree.base = LANDED

    reason = await moving.chat.answer("Review the phase.", SETTINGS)
    await moving.chat.close()

    assert reason == "completed"
    assert len(moving.launcher.launches) == 2
    assert moving.checkouts.heads[moving.path] == FakeTree.base
    assert moving.notices() == [word_stale_checkout(PLANNER, "git broke")]


async def test_the_turn_after_a_failed_move_moves_the_checkout_again() -> None:
    moving = moving_chat()
    await moving.chat.answer("Plan.", SETTINGS)
    moving.checkouts.move_failure = "git broke"
    moving.tree.base = LANDED
    await moving.chat.answer("Review the phase.", SETTINGS)
    moving.checkouts.move_failure = None

    await moving.chat.answer("Review it again.", SETTINGS)
    await moving.chat.close()

    assert moving.checkouts.heads[moving.path] == LANDED
    assert len(moving.notices()) == 1


class GatedMoves(FakeCheckouts):
    """:class:`FakeCheckouts` whose moves wait for :attr:`gate` once :attr:`reached` is set."""

    def __init__(self) -> None:
        super().__init__()
        self.reached = asyncio.Event()
        self.gate = asyncio.Event()

    async def move(self, path: str, commit: str) -> None:
        self.reached.set()
        await self.gate.wait()
        await super().move(path, commit)


async def test_a_turn_cancelled_while_moving_leaves_the_old_commit_for_the_next_to_move() -> None:
    checkouts = GatedMoves()
    moving = moving_chat(checkouts)
    await moving.chat.answer("Plan.", SETTINGS)
    moving.tree.base = LANDED
    turn = asyncio.create_task(moving.chat.answer("Review the phase.", SETTINGS))
    await asyncio.wait_for(checkouts.reached.wait(), timeout=10)
    turn.cancel()
    assert await turn == "cancelled"
    assert checkouts.heads[moving.path] == FakeTree.base

    checkouts.gate.set()
    await moving.chat.answer("Review it again.", SETTINGS)
    await moving.chat.close()

    assert checkouts.heads[moving.path] == LANDED
    assert len(moving.launcher.launches) == 2


async def test_a_conversation_without_a_checkout_has_nothing_to_move() -> None:
    roles = {**ROLES, PLANNER: ROLES[PLANNER].model_copy(update={"workspace": "none"})}
    moving = moving_chat(roles=roles)
    await moving.chat.answer("Plan.", SETTINGS)
    moving.tree.base = LANDED

    await moving.chat.answer("Review the phase.", SETTINGS)
    await moving.chat.close()

    assert (moving.checkouts.made, moving.checkouts.moves) == ([], [])
    assert moving.notices() == []
