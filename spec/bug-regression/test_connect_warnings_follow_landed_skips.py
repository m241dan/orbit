import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from orbit.agent.domain.skipped_settings import word_skipped
from orbit.protocol import Notice
from tests.agent_fakes import close, host_for
from tests.conftest import (  # noqa: F401
    offline_usage,
    orbit_directories,
    stand_in_bin,
    stand_in_claude,
    tmp_path,
)
from tests.connection_helpers import joined, received
from tests.reload_fakes import configured

COLOUR = word_skipped("colour")
SKIPS = [
    (COLOUR,),
    (word_skipped("roles.reviwer"),),
    (word_skipped("triggers.nightly.on"), word_skipped("colour")),
]
WORKSPACES: list[dict[str, Any]] = [{"workspace": "w"}, {}]


async def read_notes(session: Any) -> list[str]:
    connection = await joined(session, "later")
    seen = await received(connection)
    await close(session)
    return [event.message for event in seen if isinstance(event, Notice)]


@pytest.mark.parametrize("workspace", WORKSPACES)
@pytest.mark.parametrize("skipped", SKIPS)
async def test_a_frontend_connecting_after_a_landing_adds_a_skipped_setting_is_warned_of_it(
    skipped: tuple[str, ...], workspace: dict[str, Any]
) -> None:
    session = host_for(checks=configured(), **workspace)
    session._desk.use_checks(configured(skipped=skipped))

    notes = await read_notes(session)

    assert [notes.count(warning) for warning in skipped] == [1] * len(skipped), (
        f"a later connect's greeting doesn't name each landed skip once: {notes}"
    )


@pytest.mark.parametrize("workspace", WORKSPACES)
@pytest.mark.parametrize("skipped", SKIPS)
async def test_a_frontend_connecting_after_a_landing_fixes_a_skipped_setting_is_not_warned_of_it(
    skipped: tuple[str, ...], workspace: dict[str, Any]
) -> None:
    session = host_for(checks=configured(skipped=skipped), **workspace)
    session._desk.use_checks(configured())

    notes = await read_notes(session)

    assert not [warning for warning in skipped if warning in notes], (
        f"a later connect's greeting still names a skip the landing fixed: {notes}"
    )
