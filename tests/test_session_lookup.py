import pytest

from orbit.agent.application.ports import StoreFailed
from orbit.agent.domain.sessions import missing_message
from orbit.protocol import (
    INTERNAL,
    UNKNOWN,
    Attach,
    Command,
    CommandAccepted,
    CommandRefused,
    DeleteSession,
    ErrorOccurred,
    History,
    HistoryPage,
    ShowTask,
    TaskShown,
)
from tests.agent_fakes import WORKSPACE
from tests.attach_fakes import EARLIER, outcome, stored, workspace
from tests.connection_helpers import joined, received, say

LISTING_FAILED = "The store is gone."

PAGE = History(session=EARLIER, before_seq=3)
SHOW = ShowTask(session=EARLIER, task="t1")
ATTACH = Attach(workspace=WORKSPACE, session=EARLIER)


@pytest.mark.parametrize("command", [PAGE, SHOW])
async def test_reading_a_saved_session_while_the_sessions_cant_be_listed_reports_it_once(
    command: Command,
) -> None:
    store = stored()
    session = workspace(store)
    asker = await joined(session, "asker", read=True)
    store.list_failure = StoreFailed(LISTING_FAILED)
    await say(asker, "read", command)
    events = await received(asker)
    await session.close()

    assert [e for e in events if isinstance(e, ErrorOccurred)] == [
        ErrorOccurred(code=INTERNAL, message=LISTING_FAILED)
    ]
    assert outcome(events) == CommandAccepted(command_id="read")
    assert not [e for e in events if isinstance(e, HistoryPage | TaskShown)]


@pytest.mark.parametrize("command", [PAGE, SHOW, ATTACH])
async def test_a_session_deleted_during_this_run_is_unknown_though_still_listed(
    command: Command,
) -> None:
    store = stored()
    record = store.last
    session = workspace(store)
    asker = await joined(session, "asker", read=True)
    await say(asker, "delete", DeleteSession(session_id=EARLIER))
    await received(asker)
    store.saved.append(record)
    await say(asker, "read", command)
    events = await received(asker)
    await session.close()

    refused = CommandRefused(command_id="read", code=UNKNOWN, message=missing_message(EARLIER))
    assert outcome(events) == refused
