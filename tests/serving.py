"""A control plane serving the workspaces frontends add, over a real store and git, as ``orbit
serve`` does, for the tests that clone and purge them."""

from contextlib import ExitStack
from pathlib import Path

from orbit.agent.application.connection import SessionConnection
from orbit.agent.application.control_plane import ControlPlane
from orbit.agent.domain.storage import StorageSettings
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.cli.backend import Backend, UserConfig, build_habitat_runtime
from orbit.cli.served import _workspaces
from orbit.protocol import Event
from tests.connection_helpers import taken
from tests.plane_fakes import payloads
from tests.waiting import eventually

FLAGS = Backend(None, None, None, False, False, new=False, name=None)
NO_USER_CONFIG = UserConfig(Path("/nonexistent/config"), StorageSettings())
"""The user config of a server without one."""


def serving(
    stack: ExitStack,
    store: SqliteStore,
    clones: Path,
    flags: Backend = FLAGS,
    user: UserConfig = NO_USER_CONFIG,
) -> ControlPlane:
    """A control plane serving no workspace yet, cloning into ``clones``, its workspaces' hosts
    made as ``flags`` ask over the ``user`` config."""
    runtime = build_habitat_runtime(user.habitats)
    return ControlPlane(workspaces=_workspaces(stack, flags, store, user, runtime, clones))


async def until(connection: SessionConnection, kind: type[Event]) -> list[Event]:
    """What's queued for ``connection`` up to the first event of ``kind``."""
    events: list[Event] = []

    def arrived() -> bool:
        events.extend(payloads(taken(connection)))
        return any(isinstance(event, kind) for event in events)

    await eventually(arrived)
    return events
