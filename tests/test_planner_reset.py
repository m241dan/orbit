"""Resetting the planner: its conversation ends, so the next prompt starts a fresh one, and its
role is read again from the project's config."""

from dataclasses import replace

from orbit.agent.api import ConfigError, Role, WorkspaceHost
from orbit.agent.application.planner_seat import (
    NO_PLANNER_MESSAGE,
    NOTHING_TO_RESET,
    PLANNER_BUSY_RESET,
    ROLE_KEPT,
)
from orbit.agent.domain.runtimes import CLAUDE
from orbit.agent.domain.verification import steps_note
from orbit.protocol import (
    BUSY,
    INVALID,
    NOT_CONFIGURED,
    PLANNER,
    UNKNOWN,
    ActivateSession,
    AddTask,
    AgentExited,
    CancelTurn,
    CommandRefused,
    ConversationReset,
    ErrorOccurred,
    Event,
    Notice,
    ResetConversation,
    SendMessage,
    TasksChanged,
    TaskSpec,
)
from orbit.wording import NO_STEPS_NOTE
from tests.agent_fakes import (
    CLAUDE_MODELS,
    ROLES,
    FakeStore,
    ScriptedLauncher,
    Stop,
    board,
    chats,
    events_until,
    hangs,
    idle,
    of_type,
    plan,
    proposes_two,
    refused,
    send,
    session_for,
    steps_chat,
    with_orbit_tools,
)
from tests.loop_quiet import quiet_within
from tests.session_builders import on_claude, opened, saved, store_with, switching
from tests.waiting import eventually

NEW_ROLE = with_orbit_tools(ROLES["planner"], ("propose_task",), instructions="Plan small.")


async def reset(session: WorkspaceHost) -> list[Event]:
    """The events from asking to reset the planner until it's reset."""
    await send(session, ResetConversation(agent=PLANNER))
    return await events_until(session, of_type(ConversationReset))


async def refusal(session: WorkspaceHost) -> Event:
    """What asking to reset the planner is answered with, when it's refused, past the greeting's
    note that there are no steps."""
    await send(session, ResetConversation(agent=PLANNER))
    answered = Stop("refused", lambda e: isinstance(e, CommandRefused | Notice) and not greeting(e))
    return (await events_until(session, answered))[-1]


def greeting(event: Event) -> bool:
    """Whether ``event`` is the greeting's note that there are no steps."""
    return event == Notice(message=NO_STEPS_NOTE)


async def planned_twice(launcher: ScriptedLauncher, session: WorkspaceHost) -> None:
    """Prompt the planner, reset it, and prompt it again."""
    launcher.planner_turns = [chats, chats]
    await plan(session, "Plan.")
    await reset(session)
    await plan(session, "Plan again.")


async def test_a_reset_ends_the_planners_agent_and_its_access() -> None:
    session, host, launcher = session_for()
    launcher.planner_turns = [chats]
    await plan(session, "Plan.")
    events = await reset(session)
    assert AgentExited(agent_id="agent-1", reason="finished") in events
    assert (await host.call("token-1", "propose_task", title="x", prompt="y")).is_error
    await session.close()


async def test_the_next_prompt_starts_a_fresh_conversation_told_the_steps_again() -> None:
    session, _, launcher = session_for()
    await planned_twice(launcher, session)
    fresh = launcher.launches[-1]
    assert fresh.agent.id == "agent-2"
    assert launcher.resumed == [None, None]
    assert fresh.prompt == f"{steps_note(())}\n\nPlan again."
    await session.close()


async def test_a_reset_saves_the_cleared_conversation() -> None:
    store = FakeStore()
    session, _, launcher = session_for(store=store)
    launcher.planner_turns = [chats]
    await plan(session, "Plan.")
    assert store.last.conversations == {PLANNER: on_claude("conversation-agent-1")}
    await reset(session)
    await eventually(lambda: store.last.conversations == {}, poll=0)  # Saving takes a while.
    assert store.last.conversations == {}
    await session.close()


async def test_draft_tasks_stay_after_a_reset() -> None:
    session, _, launcher = session_for()
    launcher.planner_turns = [proposes_two]
    drafts = board(await plan(session, "Plan."))
    await reset(session)
    await send(session, AddTask(task=TaskSpec(prompt="One more.")))
    after = board(await events_until(session, of_type(TasksChanged)))
    assert after[:-1] == drafts
    await session.close()


async def test_a_reset_rereads_the_planners_role() -> None:
    session, _, launcher = session_for(planner_role=lambda: NEW_ROLE)
    await planned_twice(launcher, session)
    fresh = launcher.launches[-1]
    assert (fresh.instructions, fresh.tools) == (
        "Plan small.",
        (
            "propose_task",
            "list_drafts",
            "read_draft",
            "edit_draft",
            "remove_draft",
            "move_draft",
            "finish_goal",
            "consult",
            "fetch_page",  # Habitats on, it's granted fetch_page (docs/habitats/network.md).
            "read_skill",
        ),
    )
    agents = session.agents
    assert agents is not None and agents.roles["coder"] == ROLES["coder"]
    await session.close()


