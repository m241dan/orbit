import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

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


def test_a_snapshot_holding_only_a_draft_title_leaves_the_watch_unattended() -> None:
    step = step_watch(Watch(IDLE), snapshot().model_copy(update={"scenarios": (DRAFT,)}))
    assert step.watch.waiting == "unattended"
