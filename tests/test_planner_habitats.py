"""The planner's conversation with habitats enabled: it works in a fresh checkout of the base,
which never has the uploads, so the files a turn carries are named where it reads them, and its
place binds the uploads folder, which another conversational role's doesn't; a role working in
a copy works in a writable checkout kept for the conversation, not in the session's copies."""

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.planner import PlannerChat
from orbit.agent.application.role_copies import RoleCopies
from orbit.agent.application.run_mounts import RunMounts, RunPlace, RunSite
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.containers import BindMount
from orbit.agent.domain.mounts import UPLOADS_TARGET, Mount
from orbit.agent.domain.roles import Role
from orbit.agent.domain.uploads import AttachedPath
from orbit.protocol import PLANNER, Event, Settings
from tests.agent_fakes import (
    ROLES,
    FakeCopies,
    FakeTree,
    ScriptedLauncher,
    agents_for,
    chats,
)
from tests.habitat_fakes import FakeCheckouts, uploads_at

ARCHITECT = "architect"
EXPERIMENTER = "experimenter"
ROLES_WITH_ARCHITECT: dict[str, Role] = {
    **ROLES,
    ARCHITECT: ROLES[PLANNER].model_copy(update={"instructions": "You design.", "lane": "design"}),
    EXPERIMENTER: ROLES[PLANNER].model_copy(
        update={"instructions": "You try things.", "lane": "experiments", "workspace": "copy"}
    ),
}
NOW = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
SPEC = AttachedPath(".orbit/uploads/2026-12-14-spec.md", "text")


class RecordingMounts(RunMounts):
    """Run mounts that record each place they make in :attr:`places`, their checkouts made by
    :attr:`checkouts`."""

    def __init__(self, uploads: str) -> None:
        self.checkouts = FakeCheckouts()
        super().__init__("ws1", self.checkouts, "/state/mirrors/ws1.git", uploads_at(uploads))
        self.places: list[RunPlace] = []

    @asynccontextmanager
    async def materialize(
        self, mounts: Sequence[Mount], site: RunSite, keep: bool
    ) -> AsyncIterator[RunPlace]:
        async with super().materialize(mounts, site, keep) as place:
            self.places.append(place)
            yield place


async def unheard(event: Event) -> None:
    """Publish nothing."""


def chat_with_habitats(
    root: Path, role: str = PLANNER, turns: int = 1
) -> tuple[PlannerChat, ScriptedLauncher, RecordingMounts]:
    """A chat with the conversational ``role`` over the checkout ``root``, with habitats
    enabled, playing ``turns`` turns, and the launcher and mounts it uses."""
    mounts = RecordingMounts(str(root / ".orbit" / "uploads"))
    agents, launcher = agents_for(
        roles=ROLES_WITH_ARCHITECT, tree=FakeTree(), root=str(root), mounts=mounts
    )
    launcher.planner_turns = [chats] * turns
    chat = PlannerChat(AgentDesk(agents, unheard), Tasks(TaskBoard(), unheard), lambda: (), role)
    return chat, launcher, mounts


def given_copies(chat: PlannerChat) -> FakeCopies:
    """The copies ``chat`` is given as the session's, which it records making."""
    copies = FakeCopies()
    chat.copies = RoleCopies(copies, lambda: NOW, unheard)
    return copies


def attached_path(prompt: str) -> str:
    """The path the first ``Attached:`` line of ``prompt`` names."""
    line = prompt.splitlines()[0]
    assert line.startswith("Attached: ")
    return line.removeprefix("Attached: ").rsplit(" (", 1)[0]


async def test_with_habitats_the_planners_attached_paths_exist_from_its_cwd(
    tmp_path: Path,
) -> None:
    stored = tmp_path / SPEC.path
    stored.parent.mkdir(parents=True)
    stored.write_text("# Spec")
    chat, launcher, _ = chat_with_habitats(tmp_path)
    assert await chat.answer("Plan from it.", Settings(), attached=(SPEC,)) == "completed"
    launch = launcher.launches[-1]
    assert launch.cwd == "/state/checkouts/ws1/checkout-1"
    assert Path(launch.cwd, attached_path(launch.prompt)).is_file()