async def test_an_invalid_config_keeps_the_planners_role_but_still_resets() -> None:
    def broken() -> Role | ConfigError:
        return ConfigError(".orbit/config.toml: roles.planner.tools: unknown tools ['fly']")

    session, _, launcher = session_for(planner_role=broken)
    launcher.planner_turns = [chats, chats]
    await plan(session, "Plan.")
    events = await reset(session)
    message = f"{ROLE_KEPT}: .orbit/config.toml: roles.planner.tools: unknown tools ['fly']"
    assert ErrorOccurred(code=INVALID, message=message) in events
    await plan(session, "Plan again.")
    fresh = launcher.launches[-1]
    assert (fresh.agent.id, fresh.tools) == (
        "agent-2",
        ROLES["planner"].granted_tools,  # Habitats on, with the habitat's tools.
    )
    await session.close()


async def test_a_reset_is_refused_while_the_planner_answers() -> None:
    session, _, launcher = session_for()
    launcher.planner_turns = [hangs]
    await send(session, SendMessage(agent=PLANNER, text="Plan."))
    await eventually(lambda: launcher.launches, poll=0)
    assert await refusal(session) == refused(BUSY, PLANNER_BUSY_RESET)
    await send(session, CancelTurn(lane="planner"))
    events = await events_until(session, idle("planner"))
    assert not any(isinstance(e, ConversationReset | AgentExited) for e in events)
    await session.close()


async def test_before_the_first_prompt_there_is_nothing_to_reset() -> None:
    session, _, _ = session_for()
    assert await refusal(session) == Notice(message=NOTHING_TO_RESET)
    await session.close()


async def test_resetting_needs_a_planner() -> None:
    session = WorkspaceHost()
    assert await refusal(session) == refused(NOT_CONFIGURED, NO_PLANNER_MESSAGE)
    await session.close()


async def test_a_restored_conversation_can_be_reset_before_its_first_prompt() -> None:
    chat, _, _ = steps_chat()
    assert not chat.started
    chat.restore("saved-1")
    assert chat.started


async def test_resetting_a_restored_conversation_starts_the_next_prompt_afresh() -> None:
    store = store_with(saved("auth", conversations={PLANNER: on_claude("conversation-x")}))
    session, launcher = switching(store)
    await opened(session, ActivateSession(session="auth"))
    events = await reset(session)
    assert not any(isinstance(e, AgentExited | Notice) for e in events)
    await eventually(lambda: store.last.conversations == {}, poll=0)  # Saving takes a while.
    assert store.last.conversations == {}
    launcher.planner_turns = [chats]
    await plan(session, "Plan.")
    assert launcher.resumed == [None]
    assert launcher.launches[-1].prompt == f"{steps_note(())}\n\nPlan."
    await session.close()


async def test_only_the_planners_conversation_can_be_reset() -> None:
    store = FakeStore()
    session, _, launcher = session_for(store=store)
    launcher.planner_turns = [chats]
    await plan(session, "Plan.")
    for agent in ("coder", "nobody"):
        await send(session, ResetConversation(agent=agent))
        events = await events_until(session, of_type(CommandRefused))
        message = (
            f"Agent {agent!r} has no conversation to reset;"
            " the agents with one are planner and experimenter."
        )
        assert events[-1] == refused(UNKNOWN, message)
        assert not any(isinstance(e, ConversationReset | AgentExited) for e in events)
    await quiet_within(0.01)  # Saving takes a while.
    assert store.last.conversations == {PLANNER: on_claude("conversation-agent-1")}
    await session.close()


FAST = replace(CLAUDE_MODELS, aliases={**CLAUDE_MODELS.aliases, "fast": "claude-haiku-5-5"})
"""Claude Code's models, with the alias ``fast`` a user config adds."""

ON_FAST = ROLES["planner"].model_copy(update={"model": "fast"})
"""The planner's role on the model ``fast``."""


async def test_a_reread_role_on_an_alias_added_since_startup_is_kept_out() -> None:
    models = {CLAUDE: CLAUDE_MODELS}
    session, _, launcher = session_for(planner_role=lambda: ON_FAST, models=models)
    launcher.planner_turns = [chats, chats]
    await plan(session, "Plan.")
    events = await reset(session)
    aliases = 'fable, opus, sonnet, haiku or a full id starting with "claude-"'
    message = f"{ROLE_KEPT}: planner's model \"fast\" doesn't resolve: the runtime claude takes"
    assert ErrorOccurred(code=INVALID, message=f"{message} the aliases {aliases}.") in events
    await plan(session, "Plan again.")
    assert launcher.launches[-1].settings.model == ROLES["planner"].model
    await session.close()


async def test_a_reread_role_on_an_alias_the_startup_table_has_launches_with_its_id() -> None:
    session, _, launcher = session_for(planner_role=lambda: ON_FAST, models={CLAUDE: FAST})
    await planned_twice(launcher, session)
    assert launcher.launches[-1].settings.model == "claude-haiku-5-5"
    await session.close()


async def test_a_reread_role_leaving_a_startup_alias_launches_without_a_model() -> None:
    roles = {**ROLES, "planner": ON_FAST}
    old_role = lambda: ROLES["planner"]  # noqa: E731
    session, _, launcher = session_for(planner_role=old_role, roles=roles, models={CLAUDE: FAST})
    await planned_twice(launcher, session)
    assert [launch.settings.model for launch in launcher.launches] == ["claude-haiku-5-5", None]
    await session.close()
