"""The toast and the bell telling the user the auto depth's goal ended, as the frontend asks for
them over fake views and as the app shows them."""

import pytest

from orbit.protocol import AutoEnded, BusyChanged, Notice
from orbit.tui import OrbitApp
from orbit.tui.view.auto_end import Toast, word_auto_ended
from tests.frontend_fakes import Shell
from tests.tui_fakes import FakeSession, feed_events

DONE = AutoEnded(outcome="done", phases=3, summary="Added X")


async def test_the_goal_done_shows_an_information_toast_with_the_summary_and_rings_once() -> None:
    shell = Shell()
    await shell.feed(DONE)
    assert shell.app.toasts == [("Auto: the goal is done after 3 phases.\nAdded X", "information")]
    assert shell.app.bells == 1


@pytest.mark.parametrize(
    ("outcome", "message"),
    [
        ("phase_cap", "Auto stopped after 10 phases; send a message to carry on."),
        ("nothing_landed", "Auto stopped: a phase landed nothing."),
        ("planned_nothing", "Auto stopped: the planner planned nothing more."),
    ],
)
async def test_each_stop_shows_its_warning_toast_and_rings_once(outcome: str, message: str) -> None:
    shell = Shell()
    await shell.feed(AutoEnded(outcome=outcome, phases=10, summary=""))
    assert shell.app.toasts == [(message, "warning")]
    assert shell.app.bells == 1


async def test_two_frontends_on_the_session_each_ring_once() -> None:
    shells = [Shell(), Shell()]
    for shell in shells:
        await shell.feed(DONE)
    assert [shell.app.bells for shell in shells] == [1, 1]
    assert [len(shell.app.toasts) for shell in shells] == [1, 1]


async def test_other_events_show_no_toast_and_ring_nothing() -> None:
    shell = Shell()
    await shell.feed(Notice(message="Auto stopped."), BusyChanged(busy=True, lane="planner"))
    assert (shell.app.toasts, shell.app.bells) == ([], 0)


def test_the_goal_done_after_one_phase_counts_it_singly_and_without_a_summary_says_only_that() -> (
    None
):
    toast = word_auto_ended(AutoEnded(outcome="done", phases=1, summary=""))
    assert toast == Toast("Auto: the goal is done after 1 phase.", "information")


def test_a_stop_this_tui_does_not_know_still_warns_that_auto_stopped() -> None:
    toast = word_auto_ended(AutoEnded(outcome="out_of_ideas", phases=2, summary=""))
    assert toast == Toast("Auto stopped.", "warning")


async def test_the_app_shows_the_toast_and_rings_the_bell(monkeypatch: pytest.MonkeyPatch) -> None:
    session = FakeSession()
    app = OrbitApp(session)
    bells: list[None] = []
    monkeypatch.setattr(app, "bell", lambda: bells.append(None))
    async with app.run_test() as pilot:
        await feed_events(session, pilot, DONE)
        shown = [(n.message, n.severity) for n in app._notifications]
        assert shown == [("Auto: the goal is done after 3 phases.\nAdded X", "information")]
        assert len(bells) == 1


async def test_the_app_shows_a_summary_with_markup_literally_and_keeps_running() -> None:
    summary = "Done [@click=app.quit]x[/] and [/b] list[int]"
    session = FakeSession()
    app = OrbitApp(session)
    async with app.run_test() as pilot:
        await feed_events(session, pilot, AutoEnded(outcome="done", phases=3, summary=summary))
        await pilot.pause()
        [notification] = app._notifications
        assert summary in notification.message
        assert notification.markup is False
        assert app.is_running


async def test_a_warning_keeps_its_brackets_literally() -> None:
    app = OrbitApp(FakeSession())
    async with app.run_test() as pilot:
        app.warn("Refused: [bold]x[/]")
        await pilot.pause()
        shown = [(n.message, n.markup) for n in app._notifications]
        assert shown == [("Refused: [bold]x[/]", False)]
