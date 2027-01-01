from dataclasses import replace
from datetime import UTC, datetime

from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.finding_details import FindingDetail, find_detail_key
from orbit.agent.domain.proofs import Proof
from orbit.protocol import (
    CONNECTION_EVENTS,
    INTERNAL,
    INVALID,
    TEST_PROOF,
    CommandRefused,
    Event,
    FindingProofState,
    FindingShown,
    ShowFinding,
    Snapshot,
)
from orbit.tracing import AttributeKey
from tests.agent_fakes import PLANE_PARTS, FakeStore, Ticks, close, host_for, served
from tests.attach_fakes import EARLIER, OPEN, outcome, stored, viewing
from tests.attach_fakes import workspace as host_over
from tests.connection_helpers import joined, received, say
from tests.telemetry_helpers import Traced, read_attributes

AT = datetime(2027, 1, 1, 9, 0, tzinfo=UTC)
MARKER = "zebra-quartz-7"
TEST_FILE = "spec/bug-regression/test_parse.py"
SHOW = ShowFinding(task_id="t2", finding="F1")


def keep(store: FakeStore, session_id: str = OPEN) -> FakeStore:
    detail = FindingDetail(session_id, "batch-1", "t2", "F1", "parse() crashes.", "Proved.")
    store.finding_details[find_detail_key(detail)] = detail
    store.finding_proofs[1] = Proof(
        session_id=session_id,
        batch="batch-1",
        finding="F1",
        commit="c1",
        kind="test",
        files={TEST_FILE: "def test_parse(): ...\n"},
        command=("pytest", TEST_FILE),
        place=None,
        note="",
        output="E   assert 2 == 3",
        at=AT,
        hidden={"spec/bug-regression/test_edge.py": f"assert parse('{MARKER}')\n"},
    )
    return store


SHOWN = FindingShown(
    task_id="t2",
    finding="F1",
    body="parse() crashes.",
    note="Proved.",
    proof=FindingProofState(
        kind=TEST_PROOF,
        files={TEST_FILE: "def test_parse(): ...\n"},
        command=("pytest", TEST_FILE),
        output="E   assert 2 == 3",
        state="confirmed",
        path=TEST_FILE,
    ),
    hidden_variant=True,
)


def shown_in(events: list[Event]) -> list[FindingShown]:
    return [e for e in events if isinstance(e, FindingShown)]


async def show(host: WorkspaceHost, command: ShowFinding = SHOW) -> list[Event]:
    connection = await joined(host, "owner", read=True)
    await say(connection, "show", command)
    return await received(connection)


async def test_showing_a_finding_answers_the_asking_connection_alone_and_logs_nothing() -> None:
    store = keep(FakeStore())
    host = host_over(store)
    asking, other = await joined(host, "asking", read=True), await joined(host, "other", read=True)
    await say(asking, "show", SHOW)
    events, others = await received(asking), await received(other)
    later = await received(await joined(host, "later"))
    await host.close()

    [snapshot] = [e for e in later if isinstance(e, Snapshot)]
    assert shown_in(events) == [SHOWN]
    assert shown_in(others) == []
    assert not any(isinstance(envelope.payload, FindingShown) for envelope in store.logged)
    assert not any(MARKER in e.model_dump_json() for e in [*events, *others, snapshot])


async def test_showing_a_finding_records_its_task_id_and_none_of_its_words_on_its_span() -> None:
    traced = Traced()
    store = keep(FakeStore())
    marked = FindingDetail(OPEN, "batch-1", "t2", "F1", f"{MARKER} crashes.", f"{MARKER} proved.")
    store.finding_details[find_detail_key(marked)] = marked
    store.finding_proofs[1] = replace(
        store.finding_proofs[1],
        files={TEST_FILE: f"def test_{MARKER}(): ...\n"},
        note=f"{MARKER} noted.",
        output=f"E   {MARKER}",
    )
    host = host_for(store=store, clock=Ticks(), new_id=lambda: OPEN, telemetry=traced.telemetry)
    served(host, parts=replace(PLANE_PARTS, telemetry=traced.telemetry))
    events = await show(host)
    await close(host)

    attributes = read_attributes(traced.command("show_finding"))
    [shown] = shown_in(events)
    assert (shown.body, shown.note) == (marked.body, marked.note)
    assert shown.proof is not None and MARKER in shown.proof.output
    assert attributes[AttributeKey.TASK_ID] == "t2"
    assert not any(MARKER in str(value) for value in attributes.values())


def test_a_shown_finding_is_one_of_the_events_answering_one_connection() -> None:
    assert FindingShown in CONNECTION_EVENTS


async def test_a_finding_the_store_keeps_nothing_of_is_refused_as_invalid() -> None:
    host = host_over(keep(FakeStore()))
    events = await show(host, ShowFinding(task_id="t2", finding="F7"))
    await host.close()

    assert shown_in(events) == []
    assert outcome(events) == CommandRefused(
        command_id="show", code=INVALID, message="No finding F7 of task t2."
    )


async def test_a_finding_the_store_cant_read_is_refused_as_internal_showing_nothing() -> None:
    store = keep(FakeStore())
    host = host_over(store)
    owner = await joined(host, "owner", read=True)
    store.finding_read_failure = "database is locked"
    await say(owner, "show", SHOW)
    events = await received(owner)
    await host.close()

    assert shown_in(events) == []
    assert outcome(events) == CommandRefused(
        command_id="show",
        code=INTERNAL,
        message="Orbit couldn't read finding F1 of task t2: database is locked",
    )


async def test_a_read_only_view_shows_its_saved_sessions_finding_from_the_store() -> None:
    host = host_over(keep(stored(), EARLIER))
    viewer = await viewing(host, "viewer")
    await say(viewer, "show", SHOW)
    events = await received(viewer)
    await host.close()

    assert shown_in(events) == [SHOWN]


async def test_a_read_only_view_is_refused_a_finding_of_the_open_session() -> None:
    host = host_over(keep(stored()))
    viewer = await viewing(host, "viewer")
    await say(viewer, "show", SHOW)
    events = await received(viewer)
    await host.close()

    assert outcome(events) == CommandRefused(
        command_id="show", code=INVALID, message="No finding F1 of task t2."
    )
