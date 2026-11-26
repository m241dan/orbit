"""Capture a screenshot of orbit's TUI for the overview, driven by the tests' fake session.

Run from the project's root as ``uv run python docs/overview-assets/capture_tui.py``; it writes
``docs/overview-assets/tui.svg``, Textual's own SVG export, with its web-font rules removed so
the page that inlines it loads nothing from the network.
"""

import asyncio
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))

from orbit.protocol import (
    AgentReply,
    AgentRequest,
    AgentStarted,
    AssistantMessage,
    MessageSent,
    ProgressNoted,
    TasksChanged,
    TaskSpec,
    TaskState,
    ToolCallFinished,
    ToolCallStarted,
)
from orbit.tui import OrbitApp
from tests.tui_fakes import FakeSession, feed_events

OUTPUT = Path("docs/overview-assets/tui.svg")
"""Where the screenshot goes."""

BOARD = TasksChanged(
    tasks=(
        TaskState(
            id="1", task=TaskSpec(prompt="Add a --json flag to orbit status"), status="completed"
        ),
        TaskState(id="2", task=TaskSpec(prompt="Test status JSON output"), status="running"),
        TaskState(id="3", task=TaskSpec(prompt="Document the flag in the docs bundle")),
        TaskState(
            id="4",
            task=TaskSpec(prompt="Review: status JSON", role="reviewer"),
            status="draft",
        ),
    )
)
"""A task list mid-run: one landed, one running, one pending and a draft."""

EVENTS = (
    BOARD,
    MessageSent(command_id="c1", agent="planner", text="Let orbit status print JSON."),
    AssistantMessage(
        turn_id="p1",
        agent_id=None,
        text="I'll split this into three tasks: the flag, its tests and its docs.",
    ),
    AgentStarted(agent_id="agent-1", role="coder", task_id="2"),
    AgentRequest(agent_id="agent-1", request_id="r1", tool="get_task", arguments={}),
    AgentReply(agent_id="agent-1", request_id="r1", text="Task 2: Test status JSON output"),
    ProgressNoted(agent_id="agent-1", task_id="2", note="writing the JSON test"),
    ToolCallStarted(
        turn_id="t1",
        call_id="c1",
        name="Read",
        arguments={"file_path": "src/orbit/cli/status_report.py"},
        agent_id="agent-1",
    ),
    ToolCallFinished(
        turn_id="t1",
        call_id="c1",
        output="\n".join(f"line {n}" for n in range(212)),
        agent_id="agent-1",
    ),
    AssistantMessage(
        turn_id="t1",
        agent_id="agent-1",
        text="The report already builds a model; the JSON output can dump it directly.",
    ),
)
"""What the conversation shows: a planner exchange and a coder at work."""


def strip_web_fonts(svg: str) -> str:
    """``svg`` without the ``@font-face`` rules Textual adds, which load fonts from a CDN."""
    return re.sub(r"@font-face\s*\{[^}]*\}", "", svg)


async def capture() -> str:
    """The SVG of the app after it shows ``EVENTS``."""
    session = FakeSession()
    app = OrbitApp(session)
    async with app.run_test(size=(120, 34)) as pilot:
        await feed_events(session, pilot, *EVENTS)
        await pilot.pause(0.5)
        return app.export_screenshot(title="orbit chat")


def main() -> None:
    """Write the screenshot."""
    OUTPUT.write_text(strip_web_fonts(asyncio.run(capture())))


if __name__ == "__main__":
    main()
