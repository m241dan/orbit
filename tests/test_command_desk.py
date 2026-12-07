"""The CommandDesk sending commands and following what the backend makes of each."""

from dataclasses import replace

from orbit.protocol import (
    INTERNAL,
    INVALID,
    PLANNER,
    AcceptTask,
    AddWorkspace,
    CommandAccepted,
    CommandEnvelope,
    CommandRefused,
    ErrorOccurred,
    Event,
    Hello,
    History,
    ListDirectory,
    MessageSent,
    NotConnected,
    RunTasks,
    SendMessage,
    Welcome,
)
from orbit.tui.view.commands import CommandDesk, Shown
from orbit.tui.view.outcomes import Awaited


class Desk:
    """A CommandDesk recording what it sends, reports and shows; sends raise ``failing``."""

    def __init__(self) -> None:
        self.sent: list[CommandEnvelope] = []
        self.reported: list[Event] = []
        self.shown: list[Shown] = []
        self.log: list[str] = []
        self.failing: Exception | None = None
        self.desk = CommandDesk(self._send, self.reported.append, self.shown.append)

    async def _send(self, envelope: CommandEnvelope) -> None:
        if self.failing is not None:
            raise self.failing
        self.sent.append(envelope)

    def noted(self, text: str) -> Awaited:
        """Awaiting an outcome by logging ``text`` and how it went."""
        return Awaited(
            accepted=lambda: self.log.append(f"{text} accepted"),
            refused=lambda: self.log.append(f"{text} refused"),
        )

    @property
    def last_id(self) -> str:
        return self.sent[-1].command_id


MESSAGE = SendMessage(agent=PLANNER, text="hi")


async def test_a_command_sent_goes_out_under_a_fresh_id() -> None:
    desk = Desk()
    assert await desk.desk.send(RunTasks())
    assert await desk.desk.send(RunTasks())
    assert [envelope.payload for envelope in desk.sent] == [RunTasks(), RunTasks()]
    assert desk.sent[0].command_id != desk.sent[1].command_id


async def test_the_echo_of_a_message_sent_here_is_skipped() -> None:
    desk = Desk()
    await desk.desk.send(MESSAGE)
    desk.desk.answer(MessageSent(command_id=desk.last_id, agent=PLANNER, text="hi"))
    assert desk.shown == []


async def test_the_echo_of_a_message_from_another_frontend_is_shown() -> None:
    desk = Desk()
    await desk.desk.send(MESSAGE)
    desk.desk.answer(MessageSent(command_id=desk.last_id, agent=PLANNER, text="hi"))
    echo = MessageSent(command_id="elsewhere", agent=PLANNER, text="hi")
    desk.desk.answer(echo)
    assert desk.shown == [echo]


async def test_the_echo_of_a_message_whose_outcome_came_first_is_shown() -> None:
    desk = Desk()
    await desk.desk.send(MESSAGE)
    desk.desk.answer(CommandAccepted(command_id=desk.last_id))
    echo = MessageSent(command_id=desk.last_id, agent=PLANNER, text="hi")
    desk.desk.answer(echo)
    assert desk.shown == [echo]


async def test_an_accepted_command_does_what_awaits_its_acceptance_and_shows_nothing() -> None:
    desk = Desk()
    await desk.desk.send(RunTasks(), desk.noted("run"))
    desk.desk.answer(CommandAccepted(command_id=desk.last_id))
    desk.desk.answer(CommandAccepted(command_id=desk.last_id))
    assert desk.log == ["run accepted"]
    assert desk.shown == []


async def test_a_refused_command_does_what_awaits_its_refusal_and_is_shown() -> None:
    desk = Desk()
    await desk.desk.send(RunTasks(), desk.noted("run"))
    refusal = CommandRefused(command_id=desk.last_id, code=INVALID, message="no")
    desk.desk.answer(refusal)
    assert desk.log == ["run refused"]
    assert desk.shown == [refusal]


async def test_a_welcome_settles_nothing() -> None:
    desk = Desk()
    await desk.desk.send(RunTasks(), desk.noted("run"))
    desk.desk.answer(Welcome(command_id=desk.last_id, server_version="1"))
    assert desk.log == []
    assert desk.shown == []


async def test_a_command_sent_while_not_connected_is_reported_refused() -> None:
    desk = Desk()
    desk.failing = NotConnected()
    assert not await desk.desk.send(MESSAGE, desk.noted("message"))
    [refusal] = desk.reported
    assert isinstance(refusal, CommandRefused)
    assert (refusal.code, refusal.message) == (INVALID, str(NotConnected()))
    desk.desk.answer(refusal)
    assert desk.log == ["message refused"]
    assert desk.shown == [refusal]


async def test_a_command_that_fails_to_send_settles_refused_and_reports_the_failure() -> None:
    desk = Desk()
    desk.failing = RuntimeError("boom")
    hello = Hello(client="test", protocol_version=1)
    assert not await desk.desk.send(hello, desk.noted("hello"), failure="Couldn't start")
    assert desk.log == ["hello refused"]
    assert desk.reported == [ErrorOccurred(code=INTERNAL, message="Couldn't start: boom")]


async def test_a_failure_to_send_reports_the_default_failure_text() -> None:
    desk = Desk()
    desk.failing = RuntimeError("boom")
    assert not await desk.desk.send(RunTasks())
    assert desk.reported == [
        ErrorOccurred(code=INTERNAL, message="Couldn't send the command: boom")
    ]


async def test_a_refusal_tells_what_awaits_it_why_and_is_not_shown() -> None:
    desk = Desk()
    reasons: list[str] = []
    await desk.desk.send(RunTasks(), Awaited(why=reasons.append))
    desk.desk.answer(CommandRefused(command_id=desk.last_id, code=INVALID, message="no"))
    assert reasons == ["no"]
    assert desk.shown == []  # What takes why shows it, where the user looks.


