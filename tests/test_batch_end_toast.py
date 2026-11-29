"""The toast and the bell telling the user a batch finished, as the frontend asks for them over
fake views and as the app shows them."""

from orbit.protocol import BatchFinished
from orbit.tui import OrbitApp
from orbit.tui.view.auto_end import Toast
from orbit.tui.view.batch_end import word_batch_finished
from tests.frontend_fakes import Shell
from tests.tui_fakes import SNAPSHOT, FakeSession, feed_events

MIXED = BatchFinished(name="bug-sweep", done=90, stuck=7, failed=3)


def test_a_batch_with_none_stuck_or_failed_is_news() -> None:
    toast = word_batch_finished(BatchFinished(name="bug-sweep", done=4, stuck=0, failed=0))
    assert toast == Toast("Batch bug-sweep finished: 4 done, 0 stuck, 0 failed.", "information")


def test_a_batch_with_some_stuck_or_failed_is_a_warning() -> None:
    stuck = BatchFinished(name="bug-sweep", done=4, stuck=1, failed=0)
    failed = BatchFinished(name="bug-sweep", done=4, stuck=0, failed=1)

    assert word_batch_finished(MIXED) == Toast(
        "Batch bug-sweep finished: 90 done, 7 stuck, 3 failed.", "warning"
    )
    assert word_batch_finished(stuck).severity == "warning"
    assert word_batch_finished(failed).severity == "warning"


async def test_a_frontend_viewing_any_session_shows_the_toast_and_rings_once() -> None:
    shell = Shell()
    await shell.feed(SNAPSHOT, MIXED)
    assert shell.app.toasts == [
        ("Batch bug-sweep finished: 90 done, 7 stuck, 3 failed.", "warning")
    ]
    assert shell.app.bells == 1


async def test_a_read_only_frontend_shows_the_toast_and_rings_once() -> None:
    shell = Shell()
    await shell.feed(SNAPSHOT.model_copy(update={"read_only": True}), MIXED)
    assert len(shell.app.toasts) == 1
    assert shell.app.bells == 1


async def test_the_app_shows_a_name_with_brackets_as_written() -> None:
    session = FakeSession()
    app = OrbitApp(session)
    named = BatchFinished(name="[bold]sweep[/]", done=1, stuck=0, failed=0)
    async with app.run_test() as pilot:
        await feed_events(session, pilot, named)
        await pilot.pause()
        [notification] = app._notifications
        assert notification.message == "Batch [bold]sweep[/] finished: 1 done, 0 stuck, 0 failed."
        assert notification.markup is False
        assert notification.severity == "information"
