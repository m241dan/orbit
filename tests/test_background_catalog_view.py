import pytest

from orbit.agent.domain.catalog import BackgroundView, has_background_changed
from orbit.protocol import (
    BACKGROUND_RUNNING,
    BACKGROUND_WAITING,
    BackgroundSetEntry,
    BackgroundSettings,
)

ON = BackgroundSettings(enabled=True, max_at_once=2)
WAITING = (BackgroundSetEntry(name="fuzz", switch="on", state=BACKGROUND_WAITING),)
RUNNING = (BackgroundSetEntry(name="fuzz", switch="on", state=BACKGROUND_RUNNING),)
SHOWN = BackgroundView(ON, {"a": WAITING, "b": ()})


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
