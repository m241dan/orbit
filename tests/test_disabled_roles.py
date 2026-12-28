import asyncio
from collections.abc import Iterable

from orbit.agent.application.ports import Reply
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.roles import Role
from orbit.protocol import (
    ARBITER,
    BUILT_IN_ROLE_NAMES,
    CODER,
    DRIFT_REVIEWER,
    EXPERIMENTER,
    FINAL_STATUSES,
    HABITAT_BUILDER,
    INVALID,
    KNOWLEDGE_REVIEW,
    KNOWLEDGE_REVIEWERS,
    KNOWLEDGE_SWEEP,
    LENS_REVIEWERS,
    LESSONS,
    LESSONS_WRITER,
    NOT_CONFIGURED,
    OVERVIEW,
    OVERVIEW_WRITER,
    PLANNER,
    PROVER,
    REVIEWER,
    SCENARIO_WRITER,
    SUPER_LENS_REVIEWERS,
    SUPER_REVIEW,
    UNKNOWN,
    AcceptTask,
    AddTask,
    AgentEntry,
    BusyChanged,
    CancelTurn,
    Catalog,
    Command,
    CommandAccepted,
    CommandRefused,
    ConversationReset,
    EditTask,
    Event,
    FireTrigger,
    ResetConversation,
    RunTasks,
    SendMessage,
    Settings,
    SettingsChanged,
    TaskListChanged,
    TaskSpec,
    TurnEndReason,
    TurnFinished,
    UpdateSettings,
)
from tests.agent_fakes import (
    ACCEPTED,
    ROLES,
    SURVEYOR,
    SURVEYOR_ROLE,
    Call,
    FakeTree,
    Script,
    Steps,
    Surveyor,
    board,
    board_of,
    chats,
    claims_done,
    events_until,
    files,
    lane_of,
    of_type,
    plan,
    put_on_board,
    refused,
    reports,
    send,
    session_for,
    settle,
    snapshot_of,
    start,
    suggests,
    super_every,
    until_idle,
    verified,
)
from tests.plane_fakes import read_catalog

CODE = TaskSpec(prompt="Add a flag.")


def disabling(*names: str) -> dict[str, Role]:
    return {
        name: role.model_copy(update={"enabled": name not in names}) for name, role in ROLES.items()
    }


def disabled(role: str) -> CommandRefused:
    return refused(NOT_CONFIGURED, f"{role} is disabled in this project's configuration.")


CODER_DISABLED = Reply("coder is disabled in this project's configuration.", is_error=True)


async def refusal_of(session: WorkspaceHost, command: Command) -> list[Event]:
    await send(session, command)
    return await events_until(session, of_type(CommandRefused))


def fireable(listed: Catalog) -> list[str]:
    return [trigger.name for trigger in listed.triggers if trigger.manual]


async def test_with_every_role_enabled_the_catalog_lists_them_their_triggers_and_lanes() -> None:
    session, _, _ = session_for(tree=FakeTree(), review=True)
    listed = await read_catalog(session)
    assert tuple(agent.name for agent in listed.agents) == BUILT_IN_ROLE_NAMES
    assert [(trigger.name, trigger.tab) for trigger in listed.triggers] == [
        ("review", None),
        ("prove", "review"),
        ("merge-pass", "review"),
        ("super-merge-pass", "super-review"),
        (SUPER_REVIEW, "super-review"),
        ("knowledge-review", "knowledge-review"),
        ("knowledge-sweep", "knowledge-review"),
        ("lessons", "lessons"),
        ("super-fix-review", "review"),
        (OVERVIEW, "overview"),
    ]
    assert fireable(listed) == [SUPER_REVIEW, KNOWLEDGE_REVIEW, KNOWLEDGE_SWEEP, LESSONS, OVERVIEW]
    assert listed.lanes == ("work", "planner", "experimenter", "review", "habitat", "scenario")


async def test_one_disabled_super_lens_leaves_the_super_review_in_the_catalog() -> None:
    session, _, _ = session_for(tree=FakeTree(), review=True, roles=disabling(DRIFT_REVIEWER))
    listed = await read_catalog(session)
    assert fireable(listed)[0] == SUPER_REVIEW
    assert DRIFT_REVIEWER not in [agent.name for agent in listed.agents]


