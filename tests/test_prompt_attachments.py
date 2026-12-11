"""Attaching files with ``@path`` in the prompt, without Textual: the line above the prompt, what
a prompt with files sends and shows, its refusals, and the files a sent message shows under it,
live and replayed."""

import asyncio
import base64
from collections.abc import Awaitable, Callable

from orbit.protocol import (
    PLANNER,
    PLANNER_LANE,
    AgentEntry,
    AttachedFile,
    Attachment,
    CommandAccepted,
    EventEnvelope,
    MessageSent,
    SendMessage,
    SessionSummary,
)
from tests.frontend_fakes import Shell
from tests.session_apps import with_agents
from tests.tui_fakes import SNAPSHOT

SPEC = b"# Spec\n" * 2_000
SPEC_LINE = "📎 spec.md · 14 KB"
ARCHITECT = "architect"
TALKING = with_agents(
    AgentEntry(name=PLANNER, label="Planner", conversational=True, lane="planner"),
    AgentEntry(name=ARCHITECT, label="Architect", conversational=True, lane="design"),
)
NO_ARCHITECT = "Architect can't take attachments; only the planner reads them."


def holding_spec() -> Shell:
    """A frontend whose machine holds ``docs/spec.md``."""
    shell = Shell()
    shell.files.contents["docs/spec.md"] = SPEC
    return shell


async def submit_meanwhile(
    shell: Shell, text: str, meanwhile: Callable[[], Awaitable[None]]
) -> None:
    """Submit ``text`` in ``shell`` and do ``meanwhile`` while its files are read."""
    shell.files.gate.clear()
    submitting = asyncio.create_task(shell.submit(text))
    async with asyncio.timeout(5):
        await shell.files.reading.wait()
    await meanwhile()
    shell.files.gate.set()
    async with asyncio.timeout(5):
        await submitting


async def test_a_prompt_with_a_file_sends_it_without_its_token() -> None:
    shell = holding_spec()
    await shell.submit("Plan this @docs/spec.md please")
    content = base64.b64encode(SPEC).decode("ascii")
    attachment = Attachment(name="spec.md", media_type="text/markdown", content=content)
    assert shell.wire.commands == [
        SendMessage(agent=PLANNER, text="Plan this please", attachments=(attachment,))
    ]
    assert shell.shown() == [f"Plan this please\n\n{SPEC_LINE}"]


async def test_a_prompt_whose_role_changes_while_its_files_are_read_sends_nothing() -> None:
    shell = holding_spec()
    await shell.feed(TALKING)
    await shell.click_tab(PLANNER)
    await submit_meanwhile(shell, "review @docs/spec.md", lambda: shell.click_tab(ARCHITECT))
    assert shell.wire.changes == []
    assert not shell.frontend.router.busy(PLANNER_LANE)
    assert not shell.frontend.router.busy("design")
    assert shell.tab_entries(PLANNER) == []
    assert shell.tab_entries(ARCHITECT) == []
    assert shell.prompt.text == "review @docs/spec.md"


async def test_a_prompt_whose_session_changes_while_its_files_are_read_sends_nothing() -> None:
    shell = holding_spec()
    await shell.feed(TALKING)
    await shell.click_tab(PLANNER)
    other = SNAPSHOT.model_copy(
        update={"session": SessionSummary(id="s2", name="elsewhere"), "busy": {}}
    )
    await submit_meanwhile(shell, "review @docs/spec.md", lambda: shell.feed(other))
    assert shell.frontend.router.seats.target.name == PLANNER
    assert shell.wire.changes == []
    assert not shell.frontend.router.busy(PLANNER_LANE)
    assert shell.tab_entries(PLANNER) == []
    assert shell.prompt.text == "review @docs/spec.md"


async def test_a_prompt_edited_while_its_files_are_read_sends_nothing() -> None:
    shell = holding_spec()

    async def edit() -> None:
        shell.prompt.text = "review @docs/spec.md and more"

    await submit_meanwhile(shell, "review @docs/spec.md", edit)
    assert shell.wire.commands == []
    assert not shell.frontend.router.busy(PLANNER_LANE)
    assert shell.shown() == []
    assert shell.prompt.text == "review @docs/spec.md and more"