async def test_with_habitats_off_the_planners_note_names_the_upload_from_the_checkout() -> None:
    agents, launcher = agents_for(root="/src/app")
    launcher.planner_turns = [chats]
    chat = PlannerChat(AgentDesk(agents, unheard), Tasks(TaskBoard(), unheard), lambda: ())
    assert await chat.answer("Plan from it.", Settings(), attached=(SPEC,)) == "completed"
    launch = launcher.launches[-1]
    assert launch.cwd == "/src/app"
    assert launch.prompt.startswith("Attached: .orbit/uploads/2026-12-14-spec.md (text)")


async def test_the_planners_place_binds_the_uploads_folder(tmp_path: Path) -> None:
    chat, _, mounts = chat_with_habitats(tmp_path)
    await chat.answer("Plan.", Settings())
    uploads = BindMount(str(tmp_path / ".orbit" / "uploads"), UPLOADS_TARGET, "read-only")
    assert [uploads in place.binds for place in mounts.places] == [True]


async def test_another_conversational_roles_place_binds_no_uploads(tmp_path: Path) -> None:
    chat, _, mounts = chat_with_habitats(tmp_path, ARCHITECT)
    await chat.answer("Design.", Settings())
    assert len(mounts.places) == 1
    assert not any(bind.target == UPLOADS_TARGET for bind in mounts.places[0].binds)
    assert mounts.places[0].uploads is None


async def test_with_habitats_a_copy_roles_turn_runs_in_a_writable_checkout_it_binds(
    tmp_path: Path,
) -> None:
    chat, launcher, mounts = chat_with_habitats(tmp_path, EXPERIMENTER)
    copies = given_copies(chat)
    assert await chat.answer("Try it.", Settings()) == "completed"
    checkout = "/state/checkouts/ws1/copy-1"
    assert launcher.launches[-1].cwd == checkout
    assert BindMount(checkout, checkout, "writable") in mounts.places[0].binds
    assert copies.made == []
    await chat.close()


async def test_with_habitats_a_copy_role_keeps_its_checkout_for_the_next_turn(
    tmp_path: Path,
) -> None:
    chat, launcher, mounts = chat_with_habitats(tmp_path, EXPERIMENTER, turns=2)
    given_copies(chat)
    await chat.answer("Try it.", Settings())
    await chat.answer("Try again.", Settings())
    assert [launch.cwd for launch in launcher.launches] == ["/state/checkouts/ws1/copy-1"] * 2
    assert len(mounts.places) == 1
    await chat.close()


async def test_with_habitats_a_copy_roles_checkout_is_dropped_as_its_conversation_closes(
    tmp_path: Path,
) -> None:
    chat, _, mounts = chat_with_habitats(tmp_path, EXPERIMENTER)
    given_copies(chat)
    await chat.answer("Try it.", Settings())
    assert mounts.checkouts.dropped == []
    await chat.close()
    assert mounts.checkouts.dropped == ["/state/checkouts/ws1/copy-1"]


async def test_with_habitats_off_a_copy_role_runs_in_its_sessions_copy() -> None:
    agents, launcher = agents_for(roles=ROLES_WITH_ARCHITECT, root="/src/app")
    launcher.planner_turns = [chats]
    desk = AgentDesk(agents, unheard)
    chat = PlannerChat(desk, Tasks(TaskBoard(), unheard), lambda: (), EXPERIMENTER)
    copies = given_copies(chat)
    assert await chat.answer("Try it.", Settings()) == "completed"
    assert launcher.launches[-1].cwd == "/copies/copy-1"
    assert copies.made == ["/copies/copy-1"]
