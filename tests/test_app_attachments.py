"""The app keeping the line above the prompt current with the files its ``@`` tokens attach: as
the prompt is edited, and as another tab is shown."""

import pytest
from textual.pilot import Pilot

from orbit.protocol import PLANNER, AgentEntry
from orbit.tui import OrbitApp
from orbit.tui import app as app_module
from orbit.tui.widgets import NoteLine
from tests.local_files_fakes import MemoryFiles
from tests.session_apps import with_agents
from tests.tui_fakes import FakeSession, active_tab, feed_events
from tests.waiting import eventually

TALKING = with_agents(
    AgentEntry(name=PLANNER, label="Planner", conversational=True, lane="planner"),
    AgentEntry(name="architect", label="Architect", conversational=True, lane="design"),
)
"""A catalog listing the architect, a project's own conversational role, beside the planner."""

TOKEN = "@docs/spec.md"
SPEC_LINE = "spec.md · 14 KB"
NO_ARCHITECT = "Architect can't take attachments; only the planner reads them."


@pytest.fixture
def files(monkeypatch: pytest.MonkeyPatch) -> MemoryFiles:
    """The files the app's prompt attaches from, holding ``docs/spec.md``."""
    memory = MemoryFiles()
    memory.contents["docs/spec.md"] = b"# Spec\n" * 2_000
    monkeypatch.setattr(app_module, "DiskFiles", lambda: memory)
    return memory


def attached(app: OrbitApp) -> str | None:
    """The note on the line above the prompt, or None while it's hidden."""
    return app.query_one("#attachments", NoteLine).shown


async def typed_on_planner(pilot: Pilot[None], app: OrbitApp) -> None:
    """Show the planner's tab and type the token attaching ``docs/spec.md`` in the prompt."""
    await pilot.press("ctrl+t")
    assert active_tab(app) == PLANNER
    await pilot.press("i", *TOKEN)
    await eventually(lambda: attached(app) == SPEC_LINE)


@pytest.mark.usefixtures("files")
async def test_editing_the_prompt_shows_and_hides_the_file_it_attaches() -> None:
    session = FakeSession()
    app = OrbitApp(session)
    async with app.run_test(size=(120, 30)) as pilot:
        await feed_events(session, pilot, TALKING)
        await typed_on_planner(pilot, app)
        await pilot.press(*["backspace"] * len(TOKEN))
        await eventually(lambda: attached(app) is None)


@pytest.mark.usefixtures("files")
async def test_showing_the_architects_tab_says_it_cant_take_the_prompts_files() -> None:
    session = FakeSession()
    app = OrbitApp(session)
    async with app.run_test(size=(120, 30)) as pilot:
        await feed_events(session, pilot, TALKING)
        await typed_on_planner(pilot, app)
        await pilot.press("escape", "ctrl+t")
        assert active_tab(app) == "architect"
        await eventually(lambda: attached(app) == NO_ARCHITECT)
