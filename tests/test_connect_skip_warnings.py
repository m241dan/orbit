from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.checks import ConfiguredChecks
from orbit.agent.domain.ownership import WorkspaceOwner, read_only_note
from orbit.agent.domain.skipped_settings import word_skipped
from orbit.protocol import Notice
from orbit.wording import NO_STEPS_NOTE
from tests.agent_fakes import close, host_for
from tests.connection_helpers import joined, received

COLOUR = word_skipped("colour")
SHADE = word_skipped("shade")


async def greeting_notes(session: WorkspaceHost, name: str = "later") -> list[str]:
    connection = await joined(session, name)
    return [event.message for event in await received(connection) if isinstance(event, Notice)]


async def test_a_connect_greets_with_the_skipped_warnings_after_the_steps_note() -> None:
    session = host_for(workspace="w", startup_notes=["n"])
    session._desk.use_checks(ConfiguredChecks(skipped=(COLOUR, SHADE)))

    notes = await greeting_notes(session)

    assert notes == ["Workspace: w", NO_STEPS_NOTE, COLOUR, SHADE, "n"]
    await close(session)


async def test_a_connect_greets_with_the_owner_note_before_the_skipped_warnings() -> None:
    owner = WorkspaceOwner(pid=42)
    session = host_for(owner=owner, startup_notes=["n"])
    session._desk.use_checks(ConfiguredChecks(skipped=(COLOUR,)))

    notes = await greeting_notes(session)

    assert notes == [NO_STEPS_NOTE, read_only_note(owner), COLOUR, "n"]
    await close(session)


async def test_a_connect_after_the_skipped_setting_is_gone_is_not_warned_of_it() -> None:
    session = host_for(workspace="w")
    session._desk.use_checks(ConfiguredChecks(skipped=(COLOUR,)))
    assert COLOUR in await greeting_notes(session, "first")

    session._desk.use_checks(ConfiguredChecks())

    assert COLOUR not in await greeting_notes(session, "second")
    await close(session)


async def test_a_start_up_warning_among_the_start_up_notes_greets_once() -> None:
    session = host_for(checks=ConfiguredChecks(skipped=(COLOUR,)), startup_notes=[COLOUR, "n"])

    notes = await greeting_notes(session)

    assert notes == [NO_STEPS_NOTE, COLOUR, "n"]
    await close(session)


async def test_a_start_up_warning_a_landing_fixes_no_longer_greets() -> None:
    session = host_for(checks=ConfiguredChecks(skipped=(COLOUR,)), startup_notes=[COLOUR, "n"])
    session._desk.use_checks(ConfiguredChecks())

    notes = await greeting_notes(session)

    assert notes == [NO_STEPS_NOTE, "n"]
    await close(session)


async def test_a_landed_warning_matching_a_start_up_note_greets_once() -> None:
    session = host_for(startup_notes=[COLOUR])
    session._desk.use_checks(ConfiguredChecks(skipped=(COLOUR,)))

    notes = await greeting_notes(session)

    assert notes == [NO_STEPS_NOTE, COLOUR]
    await close(session)


async def test_a_warning_the_checks_skip_twice_greets_once() -> None:
    session = host_for()
    session._desk.use_checks(ConfiguredChecks(skipped=(COLOUR, COLOUR)))

    notes = await greeting_notes(session)

    assert notes == [NO_STEPS_NOTE, COLOUR]
    await close(session)


async def test_a_start_up_note_worded_as_a_skip_warning_never_greets() -> None:
    session = host_for(startup_notes=[COLOUR, "n"])

    notes = await greeting_notes(session)

    assert notes == [NO_STEPS_NOTE, "n"]
    await close(session)