async def test_an_acceptance_tells_no_reason() -> None:
    desk = Desk()
    reasons: list[str] = []
    await desk.desk.send(RunTasks(), Awaited(why=reasons.append))
    desk.desk.answer(CommandAccepted(command_id=desk.last_id))
    assert reasons == []


async def test_a_failure_to_send_tells_what_awaits_it_why() -> None:
    desk = Desk()
    desk.failing = RuntimeError("boom")
    reasons: list[str] = []
    assert not await desk.desk.send(RunTasks(), Awaited(why=reasons.append))
    assert reasons == ["Couldn't send the command: boom"]
    assert desk.reported == []  # What takes why shows it, so the failure shows once.


async def test_a_refusal_tells_what_awaits_it_its_code() -> None:
    desk = Desk()
    codes: list[str] = []
    await desk.desk.send(RunTasks(), Awaited(code=codes.append))
    desk.desk.answer(CommandRefused(command_id=desk.last_id, code=INVALID, message="no"))
    assert codes == [INVALID]


async def test_a_failure_to_send_tells_what_awaits_it_an_internal_code() -> None:
    desk = Desk()
    desk.failing = RuntimeError("boom")
    codes: list[str] = []
    assert not await desk.desk.send(RunTasks(), Awaited(code=codes.append))
    assert codes == [INTERNAL]


async def test_two_commands_in_flight_each_hear_their_own_outcome() -> None:
    desk = Desk()
    await desk.desk.send(AcceptTask(task_id="1"), desk.noted("first"))
    first = desk.last_id
    await desk.desk.send(AcceptTask(task_id="2"), desk.noted("second"))
    desk.desk.answer(CommandAccepted(command_id=desk.last_id))
    desk.desk.answer(CommandRefused(command_id=first, code=INVALID, message="no"))
    assert desk.log == ["second accepted", "first refused"]


async def test_two_workspaces_added_in_flight_each_hear_their_own_outcome() -> None:
    desk = Desk()
    reasons: list[str] = []
    first = Awaited(accepted=lambda: desk.log.append("first accepted"), why=reasons.append)
    await desk.desk.send(AddWorkspace(path="/srv/a"), first)
    first_id = desk.last_id
    await desk.desk.send(AddWorkspace(path="/srv/b"), desk.noted("second"))
    desk.desk.answer(CommandRefused(command_id=desk.last_id, code=INVALID, message="no"))
    desk.desk.answer(CommandAccepted(command_id=first_id))
    assert desk.log == ["second refused", "first accepted"]
    assert reasons == []


async def test_a_newer_superseding_request_drops_what_awaited_the_older() -> None:
    desk = Desk()
    request = History(session="s1", before_seq=501)
    await desk.desk.send(request, replace(desk.noted("older"), supersedes=True))
    older = desk.last_id
    await desk.desk.send(request, replace(desk.noted("newer"), supersedes=True))
    desk.desk.answer(CommandRefused(command_id=older, code=INVALID, message="no"))
    desk.desk.answer(CommandAccepted(command_id=desk.last_id))
    assert desk.log == ["newer accepted"]


async def superseded_listing(desk: Desk, reasons: list[str], codes: list[str]) -> str:
    """The id of a listing ``desk`` sent and then superseded with another, each logging how
    it went and telling ``reasons`` and ``codes`` why it was refused."""

    def listing(text: str) -> Awaited:
        noted = desk.noted(text)
        return replace(noted, why=reasons.append, code=codes.append, supersedes=True)

    await desk.desk.send(ListDirectory(path="/srv/projects/app"), listing("older"))
    older = desk.last_id
    await desk.desk.send(ListDirectory(path="/srv"), listing("newer"))
    return older


async def test_a_superseded_commands_late_refusal_is_left_out() -> None:
    desk = Desk()
    reasons: list[str] = []
    codes: list[str] = []
    older = await superseded_listing(desk, reasons, codes)
    desk.desk.answer(CommandRefused(command_id=older, code=INVALID, message="Permission denied"))
    assert (desk.shown, desk.log, reasons, codes) == ([], [], [], [])


async def test_a_superseded_commands_late_acceptance_is_left_out() -> None:
    desk = Desk()
    older = await superseded_listing(desk, [], [])
    desk.desk.answer(CommandAccepted(command_id=older))
    assert (desk.shown, desk.log) == ([], [])


async def test_the_superseding_commands_refusal_still_tells_why() -> None:
    desk = Desk()
    reasons: list[str] = []
    codes: list[str] = []
    older = await superseded_listing(desk, reasons, codes)
    desk.desk.answer(CommandRefused(command_id=older, code=INVALID, message="old"))
    desk.desk.answer(CommandRefused(command_id=desk.last_id, code=INVALID, message="no"))
    assert (desk.log, reasons, codes, desk.shown) == (["newer refused"], ["no"], [INVALID], [])


async def test_a_superseded_commands_outcome_is_left_out_only_once() -> None:
    desk = Desk()
    older = await superseded_listing(desk, [], [])
    desk.desk.answer(CommandAccepted(command_id=older))
    refusal = CommandRefused(command_id=older, code=INVALID, message="again")
    desk.desk.answer(refusal)
    assert desk.shown == [refusal]


async def test_an_outcome_of_an_unknown_command_does_nothing() -> None:
    desk = Desk()
    await desk.desk.send(RunTasks(), desk.noted("run"))
    desk.desk.answer(CommandAccepted(command_id="unknown"))
    assert desk.log == []