async def test_a_prompt_whose_at_names_no_file_sends_as_typed() -> None:
    shell = Shell()
    await shell.submit("ask @planner")
    assert shell.wire.commands == [SendMessage(agent=PLANNER, text="ask @planner")]


async def test_an_accepted_prompt_with_files_clears_the_prompt() -> None:
    shell = holding_spec()
    await shell.submit("@docs/spec.md")
    await shell.accept_last()
    assert shell.prompt.text == ""
    assert shell.shown() == [SPEC_LINE]


async def test_a_file_that_cant_be_read_sends_nothing_and_says_why() -> None:
    shell = holding_spec()
    shell.files.unreadable.add("docs/spec.md")
    await shell.submit("Plan @docs/spec.md")
    assert shell.wire.commands == []
    assert shell.attached.status == "docs/spec.md: Permission denied"
    assert shell.prompt.text == "Plan @docs/spec.md"
    assert shell.shown() == []


async def test_a_file_too_big_sends_nothing_and_says_why() -> None:
    shell = Shell()
    shell.files.contents["big.md"] = b"x" * 6_000_000
    await shell.submit("@big.md")
    assert shell.wire.commands == []
    assert shell.attached.status == "big.md: over 5 MB"


async def test_files_to_the_architect_send_nothing_and_say_why() -> None:
    shell = holding_spec()
    await shell.feed(TALKING)
    await shell.click_tab(ARCHITECT)
    await shell.submit("design @docs/spec.md")
    assert shell.wire.changes == []
    assert shell.attached.status == NO_ARCHITECT


async def test_the_line_above_the_prompt_names_the_files_attached() -> None:
    shell = holding_spec()
    shell.files.contents["notes.txt"] = b"n" * 1_000
    await shell.type("Plan @docs/spec.md and @notes.txt")
    assert shell.attached.status == "spec.md · 14 KB  notes.txt · 1 KB"
    await shell.type("Plan")
    assert shell.attached.status is None


async def test_the_line_says_the_architect_cant_take_files() -> None:
    shell = holding_spec()
    await shell.feed(TALKING)
    await shell.click_tab(ARCHITECT)
    await shell.type("@docs/spec.md")
    assert shell.attached.status == NO_ARCHITECT


async def test_the_line_keeps_up_with_text_typed_while_the_files_are_looked_at() -> None:
    shell = holding_spec()
    shell.prompt.text = "@docs/spec.md more"
    await shell.frontend.refresh_attached("@docs/spec.md")
    assert shell.attached.status is None


async def test_a_message_sent_with_a_file_shows_it_under_the_prompt() -> None:
    shell = Shell()
    spec = AttachedFile(name="spec.md", media_type="text/markdown", size=12_000)
    await shell.feed(
        MessageSent(command_id="other", agent=PLANNER, text="Plan this", attachments=(spec,))
    )
    assert shell.tab_entries(PLANNER) == ["Plan this\n\n📎 spec.md · 12 KB"]


async def test_a_replayed_message_shows_its_files_under_the_prompt() -> None:
    shell = Shell()
    spec = AttachedFile(name="spec.md", media_type="text/markdown", size=12_000)
    sent = MessageSent(command_id="m", agent=PLANNER, text="Plan this", attachments=(spec,))
    transcript = (EventEnvelope(seq=1, session="s1", payload=sent),)
    await shell.feed(SNAPSHOT.model_copy(update={"transcript": transcript}))
    assert shell.tab_entries(PLANNER) == ["Plan this\n\n📎 spec.md · 12 KB"]


async def test_a_prompt_with_files_shows_once_when_echoed() -> None:
    shell = holding_spec()
    await shell.submit("Plan @docs/spec.md")
    sent = shell.wire.sent[-1].command_id
    spec = AttachedFile(name="spec.md", media_type="text/markdown", size=len(SPEC))
    await shell.feed(
        MessageSent(command_id=sent, agent=PLANNER, text="Plan", attachments=(spec,)),
        CommandAccepted(command_id=sent),
    )
    assert shell.shown() == [f"Plan\n\n{SPEC_LINE}"]
