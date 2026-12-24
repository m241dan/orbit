from contextlib import ExitStack
from pathlib import Path

from orbit.agent.application.connection import SessionConnection
from orbit.agent.application.control_plane import ControlPlane
from orbit.agent.domain.storage import StorageSettings
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.cli.backend import Backend, UserConfig, build_habitat_runtime
from orbit.cli.served import _workspaces
from orbit.protocol import Event
from tests.agent_fakes import PLANE_PARTS
from tests.connection_helpers import taken
from tests.plane_fakes import payloads
from tests.waiting import eventually

FLAGS = Backend(None, None, None, False, False, new=False, name=None)
NO_USER_CONFIG = UserConfig(Path("/nonexistent/config"), StorageSettings())


def serving(
    stack: ExitStack,
    store: SqliteStore,
    clones: Path,
    flags: Backend = FLAGS,
    user: UserConfig = NO_USER_CONFIG,
) -> ControlPlane:
    runtime = build_habitat_runtime(user.habitats)
    return ControlPlane(
        workspaces=_workspaces(stack, flags, store, user, runtime, clones), parts=PLANE_PARTS
    )


async def until(connection: SessionConnection, kind: type[Event]) -> list[Event]:
    events: list[Event] = []

    def arrived() -> bool:
        events.extend(payloads(taken(connection)))
        return any(isinstance(event, kind) for event in events)

    await eventually(arrived)
    return events
