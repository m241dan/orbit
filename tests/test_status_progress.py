import pytest

from orbit.headless.exchange_progress import CLOSED, Failed, Item
from orbit.headless.status_progress import (
    HELLO_ID,
    WATCH_ID,
    StatusAnswers,
    StatusStep,
    take_item,
)
from orbit.headless.status_report import StatusReport, build_status_report
from orbit.protocol import (
    BUSY,
    AgentRef,
    AgentsChanged,
    Catalog,
    CommandAccepted,
    CommandRefused,
    Connected,
    Ended,
    ErrorOccurred,
    Event,
    EventEnvelope,
    Reconnecting,
    Stopped,
    TokenRefused,
    Usage,
    UsageTotal,
    UsageTotals,
    Welcome,
)

URL = "ws://127.0.0.1:7433/"
WELCOME = Welcome(command_id=HELLO_ID, server_version="9.9.9")
CATALOG = Catalog(workspaces=(), agents=(), triggers=(), lanes=())
AGENTS = AgentsChanged(agents=())
TOTALS = UsageTotals(workspaces=(), total=UsageTotal(today=Usage(), lifetime=Usage()))
CODER = AgentRef(workspace="w", session="s", agent_id="agent-1", role="coder", task_id="t1")
DISK_ERROR = ErrorOccurred(code="internal", message="disk I/O error")
REPORT = build_status_report(WELCOME, CATALOG, AGENTS, TOTALS, URL)


def envelope(event: Event) -> EventEnvelope:
    return EventEnvelope(seq=1, payload=event)


def take_all(*items: Item) -> StatusStep:
    step: StatusStep = StatusAnswers()
    for item in items:
        assert isinstance(step, StatusAnswers)
        step = take_item(step, item, URL)
    return step


def refused(command_id: str) -> EventEnvelope:
    return envelope(CommandRefused(command_id=command_id, code=BUSY, message="No\x1b."))


def test_every_answer_in_makes_the_report() -> None:
    step = take_all(*(envelope(e) for e in (WELCOME, CATALOG, AGENTS, TOTALS)))

    assert step == REPORT


def test_the_report_waits_for_every_answer() -> None:
    step = take_all(*(envelope(e) for e in (WELCOME, CATALOG, AGENTS)))

    assert step == StatusAnswers(welcome=WELCOME, catalog=CATALOG, agents=AGENTS)


def test_the_latest_of_each_answer_is_reported() -> None:
    first = AgentsChanged(agents=(CODER,))
    step = take_all(*(envelope(e) for e in (WELCOME, first, AGENTS, CATALOG, TOTALS)))

    assert isinstance(step, StatusReport)
    assert step.agents == ()


@pytest.mark.parametrize("command_id", [HELLO_ID, WATCH_ID])
def test_a_refusal_of_its_own_command_fails_with_its_message(command_id: str) -> None:
    assert take_all(envelope(WELCOME), refused(command_id)) == Failed("No.")


def test_a_refusal_of_another_command_is_passed_over() -> None:
    step = take_all(envelope(WELCOME), refused("start"))

    assert step == StatusAnswers(welcome=WELCOME)


def test_other_events_are_passed_over() -> None:
    step = take_all(envelope(CommandAccepted(command_id=WATCH_ID)))

    assert step == StatusAnswers()


def test_an_error_in_place_of_the_usage_totals_fails_saying_why() -> None:
    step = take_all(envelope(WELCOME), envelope(AGENTS), envelope(DISK_ERROR))

    assert step == Failed("The control plane couldn't read its usage totals: disk I/O error")


@pytest.mark.parametrize(
    "events",
    [(DISK_ERROR,), (WELCOME, CATALOG, DISK_ERROR), (AGENTS, TOTALS, DISK_ERROR)],
)
def test_an_error_at_any_other_time_is_passed_over(events: tuple[Event, ...]) -> None:
    step = take_all(*(envelope(e) for e in events))

    assert isinstance(step, StatusAnswers)


@pytest.mark.parametrize(
    ("link", "message"),
    [
        (Reconnecting(URL, 0.0), f"Can't reach orbit at {URL}."),
        (Stopped(URL), f"Orbit at {URL} is shutting down."),
    ],
)
def test_a_reconnect_gives_up_rather_than_waiting(
    link: Reconnecting | Stopped, message: str
) -> None:
    assert take_all(envelope(WELCOME), link) == Failed(message)


def test_a_link_failing_for_good_fails_with_its_reason() -> None:
    assert take_all(TokenRefused("Turned away.")) == Failed("Turned away.")
    assert take_all(Ended(URL, "")) == Failed(f"The connection to orbit at {URL} ended.")


def test_a_link_coming_up_is_passed_over() -> None:
    assert take_all(Connected(URL)) == StatusAnswers()


def test_the_events_ending_fail_with_closed() -> None:
    assert take_all(envelope(WELCOME), None) == Failed(CLOSED)