async def test_disabled_reviewers_and_planner_take_their_lanes_out_of_the_catalog() -> None:
    roles = disabling(
        PLANNER,
        REVIEWER,
        *LENS_REVIEWERS,
        *SUPER_LENS_REVIEWERS,
        *KNOWLEDGE_REVIEWERS,
        PROVER,
        LESSONS_WRITER,
    )
    session, _, _ = session_for(tree=FakeTree(), review=True, roles=roles)
    listed = await read_catalog(session)
    assert [agent.name for agent in listed.agents] == [
        EXPERIMENTER,
        CODER,
        OVERVIEW_WRITER,
        HABITAT_BUILDER,
        SCENARIO_WRITER,
        ARBITER,
    ]
    assert listed.lanes == ("work", "experimenter", "habitat", "scenario")


def lanes_of(agents: Iterable[AgentEntry]) -> dict[str, str]:
    return {agent.name: agent.lane for agent in agents}


async def test_the_catalog_lists_the_prover_in_the_lane_the_reviewers_moved_to() -> None:
    moved = {
        name: ROLES[name].model_copy(update={"lane": "lenses"})
        for name in (REVIEWER, *LENS_REVIEWERS, *SUPER_LENS_REVIEWERS, *KNOWLEDGE_REVIEWERS)
    }
    session, _, _ = session_for(tree=FakeTree(), review=True, roles={**ROLES, **moved})
    listed = await read_catalog(session)
    [entry] = listed.workspaces
    assert lanes_of(listed.agents)[PROVER] == "lenses"
    assert lanes_of(entry.agents)[PROVER] == "lenses"
    assert lanes_of(listed.agents)[LESSONS_WRITER] == "review"


async def test_the_catalog_lists_a_prover_without_lane_reviewers_in_its_own_lane() -> None:
    roles = {
        **disabling(REVIEWER, *LENS_REVIEWERS, *SUPER_LENS_REVIEWERS, *KNOWLEDGE_REVIEWERS),
        PROVER: ROLES[PROVER].model_copy(update={"lane": "proofs"}),
    }
    session, _, _ = session_for(tree=FakeTree(), review=True, roles=roles)
    listed = await read_catalog(session)
    assert lanes_of(listed.agents)[PROVER] == "proofs"


async def test_firing_the_super_review_with_its_lenses_disabled_is_refused_as_unknown() -> None:
    roles = disabling(*SUPER_LENS_REVIEWERS)
    session, _, _ = session_for(tree=FakeTree(), review=True, roles=roles)
    events = await refusal_of(session, FireTrigger(trigger=SUPER_REVIEW))
    await session.close()
    message = (
        "No trigger 'super-review'; the triggers are knowledge-review, knowledge-sweep, lessons"
        " and overview."
    )
    assert events[-1] == refused(UNKNOWN, message)
    assert not any(isinstance(event, TaskListChanged) for event in events)


async def test_a_disabled_reviewer_queues_no_review_as_work_lands() -> None:
    session, _, launcher = session_for(
        claims_done,
        reviewers=(suggests(),),
        tree=FakeTree(),
        review=True,
        roles=disabling(REVIEWER),
    )
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()
    assert [(t.task.role, t.status) for t in board(events)] == [(CODER, "completed")]
    assert [launch.agent.role for launch in launcher.launches] == [CODER]


async def test_disabled_super_lenses_queue_no_super_review_however_many_commits_land() -> None:
    session, _, _ = session_for(
        claims_done,
        reviewers=(suggests(),),
        tree=FakeTree(),
        review=True,
        triggers=super_every(1),
        roles=disabling(*SUPER_LENS_REVIEWERS),
    )
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()
    assert [t.task.role for t in board(events)] == [CODER, REVIEWER]


async def test_a_message_to_a_disabled_planner_is_refused_freeing_its_lane() -> None:
    session, _, launcher = session_for(roles=disabling(PLANNER))
    events = await refusal_of(session, SendMessage(agent=PLANNER, text="Plan it."))
    await session.close()
    assert events[-1] == disabled(PLANNER)
    assert BusyChanged(busy=False, lane="planner") in events
    assert launcher.launches == []


async def test_a_disabled_planners_lane_leaves_the_snapshot_and_cancel_turn_refuses_it() -> None:
    session, _, _ = session_for(roles=disabling(PLANNER))
    busy = (await snapshot_of(session)).busy
    events = await refusal_of(session, CancelTurn(lane="planner"))
    await session.close()
    assert (busy, session.lanes) == (
        {
            "work": False,
            "experimenter": False,
            "review": False,
            "habitat": False,
            "scenario": False,
        },
        ("work", "experimenter", "review", "habitat", "scenario"),
    )
    assert events[-1] == refused(
        UNKNOWN,
        "No lane 'planner'; the lanes are work, experimenter, review, habitat and scenario.",
    )


