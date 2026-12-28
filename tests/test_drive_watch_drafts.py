from dataclasses import replace

from orbit.headless.drive_progress import Watch, step_watch
from orbit.protocol import ScenarioChanged, SessionSummary
from tests.overview_fakes import snapshot

IDLE = SessionSummary(id="session-1", name="overview")
DRAFT = ScenarioChanged(
    scenario_id=2,
    title="Retry the upload",
    sentence="Given a dropped upload, when the user retries, then the file arrives.",
    author="planner",
    approval="draft",
    status="waiting",
    needs=("3",),
)
TITLE_WAITS = 'WAITS FOR THE OWNER scenario 2: approve the title "Retry the upload"'


def watch_knowing_the_draft() -> Watch:
    return step_watch(Watch(IDLE), snapshot().model_copy(update={"scenarios": (DRAFT,)})).watch


def test_a_snapshot_with_only_a_draft_says_it_waits_but_leaves_the_watch_unattended() -> None:
    step = step_watch(Watch(IDLE), snapshot().model_copy(update={"scenarios": (DRAFT,)}))
    assert (step.watch.waiting, step.lines, step.move) == ("unattended", (TITLE_WAITS,), "still")


def test_a_change_to_a_draft_known_from_the_snapshot_leaves_the_watch_unattended() -> None:
    step = step_watch(watch_knowing_the_draft(), DRAFT.model_copy(update={"status": "failing"}))
    assert (step.watch.waiting, step.move) == ("unattended", "still")


def test_a_change_to_a_draft_known_from_an_earlier_event_moves_nothing_more() -> None:
    told = step_watch(Watch(IDLE), DRAFT).watch
    step = step_watch(replace(told, waiting="unattended"), DRAFT)
    assert (step.watch.waiting, step.lines, step.move) == ("unattended", (TITLE_WAITS,), "still")
