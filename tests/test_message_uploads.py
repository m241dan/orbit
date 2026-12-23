"""Messages to the planner carrying files: checked, stored in the workspace's uploads directory
before the turn starts, and named in the turn's prompt and in the message as sent."""

import asyncio
import base64
import re
from collections.abc import Sequence
from dataclasses import replace
from datetime import date
from pathlib import Path

from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.trace import StatusCode

from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.ports import StoredUpload, Upload, UploadFailed, Uploads
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.runtimes import KIRO
from orbit.agent.external.file_uploads import FileUploads
from orbit.protocol import (
    BUSY,
    INTERNAL,
    INVALID,
    PLANNER,
    AttachedFile,
    Attachment,
    BusyChanged,
    CommandRefused,
    Event,
    MessageSent,
    SendMessage,
)
from orbit.tracing import NoTelemetry, SpanName, Telemetry
from tests.agent_fakes import (
    COMMAND_ID,
    EVERYTHING,
    ROLES,
    FakeHost,
    ScriptedLauncher,
    chats,
    close,
    events_until,
    gated_planner,
    refused,
    send,
    session_for,
    until_idle,
)
from tests.git_repo import init_repo
from tests.pdf_files import make_pdf
from tests.telemetry_helpers import Traced
from tests.waiting import eventually

TODAY = "2026-10-17"
"""The UTC day the sessions' clock, starting at ``START``, says files arrive on."""

SPEC = b"# Spec\n\nBuild the thing.\n"

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8


def attachment(name: str, data: bytes, media_type: str = "text/markdown") -> Attachment:
    """An attachment of ``name`` carrying ``data`` in base64."""
    return Attachment(name=name, media_type=media_type, content=base64.b64encode(data).decode())


def message(*files: Attachment, agent: str = PLANNER, text: str = "Plan this.") -> SendMessage:
    return SendMessage(agent=agent, text=text, attachments=files)


def uploads_in(root: Path) -> list[str]:
    """The names of the files stored in ``root``'s uploads directory, sorted; none without
    one."""
    folder = root / ".orbit" / "uploads"
    return sorted(path.name for path in folder.iterdir()) if folder.exists() else []


def planner_session(root: Path, turns: int = 1) -> tuple[WorkspaceHost, ScriptedLauncher]:
    """A session in ``root`` whose planner chats for ``turns`` turns."""
    session, _, launcher = session_for(root=str(root))
    launcher.planner_turns = [chats] * turns
    return session, launcher


async def answered(session: WorkspaceHost, command: SendMessage) -> list[Event]:
    """The events ``session`` sends as it takes ``command`` and the planner answers it."""
    await send(session, command)
    return await until_idle(session, None)


async def refusal(session: WorkspaceHost | ControlPlane, command: SendMessage) -> CommandRefused:
    """The refusal of ``command`` by ``session``."""
    await send(session, command)
    events = await events_until(session, lambda e: isinstance(e, CommandRefused))
    last = events[-1]
    assert isinstance(last, CommandRefused)
    return last


def sent(events: list[Event]) -> MessageSent:
    [found] = [event for event in events if isinstance(event, MessageSent)]
    return found


async def test_a_file_is_stored_as_it_is_and_named_first_in_the_planners_prompt(
    tmp_path: Path,
) -> None:
    session, launcher = planner_session(tmp_path)
    events = await answered(session, message(attachment("spec.md", SPEC)))

    stored = tmp_path / ".orbit" / "uploads" / f"{TODAY}-spec.md"
    assert stored.read_bytes() == SPEC
    prompt = launcher.launches[0].prompt
    assert prompt.startswith(f"Attached: .orbit/uploads/{TODAY}-spec.md (text)\n\n")
    assert prompt.endswith("\n\nPlan this.")
    assert sent(events).attachments == (
        AttachedFile(name=f"{TODAY}-spec.md", media_type="text/markdown", size=len(SPEC)),
    )
    assert "content" not in sent(events).model_dump_json()


