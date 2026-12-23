import json
from datetime import UTC, datetime
from typing import Any

from orbit.agent.application.workspace_host import HostParts, WorkspaceHost
from orbit.agent.domain.runtimes import CLAUDE
from orbit.agent.domain.sessions import SavedConversation, SessionRecord
from orbit.agent.domain.triggers import Trigger
from orbit.protocol import (
    CODER,
    ActivateSession,
    ErrorOccurred,
    Event,
    EventEnvelope,
    NewSession,
    Notice,
    TasksChanged,
    TaskState,
)
from tests.agent_fakes import (
    TRIGGERS,
    FakeStore,
    FakeTree,
    Script,
    ScriptedLauncher,
    Stop,
    Ticks,
    agents_for,
    send,
    split_checking,
    split_on_habitat_path,
    until_marked,
)

YESTERDAY = datetime(2026, 10, 16, 18, 2, tzinfo=UTC)


EARLIER = datetime(2026, 10, 15, 9, 0, tzinfo=UTC)


def saved(session_id: str, *tasks: TaskState, **fields: Any) -> SessionRecord:
    record = SessionRecord(
        id=session_id, name=session_id, created=EARLIER, last_active=YESTERDAY, tasks=tasks
    )
    return record.model_copy(update=fields)


def on_claude(handle: str) -> SavedConversation:
    return SavedConversation(runtime=CLAUDE, handle=handle)


def store_with(*records: SessionRecord) -> FakeStore:
    store = FakeStore()
    store.saved = list(records)
    return store


def switching(
    store: FakeStore,
    *scripts: Script,
    reviews: bool = True,
    tree: FakeTree | None = None,
    **session: Any,
) -> tuple[WorkspaceHost, ScriptedLauncher]:
    tree = (tree or FakeTree()) if reviews else None
    checks, host_options = split_checking(session)
    on_path, housed = split_on_habitat_path({**host_options, "store": store, "tree": tree})
    agents, launcher = agents_for(*scripts, review=reviews, **checks, **on_path)
    ids = iter(f"session-{n}" for n in range(1, 100))
    built = WorkspaceHost(
        HostParts(agents=agents, clock=Ticks(), new_id=lambda: next(ids), **housed)
    )
    return built, launcher


def last_of[E](kind: type[E], events: list[Event]) -> E:
    return [e for e in events if isinstance(e, kind)][-1]


def messages(kind: type[Notice] | type[ErrorOccurred], events: list[Event]) -> list[str]:
    return [e.message for e in events if isinstance(e, kind)]


async def opened(session: WorkspaceHost, command: ActivateSession | NewSession) -> list[Event]:
    await send(session, command)
    return await until_marked(session)


START_DRAFT = "start-draft"
"""The trigger that adds a draft as a :func:`drafting_at_start` session's workspace opens."""


def drafting_at_start(store: FakeStore, picking: bool = True) -> WorkspaceHost:
    draft = Trigger(on="session_started", role=CODER, prompt="Fix the setup.", draft=True)
    session, _ = switching(
        store,
        reviews=False,
        triggers={**TRIGGERS, START_DRAFT: draft},
        opens_session=True,
        pick_session=picking,
    )
    return session


def drafted() -> Stop:
    return Stop(
        "drafted",
        lambda e: isinstance(e, TasksChanged) and any(t.status == "draft" for t in e.tasks),
    )


OPEN = "session-1"
"""The id of the session a host opens first, its ids counting up from ``session-1``."""


def store_logging(*logged: EventEnvelope) -> FakeStore:
    store = FakeStore()
    store.logged = list(logged)
    return store


def review_count_json(count: int, last_super_commit: str | None = None) -> str:
    last = {} if last_super_commit is None else {"last_super_commit": last_super_commit}
    return json.dumps({"since_super": count} | last)
