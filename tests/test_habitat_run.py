"""Reading habitats and building one through a control plane, as ``orbit habitat`` does: each
workspace viewed in turn, one listing no session shown with no habitat, and the refusals, a
link that can't send, and the link's moves that settle nothing along the way."""

import asyncio
from collections.abc import Sequence

from orbit.headless.batch_progress import Failed
from orbit.headless.habitat_progress import Proven, WorkspaceHabitat
from orbit.headless.habitat_run import build_habitat, read_habitats
from orbit.protocol import (
    UNKNOWN,
    Attach,
    BuildHabitat,
    Catalog,
    CommandAccepted,
    CommandEnvelope,
    Connected,
    Event,
    HabitatChanged,
    Hello,
    NotConnected,
    WorkspaceEntry,
)
from tests.overview_fakes import (
    CLIENT,
    REPOSITORY,
    WORKSPACE,
    FakeConnection,
    catalog,
    refusing,
)

PROVEN = HabitatChanged(workspace_id=WORKSPACE, state="proven", source="repository")


class Unsendable(FakeConnection):
    """A connection whose link is down, so nothing can be sent."""

    async def send(self, envelope: CommandEnvelope, /) -> None:
        raise NotConnected


async def test_a_link_that_cant_send_fails_reading_and_building() -> None:
    connection = Unsendable()

    assert await read_habitats(connection, connection, CLIENT, None) == Failed(str(NotConnected()))
    assert await build_habitat(connection, connection, CLIENT, WORKSPACE, print) == Failed(
        str(NotConnected())
    )


async def test_a_refused_greeting_fails_reading_and_building() -> None:
    connection = FakeConnection({Hello: refusing(UNKNOWN, "Who?")})
    again = FakeConnection({Hello: refusing(UNKNOWN, "Who?")})

    assert await read_habitats(connection, connection, CLIENT, None) == Failed("Who?")
    assert await build_habitat(again, again, CLIENT, WORKSPACE, print) == Failed("Who?")


async def test_a_refused_attach_fails_reading_and_building() -> None:
    connection = FakeConnection({Attach: refusing(UNKNOWN, "No session.")})
    again = FakeConnection({Attach: refusing(UNKNOWN, "No session.")})

    assert await read_habitats(connection, connection, CLIENT, None) == Failed("No session.")
    assert await build_habitat(again, again, CLIENT, WORKSPACE, print) == Failed("No session.")
    assert not any(isinstance(command, BuildHabitat) for command in again.commands)


async def test_building_a_workspace_not_served_fails_sending_no_build() -> None:
    connection = FakeConnection()

    outcome = await build_habitat(connection, connection, CLIENT, "/elsewhere", print)

    assert outcome == Failed("No workspace /elsewhere is served by the orbit serve running here.")
    assert not any(isinstance(command, BuildHabitat) for command in connection.commands)


async def test_a_workspace_listing_no_session_is_shown_with_no_habitat_without_a_link() -> None:
    connection = FakeConnection({Hello: lambda command_id: (catalog(sessions=()),)})

    habitats = await read_habitats(connection, None, CLIENT, REPOSITORY)

    assert isinstance(habitats, tuple)
    [shown] = habitats
    assert shown == WorkspaceHabitat(
        WorkspaceEntry(id=WORKSPACE, label="project", path=REPOSITORY, sessions=()), None
    )
    assert not any(isinstance(command, Attach) for command in connection.commands)


async def test_a_link_moving_up_while_following_settles_nothing() -> None:
    connection = FakeConnection()

    def accept_while_the_link_moves(command_id: str) -> Sequence[Event]:
        connection.move_link(Connected("ws://orbit"))
        return (CommandAccepted(command_id=command_id), PROVEN)

    connection.answers[BuildHabitat] = accept_while_the_link_moves
    lines: list[str] = []

    outcome = await build_habitat(connection, connection, CLIENT, WORKSPACE, lines.append)

    assert outcome == Proven()
    assert lines == ["Habitat proven."]


async def test_a_workspace_removed_while_its_build_is_followed_fails_saying_so() -> None:
    connection = FakeConnection()

    def accept_then_remove(command_id: str) -> Sequence[Event]:
        building = PROVEN.model_copy(update={"state": "building"})
        gone = Catalog(workspaces=(), agents=(), triggers=(), lanes=())
        return (CommandAccepted(command_id=command_id), building, gone)

    connection.answers[BuildHabitat] = accept_then_remove
    lines: list[str] = []

    outcome = await asyncio.wait_for(
        build_habitat(connection, connection, CLIENT, WORKSPACE, lines.append), 2
    )

    assert outcome == Failed(
        f"The workspace {WORKSPACE} is no longer served, so its habitat's build was stopped."
    )
    assert lines == ["Habitat building."]