async def test_a_message_of_files_alone_is_prompted_with_the_note_alone(tmp_path: Path) -> None:
    session, launcher = planner_session(tmp_path)
    await answered(session, message(attachment("spec.md", SPEC), text=""))
    prompt = launcher.launches[0].prompt
    assert prompt.startswith(f"Attached: .orbit/uploads/{TODAY}-spec.md (text)\n\n")
    assert not prompt.endswith("\n")


async def test_a_second_file_of_the_same_name_that_day_is_numbered(tmp_path: Path) -> None:
    session, launcher = planner_session(tmp_path, turns=2)
    await answered(session, message(attachment("spec.md", SPEC)))
    await answered(session, message(attachment("spec.md", SPEC)))
    assert uploads_in(tmp_path) == [f"{TODAY}-spec-2.md", f"{TODAY}-spec.md"]
    assert launcher.launches[-1].prompt.startswith(f"Attached: .orbit/uploads/{TODAY}-spec-2.md")


async def test_the_repository_ignores_the_uploads_with_one_line(tmp_path: Path) -> None:
    root = init_repo(tmp_path / "repo")
    session, _ = planner_session(root, turns=2)
    await answered(session, message(attachment("spec.md", SPEC)))
    await answered(session, message(attachment("notes.txt", b"notes")))
    lines = (root / ".git" / "info" / "exclude").read_text().splitlines()
    assert lines.count(".orbit/uploads/") == 1


async def test_a_message_without_files_stores_nothing_and_is_sent_as_before(
    tmp_path: Path,
) -> None:
    session, launcher = planner_session(tmp_path)
    events = await answered(session, SendMessage(agent=PLANNER, text="Plan."))
    assert sent(events) == MessageSent(command_id=COMMAND_ID, agent=PLANNER, text="Plan.")
    assert "Attached" not in launcher.launches[0].prompt
    assert uploads_in(tmp_path) == []


ARCHITECT = "architect"
ARCHITECT_ROLE = ROLES[PLANNER].model_copy(update={"instructions": "You design.", "lane": "design"})


async def test_files_to_another_role_are_refused_and_nothing_is_stored(tmp_path: Path) -> None:
    roles = {**ROLES, ARCHITECT: ARCHITECT_ROLE}
    session, _, launcher = session_for(root=str(tmp_path), roles=roles)
    refusal_ = await refusal(session, message(attachment("spec.md", SPEC), agent=ARCHITECT))
    assert refusal_ == refused(
        INVALID, "Architect can't take attachments; only the planner reads them."
    )
    assert uploads_in(tmp_path) == []
    assert launcher.launches == []


async def refused_files(root: Path, *files: Attachment) -> CommandRefused:
    """The refusal of a message to the planner carrying ``files``, in a session in ``root``,
    having checked that nothing was stored or launched."""
    session, launcher = planner_session(root)
    found = await refusal(session, message(*files))
    assert uploads_in(root) == []
    assert launcher.launches == []
    return found


async def test_a_file_of_no_kind_is_refused_by_name(tmp_path: Path) -> None:
    found = await refused_files(tmp_path, attachment("spec.docx", b"PK\x03\x04"))
    assert found == refused(INVALID, "spec.docx: not a text file, PDF or image")


async def test_a_pdf_of_too_many_pages_is_refused_by_name(tmp_path: Path) -> None:
    big = attachment("big.pdf", make_pdf(*["page"] * 101), "application/pdf")
    found = await refused_files(tmp_path, attachment("spec.md", SPEC), big)
    assert found == refused(INVALID, "big.pdf: over 100 pages")


async def test_a_pdf_of_exactly_as_many_pages_as_allowed_is_stored(tmp_path: Path) -> None:
    session, _ = planner_session(tmp_path)
    full = attachment("full.pdf", make_pdf(*["page"] * 100), "application/pdf")
    await answered(session, message(full))
    assert uploads_in(tmp_path) == [f"{TODAY}-full.pdf"]


async def test_a_pdf_that_cant_be_read_is_refused_by_name(tmp_path: Path) -> None:
    found = await refused_files(tmp_path, attachment("bad.pdf", b"%PDF-1.4 x", "application/pdf"))
    assert found == refused(INVALID, "bad.pdf: not a readable PDF")


