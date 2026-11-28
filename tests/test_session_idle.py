"""The open session's states telling when it's idle: whenever it's checked with nothing running
and no work waiting on a merge hold, so the auto depth can wake the planner."""

from orbit.agent.application.connection import Connections
from orbit.agent.application.session_state import SessionStates, StateParts
from orbit.agent.domain.activity import Activity
from orbit.agent.domain.role_spend import RoleSpend


def states(
    activity: list[Activity], waiting: list[tuple[str, ...]], idles: list[str]
) -> SessionStates:
    """The states of session ``s1``, its activity and work waiting the last of ``activity`` and
    ``waiting``, noting each idle told in ``idles``."""
    parts = StateParts(
        lambda: "s1",
        lambda: activity[-1],
        Connections(lambda: None, lambda: "s1"),
        lambda event: None,
        lambda: None,
        RoleSpend,
        lambda: (),
        lambda: waiting[-1],
        lambda: idles.append("idle"),
    )
    return SessionStates(parts)


def test_a_check_of_the_session_idle_tells_it_each_time() -> None:
    idles: list[str] = []
    checked = states([Activity()], [()], idles)
    checked.check()
    checked.check()
    assert idles == ["idle", "idle"]


def test_a_check_while_anything_runs_tells_nothing() -> None:
    idles: list[str] = []
    for running in (Activity(tasks=True), Activity(review=True), Activity(answering=("planner",))):
        states([running], [()], idles).check()
    assert idles == []


def test_a_check_with_work_waiting_on_a_merge_hold_tells_nothing_until_it_lands() -> None:
    idles: list[str] = []
    waiting: list[tuple[str, ...]] = [("1",)]
    checked = states([Activity()], waiting, idles)
    checked.check()
    assert idles == []
    waiting.append(())
    checked.check()
    assert idles == ["idle"]
