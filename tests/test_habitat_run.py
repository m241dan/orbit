import asyncio
from collections.abc import Sequence

from orbit.headless.exchange import Channel, Greeting
from orbit.headless.exchange_progress import CLOSED, Failed
from orbit.headless.habitat_progress import (
    HELLO_ID,
    Broken,
    Proven,
    WorkspaceHabitat,
    WorkspaceMemory,
)
from orbit.headless.habitat_run import (
    build_habitat,
    confirm_habitat,
    read_habitats,
    read_memory_uses,
)
from orbit.protocol import (
    UNKNOWN,
    Attach,
    BuildHabitat,
    Catalog,
    CommandAccepted,
    ConfirmHabitat,
    Connected,
    Event,
    HabitatChanged,
    HabitatProgress,
    Hello,
    MemoryUse,
    ReadMemoryUse,
    RoleMemoryUse,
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

GREETING = Greeting(CLIENT, HELLO_ID)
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


def habitat_of(workspace_id: str) -> HabitatChanged:
    return HabitatChanged(workspace_id=workspace_id, state="proven", source="repository")


def spread(refused: str | None = None) -> FakeConnection:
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
    return [command.workspace for command in connection.commands if isinstance(command, Attach)]


async def test_a_refused_attach_fails_reading_and_building() -> None:
    connection = FakeConnection({Attach: refusing(UNKNOWN, "No session.")})
    again = FakeConnection({Attach: refusing(UNKNOWN, "No session.")})

    assert await read_habitats(Channel(connection, connection, GREETING), None) == Failed(
        "No session."
    )
    assert await build_habitat(Channel(again, again, GREETING), WORKSPACE, print) == Failed(
        "No session."
    )
    assert not any(isinstance(command, BuildHabitat) for command in again.commands)


async def test_building_a_workspace_not_served_fails_sending_no_build() -> None:
    connection = FakeConnection()

    outcome = await build_habitat(Channel(connection, connection, GREETING), "/elsewhere", print)

    assert outcome == Failed("No workspace /elsewhere is served by the orbit serve running here.")
    assert not any(isinstance(command, BuildHabitat) for command in connection.commands)


async def test_a_workspace_listing_no_session_is_shown_with_no_habitat_without_a_link() -> None:
    connection = FakeConnection({Hello: lambda command_id: (catalog(sessions=()),)})

    habitats = await read_habitats(Channel(connection, None, GREETING), REPOSITORY)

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

    outcome = await build_habitat(
        Channel(connection, connection, GREETING), WORKSPACE, lines.append
    )

    assert outcome == Proven()
    assert lines == ["Habitat proven."]


async def test_build_lines_are_said_in_order_across_progress_events() -> None:
    connection = FakeConnection(
        {
            BuildHabitat: lambda command_id: (
                CommandAccepted(command_id=command_id),
                HabitatProgress(workspace_id=WORKSPACE, phase="build", line="step 1"),
                HabitatProgress(workspace_id="elsewhere", phase="build", line="not ours"),
                HabitatProgress(workspace_id=WORKSPACE, phase="build", line="step 2"),
                HabitatProgress(workspace_id=WORKSPACE, phase="prove", line="checks"),
                PROVEN,
            )
        }
    )
    lines: list[str] = []

    outcome = await asyncio.wait_for(
        build_habitat(Channel(connection, connection, GREETING), WORKSPACE, lines.append), 2
    )

    assert outcome == Proven()
    assert lines == ["build: step 1", "build: step 2", "prove: checks", "Habitat proven."]


async def test_a_link_closing_mid_build_fails_after_the_lines_said() -> None:
    connection = FakeConnection()

    def progress_then_close(command_id: str) -> Sequence[Event]:
        connection.tell(HabitatProgress(workspace_id=WORKSPACE, phase="build", line="step 1"))
        connection.end()
        return (CommandAccepted(command_id=command_id),)

    connection.answers[BuildHabitat] = progress_then_close
    lines: list[str] = []

    outcome = await asyncio.wait_for(
        build_habitat(Channel(connection, connection, GREETING), WORKSPACE, lines.append), 2
    )

    assert outcome == Failed(CLOSED)
    assert lines == ["build: step 1"]


async def test_a_broken_build_is_returned_once_set_with_its_failure_said() -> None:
    broken = HabitatChanged(
        workspace_id=WORKSPACE, state="broken", source="repository", failure="no compiler"
    )
    connection = FakeConnection(
        {BuildHabitat: lambda command_id: (CommandAccepted(command_id=command_id), broken, PROVEN)}
    )
    lines: list[str] = []

    outcome = await asyncio.wait_for(
        build_habitat(Channel(connection, connection, GREETING), WORKSPACE, lines.append), 2
    )

    assert outcome == Broken()
    assert lines[-1] == "  no compiler"


async def test_a_refused_build_is_returned_as_its_failure() -> None:
    connection = FakeConnection({BuildHabitat: refusing(UNKNOWN, "Already building.")})
    lines: list[str] = []

    outcome = await asyncio.wait_for(
        build_habitat(Channel(connection, connection, GREETING), WORKSPACE, lines.append), 2
    )

    assert outcome == Failed("Already building.")
    assert lines == []


async def test_each_workspace_is_read_in_catalog_order_with_its_own_habitat() -> None:
    connection = spread()

    habitats = await asyncio.wait_for(read_habitats(Channel(connection, None, GREETING), None), 2)

    [w1, w2, w3] = SPREAD.workspaces
    assert habitats == (
        WorkspaceHabitat(w1, habitat_of("w1")),
        WorkspaceHabitat(w2, None),
        WorkspaceHabitat(w3, habitat_of("w3")),
    )
    assert attached(connection) == ["w1", "w3"]


async def test_a_refused_attach_after_the_first_workspace_fails_reading() -> None:
    connection = spread(refused="w3")

    habitats = await asyncio.wait_for(read_habitats(Channel(connection, None, GREETING), None), 2)

    assert habitats == Failed("No session in w3.")
    assert attached(connection) == ["w1", "w3"]


async def test_confirming_in_a_workspace_not_served_fails_sending_no_confirmation() -> None:
    connection = FakeConnection()

    outcome = await confirm_habitat(Channel(connection, connection, GREETING), "/elsewhere", print)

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

    outcome = await confirm_habitat(Channel(connection, None, GREETING), REPOSITORY, said.append)

    assert outcome == Failed("Nothing waits.")
    assert connection.commands[-1] == ConfirmHabitat(workspace_id=WORKSPACE)
    assert said == []


def memory_use_of(workspace_id: str) -> MemoryUse:
    role = RoleMemoryUse(
        role="coder", turns=1, typical_mb=100, highest_mb=100, held_mb=1024, kills=0
    )
    return MemoryUse(workspace_id=workspace_id, roles=(role,))


def spread_memory(refused: str | None = None) -> FakeConnection:
    connection = spread()

    def read(command_id: str) -> Sequence[Event]:
        asked = connection.commands[-1]
        assert isinstance(asked, ReadMemoryUse)
        if asked.workspace_id == refused:
            return refusing(UNKNOWN, f"No workspace {refused}.")(command_id)
        others = memory_use_of("elsewhere")
        return (others, memory_use_of(asked.workspace_id), CommandAccepted(command_id=command_id))

    connection.answers[ReadMemoryUse] = read
    return connection


def memory_asked(connection: FakeConnection) -> list[str]:
    return [
        command.workspace_id
        for command in connection.commands
        if isinstance(command, ReadMemoryUse)
    ]


async def test_each_workspaces_memory_use_is_read_in_catalog_order_without_attaching() -> None:
    connection = spread_memory()

    memories = await asyncio.wait_for(
        read_memory_uses(Channel(connection, None, GREETING), None), 2
    )

    [w1, w2, w3] = SPREAD.workspaces
    assert memories == (
        WorkspaceMemory(w1, memory_use_of("w1")),
        WorkspaceMemory(w2, memory_use_of("w2")),
        WorkspaceMemory(w3, memory_use_of("w3")),
    )
    assert attached(connection) == []


async def test_a_named_workspace_alone_has_its_memory_use_read() -> None:
    connection = spread_memory()

    memories = await asyncio.wait_for(
        read_memory_uses(Channel(connection, None, GREETING), "/code/w2"), 2
    )

    assert memories == (WorkspaceMemory(SPREAD.workspaces[1], memory_use_of("w2")),)
    assert memory_asked(connection) == ["w2"]


async def test_reading_the_memory_of_a_workspace_not_served_fails_asking_nothing() -> None:
    connection = spread_memory()

    memories = await read_memory_uses(Channel(connection, None, GREETING), "/elsewhere")

    assert memories == Failed("No workspace /elsewhere is served by the orbit serve running here.")
    assert memory_asked(connection) == []


async def test_a_refused_memory_read_after_the_first_workspace_fails_reading() -> None:
    connection = spread_memory(refused="w2")

    memories = await asyncio.wait_for(
        read_memory_uses(Channel(connection, None, GREETING), None), 2
    )

    assert memories == Failed("No workspace w2.")
    assert memory_asked(connection) == ["w1", "w2"]