async def test_content_that_isnt_base64_is_refused_by_name(tmp_path: Path) -> None:
    bad = Attachment(name="spec.md", media_type="text/markdown", content="%%%")
    found = await refused_files(tmp_path, bad)
    assert found == refused(INVALID, "spec.md: not valid base64")


class BrokenUploads:
    """Uploads whose every store fails, keeping nothing."""

    async def store(self, uploads: Sequence[Upload], day: date) -> tuple[StoredUpload, ...]:
        raise UploadFailed("Couldn't store the attachments in /work: disk full")


async def test_files_that_cant_be_stored_refuse_the_message_and_free_the_prompt() -> None:
    session, _, launcher = session_for(uploads=BrokenUploads())
    launcher.planner_turns = [chats]
    await send(session, message(attachment("spec.md", SPEC)))
    events = await events_until(session, lambda e: isinstance(e, CommandRefused))
    assert events[-1] == refused(INTERNAL, "Couldn't store the attachments in /work: disk full")
    assert BusyChanged(busy=False, lane="planner") in events
    assert not any(isinstance(event, MessageSent) for event in events)
    assert launcher.launches == []


NO_TELEMETRY = NoTelemetry()
"""Telemetry recording nothing."""

IN_THE_PLANNERS_LANE = {**ROLES, ARCHITECT: ARCHITECT_ROLE.model_copy(update={"lane": "planner"})}
"""The built-in roles and the architect, answering in the planner's lane."""


async def busy_refusal(
    root: Path, uploads: Uploads | None = None, telemetry: Telemetry = NO_TELEMETRY
) -> CommandRefused:
    """The refusal of a message with a file to the planner, in a session in ``root`` storing
    with ``uploads``, if given, as the architect answers in the planner's lane, through a
    control plane tracing with ``telemetry``."""
    stores = FileUploads(str(root)) if uploads is None else uploads
    host, _, launcher = session_for(
        root=str(root), roles=IN_THE_PLANNERS_LANE, uploads=stores, telemetry=telemetry
    )
    plane = ControlPlane([host], parts=PlaneParts(telemetry=telemetry))
    gate = asyncio.Event()
    launcher.planner_turns = [gated_planner(gate)]
    await send(plane, SendMessage(agent=ARCHITECT, text="Design."))
    await eventually(lambda: launcher.launches, poll=0)
    found = await refusal(plane, message(attachment("spec.md", SPEC)))
    gate.set()
    await close(plane)
    assert len(launcher.launches) == 1
    return found


async def test_a_message_while_another_role_answers_in_the_lane_is_refused_storing_nothing(
    tmp_path: Path,
) -> None:
    found = await busy_refusal(tmp_path)
    assert found == refused(BUSY, "The architect is already answering.")
    assert uploads_in(tmp_path) == []


class UnremovableUploads(FileUploads):
    """Uploads stored in a directory, from which none can be removed."""

    async def remove(self, stored: Sequence[StoredUpload]) -> None:
        raise UploadFailed("Couldn't remove the attachments in /work: read-only")


def refused_message_span(traced: Traced) -> ReadableSpan:
    """The span of the one ``SendMessage`` command ``traced`` saw refused."""
    [span] = [
        span
        for span in traced.spans(SpanName.COMMAND)
        if dict(span.attributes or {}).items()
        >= {("orbit.command.type", "send_message"), ("orbit.command.outcome", "refused")}
    ]
    return span


async def test_files_that_cant_be_removed_as_the_message_is_refused_leave_the_refusal_as_it_was(
    tmp_path: Path,
) -> None:
    traced = Traced()
    found = await busy_refusal(tmp_path, UnremovableUploads(str(tmp_path)), traced.telemetry)
    assert found == refused(BUSY, "The architect is already answering.")
    assert uploads_in(tmp_path) == [f"{TODAY}-spec.md"]
    span = refused_message_span(traced)
    assert span.status.status_code == StatusCode.ERROR
    assert span.status.description == "Couldn't remove the attachments in /work: read-only"
    [exception] = [event for event in span.events if event.name == "exception"]
    assert (exception.attributes or {})["exception.message"] == span.status.description


