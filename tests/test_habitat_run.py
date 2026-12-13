"""Reading habitats and building one through a control plane, as ``orbit habitat`` does: each
workspace viewed in turn, one listing no session shown with no habitat, and the refusals, a
link that can't send, and the link's moves that settle nothing along the way."""

import asyncio
from collections.abc import Sequence

from orbit.headless.batch_progress import Failed
from orbit.headless.habitat_progress import Proven, WorkspaceHabitat
from orbit.headless.habitat_run import build_habitat, confirm_habitat, read_habitats
from orbit.protocol import (
    UNKNOWN,
    Attach,
    BuildHabitat,
    Catalog,
    CommandAccepted,
    CommandEnvelope,
    ConfirmHabitat,
    Connected,
    Event,
    HabitatChanged,
    Hello,
    NotConnected,
    Welcome,
    WorkspaceEntry,
)
from tests.overview_fakes import (
    CLIENT,
    REPOSITORY,
    WORKSPACE,
    FakeConnection,
    catalog,
    refusing,
    session_summary,
    snapshot,
)

PROVEN = HabitatChanged(workspace_id=WORKSPACE, state="proven", source="repository")


SPREAD = Catalog(
    workspaces=tuple(
        WorkspaceEntry(
            id=workspace_id, label=workspace_id, path=f"/code/{workspace_id}", sessions=sessions
        )
        for workspace_id, sessions in (
            ("w1", (session_summary(),)),
            ("w2", ()),
            ("w3", (session_summary(),)),
        )
    ),
    agents=(),
    triggers=(),
    lanes=(),
)
"""A catalog of three workspaces, the second listing no session."""


def habitat_of(workspace_id: str) -> HabitatChanged:
    """The habitat the snapshot of the workspace ``workspace_id`` carries, its own."""
    return HabitatChanged(workspace_id=workspace_id, state="proven", source="repository")


def spread(refused: str | None = None) -> FakeConnection:
    """A connection to a control plane serving :data:`SPREAD`, answering each ``Attach`` with
    the snapshot of the workspace it names, carrying that workspace's own habitat, but for the
    workspace ``refused``, if given, whose ``Attach`` it refuses."""
    connection = FakeConnection()

    def view(command_id: str) -> Sequence[Event]:
        attach = connection.commands[-1]
        assert isinstance(attach, Attach)
        if attach.workspace == refused:
            return refusing(UNKNOWN, f"No session in {refused}.")(command_id)
        return (snapshot().model_copy(update={"habitat": habitat_of(attach.workspace)}),)

    connection.answers[Hello] = lambda command_id: (
        Welcome(command_id=command_id, server_version="1.0"),
        SPREAD,
    )
    connection.answers[Attach] = view
    return connection


def attached(connection: FakeConnection) -> list[str]:
    """The workspaces of the ``Attach`` commands sent through ``connection``, in order."""
    return [command.workspace for command in connection.commands if isinstance(command, Attach)]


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


async def test_each_workspace_is_read_in_catalog_order_with_its_own_habitat() -> None:
    connection = spread()

    habitats = await asyncio.wait_for(read_habitats(connection, None, CLIENT, None), 2)

    [w1, w2, w3] = SPREAD.workspaces
    assert habitats == (
        WorkspaceHabitat(w1, habitat_of("w1")),
        WorkspaceHabitat(w2, None),
        WorkspaceHabitat(w3, habitat_of("w3")),
    )
    assert attached(connection) == ["w1", "w3"]


async def test_a_refused_attach_after_the_first_workspace_fails_reading() -> None:
    connection = spread(refused="w3")

    habitats = await asyncio.wait_for(read_habitats(connection, None, CLIENT, None), 2)

    assert habitats == Failed("No session in w3.")
    assert attached(connection) == ["w1", "w3"]


async def test_confirming_in_a_workspace_not_served_fails_sending_no_confirmation() -> None:
    connection = FakeConnection()

    outcome = await confirm_habitat(connection, connection, CLIENT, "/elsewhere", print)

    assert outcome == Failed("No workspace /elsewhere is served by the orbit serve running here.")
    assert not any(isinstance(command, ConfirmHabitat) for command in connection.commands)


async def test_confirming_in_a_workspace_with_no_habitat_sends_nothing_to_confirm() -> None:
    connection = FakeConnection(
        {
            Hello: lambda command_id: (catalog(sessions=()),),
            ConfirmHabitat: refusing(UNKNOWN, "Nothing waits."),
        }
    )
    said: list[str] = []

    outcome = await confirm_habitat(connection, None, CLIENT, REPOSITORY, said.append)

    assert outcome == Failed("Nothing waits.")
    assert connection.commands[-1] == ConfirmHabitat(workspace_id=WORKSPACE)
    assert said == []