async def test_a_planner_disabled_as_a_reset_reads_its_role_again_takes_its_lane_out() -> None:
    muted = ROLES[PLANNER].model_copy(update={"enabled": False})
    session, _, launcher = session_for(planner_role=lambda: muted)
    launcher.planner_turns = [chats]
    await plan(session, "Plan it.")
    enabled = session.lanes
    await send(session, ResetConversation(agent=PLANNER))
    await events_until(session, lambda e: e == ConversationReset(agent=PLANNER))
    busy = (await snapshot_of(session)).busy
    events = await refusal_of(session, CancelTurn(lane="planner"))
    await session.close()
    assert enabled == ("work", "planner", "experimenter", "review", "habitat", "scenario")
    assert (busy, session.lanes) == (
        {
            "work": False,
            "experimenter": False,
            "review": False,
            "habitat": False,
            "scenario": False,
        },
        ("work", "experimenter", "review", "habitat", "scenario"),
    )
    assert events[-1] == refused(
        UNKNOWN,
        "No lane 'planner'; the lanes are work, experimenter, review, habitat and scenario.",
    )


async def test_the_planners_settings_still_change_while_it_is_disabled_for_new_tasks() -> None:
    session, _, _ = session_for(roles=disabling(PLANNER))
    picked = Settings(model="haiku", tool_access="full")
    await send(session, UpdateSettings(role=PLANNER, settings=picked))
    events = await events_until(session, of_type(CommandAccepted))
    await session.close()
    assert SettingsChanged(role=PLANNER, settings=picked) in events
    assert (await snapshot_of(session)).settings == picked


async def test_resetting_a_disabled_planners_conversation_is_refused() -> None:
    session, _, _ = session_for(roles=disabling(PLANNER))
    events = await refusal_of(session, ResetConversation(agent=PLANNER))
    await session.close()
    assert events[-1] == disabled(PLANNER)


async def test_adding_a_task_in_a_disabled_role_is_refused_naming_it() -> None:
    session, _, _ = session_for(roles=disabling(CODER))
    events = await refusal_of(session, AddTask(task=CODE))
    await session.close()
    assert events[-1] == disabled(CODER)
    assert board_of(session).tasks == ()


async def test_editing_a_task_into_a_disabled_role_is_refused_naming_it() -> None:
    session, _, _ = session_for(roles=disabling(CODER))
    put_on_board(session, TaskSpec(prompt="Look into it.", role=REVIEWER))
    events = await refusal_of(session, EditTask(task_id="1", task=CODE))
    await session.close()
    assert events[-1] == disabled(CODER)
    assert [state.task.role for state in board_of(session).tasks] == [REVIEWER]


async def test_accepting_a_draft_in_a_disabled_role_is_refused_leaving_it_a_draft() -> None:
    session, _, _ = session_for(roles=disabling(CODER))
    board_of(session).add_draft(CODE, "planner")
    events = await refusal_of(session, AcceptTask(task_id="1"))
    await session.close()
    assert events[-1] == disabled(CODER)
    assert [state.status for state in board_of(session).tasks] == ["draft"]


async def test_accepting_a_task_in_a_disabled_role_that_isnt_a_draft_is_refused_as_such() -> None:
    session, _, _ = session_for(roles=disabling(CODER))
    put_on_board(session, CODE)
    events = await refusal_of(session, AcceptTask(task_id="1"))
    await session.close()
    assert events[-1] == refused(INVALID, "Task '1' isn't a draft.")


async def test_accepting_a_missing_task_with_a_role_disabled_is_refused_as_unknown() -> None:
    session, _, _ = session_for(roles=disabling(CODER))
    events = await refusal_of(session, AcceptTask(task_id="9"))
    await session.close()
    assert events[-1] == refused(UNKNOWN, "No task with id '9'.")


async def test_with_every_role_enabled_accepting_a_coder_draft_makes_it_pending() -> None:
    session, _, _ = session_for()
    board_of(session).add_draft(CODE, "planner")
    await send(session, AcceptTask(task_id="1"))
    events = await events_until(session, of_type(CommandAccepted))
    await session.close()
    assert events[-1] == ACCEPTED
    assert [state.status for state in board_of(session).tasks] == ["pending"]