async def test_a_pdf_for_claude_code_is_stored_alone_and_named_as_a_pdf(tmp_path: Path) -> None:
    session, launcher = planner_session(tmp_path)
    await answered(session, message(attachment("a.pdf", make_pdf("Hi"), "application/pdf")))
    assert uploads_in(tmp_path) == [f"{TODAY}-a.pdf"]
    assert launcher.launches[0].prompt.startswith(
        f"Attached: .orbit/uploads/{TODAY}-a.pdf (pdf)\n\n"
    )


def kiro_session(root: Path) -> tuple[WorkspaceHost, ScriptedLauncher]:
    """A session in ``root`` whose planner runs on Kiro, reading attached text only, and chats
    for a turn."""
    kiro = ScriptedLauncher(FakeHost())
    kiro.capabilities = replace(EVERYTHING, attachments=frozenset({"text"}))
    kiro.planner_turns = [chats]
    roles = {**ROLES, PLANNER: ROLES[PLANNER].model_copy(update={"runtime": KIRO})}
    session, _, _ = session_for(root=str(root), host=kiro.host, roles=roles, launchers={KIRO: kiro})
    return session, kiro


async def test_a_pdf_for_kiro_is_stored_with_its_text_beside_it_both_named(
    tmp_path: Path,
) -> None:
    session, kiro = kiro_session(tmp_path)
    pdf = make_pdf("Hello there")
    events = await answered(session, message(attachment("Design.pdf", pdf, "application/pdf")))

    folder = tmp_path / ".orbit" / "uploads"
    assert (folder / f"{TODAY}-design.pdf").read_bytes() == pdf
    assert (folder / f"{TODAY}-design.pdf.txt").read_text() == "Hello there"
    assert kiro.launches[0].prompt.startswith(
        f"Attached: .orbit/uploads/{TODAY}-design.pdf (pdf)\n"
        f"Attached: .orbit/uploads/{TODAY}-design.pdf.txt (text)\n\n"
    )
    assert [file.name for file in sent(events).attachments] == [f"{TODAY}-design.pdf"]


async def test_an_image_for_kiro_is_refused_and_nothing_is_stored(tmp_path: Path) -> None:
    session, kiro = kiro_session(tmp_path)
    found = await refusal(session, message(attachment("shot.png", PNG, "image/png")))
    assert found == refused(INVALID, "Kiro can't read images.")
    assert uploads_in(tmp_path) == []
    assert kiro.launches == []


async def test_a_pdf_whose_text_cant_be_read_for_kiro_is_refused_and_nothing_is_stored(
    tmp_path: Path,
) -> None:
    session, kiro = kiro_session(tmp_path)
    bogus = re.sub(rb"/Length (\d+) >>", rb"/Length \1 /Filter /Bogus >>", make_pdf("Hi"))
    found = await refusal(session, message(attachment("odd.pdf", bogus, "application/pdf")))
    assert found == refused(INVALID, "odd.pdf: not a readable PDF")
    assert uploads_in(tmp_path) == []
    assert kiro.launches == []


async def test_the_files_count_and_size_are_on_the_commands_span(tmp_path: Path) -> None:
    traced = Traced()
    host, _, launcher = session_for(root=str(tmp_path), telemetry=traced.telemetry)
    launcher.planner_turns = [chats]
    plane = ControlPlane([host], parts=PlaneParts(telemetry=traced.telemetry))
    await send(plane, message(attachment("a.md", b"abc"), attachment("b.md", b"de")))
    await close(plane)

    [span] = [
        span
        for span in traced.spans(SpanName.COMMAND)
        if (span.attributes or {}).get("orbit.command.type") == "send_message"
    ]
    attributes = dict(span.attributes or {})
    assert (attributes["orbit.attachments.count"], attributes["orbit.attachments.bytes"]) == (2, 5)
