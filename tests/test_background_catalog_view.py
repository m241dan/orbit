from datetime import UTC, datetime

import pytest

from orbit.agent.domain.catalog import BackgroundView, has_background_changed, show_background
from orbit.protocol import (
    BACKGROUND_RUNNING,
    BACKGROUND_WAITING,
    BackgroundSetEntry,
    BackgroundSettings,
    Catalog,
    SessionSummary,
    WorkspaceEntry,
)

ON = BackgroundSettings(enabled=True, max_at_once=2)
WAITING = (BackgroundSetEntry(name="fuzz", switch="on", state=BACKGROUND_WAITING),)
RUNNING = (BackgroundSetEntry(name="fuzz", switch="on", state=BACKGROUND_RUNNING),)
SHOWN = BackgroundView(ON, {"a": WAITING, "b": ()})
STARTED = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("view", "expected"),
    [
        (SHOWN, False),
        (BackgroundView(ON, {"a": RUNNING, "b": ()}), True),
        (BackgroundView(BackgroundSettings(enabled=False, max_at_once=2), SHOWN.entries), True),
        (BackgroundView(None, SHOWN.entries), True),
        (BackgroundView(ON, {"a": WAITING}), False),
        (BackgroundView(ON, {"a": WAITING, "b": (), "c": RUNNING}), False),
    ],
)
def test_background_changes_only_with_the_settings_or_a_workspace_both_views_list(
    view: BackgroundView, expected: bool
) -> None:
    assert has_background_changed(SHOWN, view) is expected


def test_showing_a_background_view_replaces_only_the_settings_and_the_sets_it_lists() -> None:
    session = SessionSummary(id="s1", name="One", last_active=STARTED)
    a = WorkspaceEntry(id="a", label="A", sessions=(session,), background_sets=WAITING)
    b = WorkspaceEntry(id="b", label="B", sessions=(), background_sets=WAITING)
    listed = Catalog(workspaces=(a, b), agents=(), triggers=(), lanes=("main",), background=ON)
    off = BackgroundSettings(enabled=False, max_at_once=2)

    shown = show_background(listed, BackgroundView(off, {"a": RUNNING, "c": RUNNING}))

    assert shown == listed.model_copy(
        update={
            "workspaces": (a.model_copy(update={"background_sets": RUNNING}), b),
            "background": off,
        }
    )