async def test_running_tasks_with_one_pending_in_a_disabled_role_is_refused_naming_it() -> None:
    session, _, launcher = session_for(claims_done, roles=disabling(CODER))
    put_on_board(session, CODE)
    events = await refusal_of(session, RunTasks())
    await session.close()
    assert events[-1] == disabled(CODER)
    assert [state.status for state in board_of(session).tasks] == ["pending"]
    assert launcher.launches == []


async def test_a_disabled_roles_task_is_left_on_the_board_by_a_run_it_does_not_block() -> None:
    survey = TaskSpec(prompt="Survey the code.", role=SURVEYOR)
    queued: list[WorkspaceHost] = []

    async def queues_meanwhile(call: Call) -> TurnEndReason:
        put_on_board(queued[0], CODE, survey)
        return await Surveyor()(call)

    session, _, launcher = session_for(
        queues_meanwhile,
        Surveyor(),
        verification=verified(Steps(True)),
        tree=FakeTree(),
        roles={**disabling(CODER), SURVEYOR: SURVEYOR_ROLE},
    )
    queued.append(session)
    put_on_board(session, survey)
    await send(session, RunTasks())
    events = await until_idle(session)
    await session.close()
    shown = [(t.task.role, t.status) for t in board(events)]
    assert shown == [(SURVEYOR, "completed"), (CODER, "pending"), (SURVEYOR, "completed")]
    assert [launch.agent.role for launch in launcher.launches] == [SURVEYOR, SURVEYOR]


def super_reviewed(events: list[Event]) -> bool:
    listed = any(isinstance(event, TaskListChanged) for event in events)
    return listed and any(
        t.task.role == REVIEWER and t.status in FINAL_STATUSES for t in board(events)
    )


LENS_TASKS = list(SUPER_LENS_REVIEWERS)


async def super_review_suggesting(roles: dict[str, Role], replies: list[Reply]) -> list[Event]:
    """The events until a super review with ``roles`` files a finding as a task and finishes, the
    filing's replies going to ``replies``; the session is closed after."""
    session, _, _ = session_for(
        reports(("No tests", "normal")),
        claims_done,
        claims_done,
        reviewers=(files("Add tests", ["F1"], [], replies=replies),),
        tree=FakeTree(),
        review=True,
        roles=roles,
    )
    await send(session, FireTrigger(trigger=SUPER_REVIEW))
    events = await asyncio.wait_for(settle(session, until=super_reviewed), 10)
    assert not lane_of(session).planner.open_batches
    await session.close()
    return events


async def test_a_reviewers_suggestion_is_refused_while_the_coder_is_disabled() -> None:
    replies: list[Reply] = []
    events = await super_review_suggesting(disabling(CODER), replies)
    assert replies == [CODER_DISABLED]
    assert [t.task.role for t in board(events)] == [*LENS_TASKS, REVIEWER]


async def test_with_every_role_enabled_a_reviewers_suggestion_is_queued() -> None:
    replies: list[Reply] = []
    events = await super_review_suggesting(ROLES, replies)
    assert replies == [Reply("Queued as task 5.")]
    assert [t.task.role for t in board(events)] == [*LENS_TASKS, REVIEWER, CODER]


def proposes_the_flag(replies: list[Reply]) -> Script:

    async def turn(call: Call) -> TurnEndReason:
        replies.append(await call("propose_task", title="Add the flag", prompt="Add --fast."))
        return "completed"

    return turn


async def test_a_planners_proposal_is_refused_while_the_coder_is_disabled() -> None:
    replies: list[Reply] = []
    session, _, launcher = session_for(roles=disabling(CODER))
    launcher.planner_turns = [proposes_the_flag(replies)]
    events = await plan(session, "Plan it.")
    await session.close()
    assert replies == [CODER_DISABLED]
    assert any(isinstance(e, TurnFinished) and e.reason == "completed" for e in events)
    assert board_of(session).tasks == ()


async def test_with_every_role_enabled_a_planners_proposal_becomes_a_draft() -> None:
    replies: list[Reply] = []
    session, _, launcher = session_for()
    launcher.planner_turns = [proposes_the_flag(replies)]
    await plan(session, "Plan it.")
    await session.close()
    assert replies == [Reply("Added draft task 1; the user will accept or drop it.")]
    assert [(t.task.role, t.status) for t in board_of(session).tasks] == [(CODER, "draft")]
