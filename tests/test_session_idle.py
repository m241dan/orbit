from collections.abc import Callable

from orbit.agent.application.connection import Connections
from orbit.agent.application.session_state import SessionStates, StateParts
from orbit.agent.domain.activity import Activity
from orbit.agent.domain.role_spend import RoleSpend
from orbit.execution import ignore_change


def is_in_no_background(task_id: str) -> bool:
    return False


def is_in_background(task_id: str) -> bool:
    return True


def states(
    activity: list[Activity],
    waiting: list[tuple[str, ...]],
    idles: list[str],
    background: Callable[[str], bool] = is_in_no_background,
) -> SessionStates:
    parts = StateParts(
        lambda: "s1",
        lambda: activity[-1],
        Connections(ignore_change, lambda: "s1"),
        ignore_change,
        ignore_change,
        RoleSpend,
        lambda: (),
        lambda: waiting[-1],
        lambda: idles.append("idle"),
        background,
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


def test_a_check_while_only_background_lane_tasks_run_tells_it() -> None:
    idles: list[str] = []
    states([Activity(lane_tasks=("7",))], [()], idles, is_in_background).check()
    assert idles == ["idle"]


def test_a_check_while_a_lane_task_out_of_the_background_runs_tells_nothing() -> None:
    idles: list[str] = []
    states([Activity(lane_tasks=("7",))], [()], idles).check()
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
