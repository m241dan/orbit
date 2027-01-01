from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from orbit.protocol import (
    AUTO_DONE,
    AUTO_PLANNER_FAILED,
    CODER,
    DEFAULT_PLANNER_DEPTH,
    DEFAULT_RUNTIME,
    INTERNAL,
    MANUAL_ORIGIN,
    MISSED_USER_KIND,
    PAUSED_FOR_API_UNAVAILABLE,
    PLANNER,
    PLANNER_LANE,
    PLANNER_ORIGIN,
    REVIEW_ORIGIN,
    SUPER_REVIEW,
    UNSETTLED_STATUSES,
    WORK_LANE,
    AcceptTask,
    ActivateSession,
    Activity,
    AddTask,
    AgentEntry,
    AgentExited,
    AgentReply,
    AgentRequest,
    AgentStarted,
    AssistantMessage,
    Attach,
    AttachedFile,
    Attachment,
    AutoEnded,
    BusyChanged,
    CancelAgent,
    CancelTurn,
    Catalog,
    ConversationReset,
    EditTask,
    Effort,
    ErrorOccurred,
    EventEnvelope,
    FindingState,
    FireTrigger,
    History,
    MessageSent,
    NewSession,
    OpenRequest,
    PlannerDepthChanged,
    ProgressNoted,
    RemoveTask,
    ResetConversation,
    ReviewStatus,
    RunningAgent,
    RunTasks,
    SendMessage,
    SessionStateChanged,
    SessionSummary,
    Settings,
    SettingsChanged,
    Snapshot,
    StepState,
    TaskGaveUp,
    TaskListChanged,
    TasksChanged,
    TaskSpec,
    TaskStarted,
    TaskState,
    ToolCallFinished,
    ToolCallStarted,
    TurnFinished,
    TurnStarted,
    UpdateSettings,
    Usage,
    UsageChanged,
    UsageLimit,
    VerificationChanged,
    VerificationFinished,
    VerificationResult,
    VerificationSkipped,
    VerificationStarted,
    WorkspaceEntry,
    command_adapter,
    decode_command,
    decode_event,
    event_adapter,
    with_state,
)
from orbit.protocol.commands import (
    LARGEST_REPORT_ID,
    ApproveScenarios,
    DeleteReport,
    ShowReport,
)


def test_event_json_round_trip() -> None:
    event = ToolCallStarted(turn_id="t1", call_id="c1", name="read", arguments={"path": "x"})
    assert event_adapter.validate_json(event.model_dump_json()) == event


def test_command_dispatches_on_type() -> None:
    command = command_adapter.validate_json(
        '{"type": "send_message", "agent": "planner", "text": "hi"}'
    )
    assert command == SendMessage(agent=PLANNER, text="hi")


def test_rejects_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        command_adapter.validate_python(
            {"type": "send_message", "agent": "planner", "text": "hi", "extra": 1}
        )


def test_rejects_empty_prompt() -> None:
    with pytest.raises(ValidationError):
        SendMessage(agent=PLANNER, text="")


def test_rejects_a_blank_prompt_without_attachments() -> None:
    with pytest.raises(ValidationError):
        SendMessage(agent=PLANNER, text="  ")


def test_a_message_with_attachments_may_have_no_text() -> None:
    attachment = Attachment(name="notes.md", media_type="text/markdown", content="aGk=")

    message = SendMessage(agent=PLANNER, text="", attachments=(attachment,))

    assert message.attachments == (attachment,)


def test_a_message_without_attachments_leaves_them_off_the_wire() -> None:
    message = SendMessage(agent=PLANNER, text="hi")

    assert message.attachments == ()
    assert command_adapter.validate_json(message.model_dump_json()) == message


def test_rejects_an_attachment_with_no_name() -> None:
    with pytest.raises(ValidationError):
        Attachment(name="", media_type="text/plain", content="")


def test_rejects_an_attached_file_of_negative_size() -> None:
    with pytest.raises(ValidationError):
        AttachedFile(name="notes.md", media_type="text/markdown", size=-1)


def test_message_sent_carries_no_attachments_unless_given() -> None:
    assert MessageSent(command_id="c1", agent=PLANNER, text="hi").attachments == ()


def test_messages_without_attachments_leave_the_field_out_of_their_dump() -> None:
    assert "attachments" not in SendMessage(agent=PLANNER, text="hi").model_dump()
    assert "attachments" not in MessageSent(command_id="c1", agent=PLANNER, text="hi").model_dump()


def test_an_approval_not_standing_leaves_the_field_out_of_its_dump() -> None:
    approval = ApproveScenarios(scenario_ids=(1,))

    assert "standing" not in approval.model_dump()
    assert "standing" not in approval.model_dump_json()


def test_a_standing_approval_dumps_the_field() -> None:
    assert ApproveScenarios(scenario_ids=(1,), standing=True).model_dump()["standing"] is True


def test_a_finding_of_no_kind_leaves_the_field_out_of_its_dump() -> None:
    assert "kind" not in FindingState(id="F1", title="Off by one", lens="bugs").model_dump_json()


def test_a_finding_of_a_kind_dumps_it_and_reads_back_as_it_was() -> None:
    finding = FindingState(id="F1", title="Off by one", lens="bugs", kind=MISSED_USER_KIND)
    assert finding.model_dump()["kind"] == "missed_user"
    assert FindingState.model_validate_json(finding.model_dump_json()) == finding


def test_an_auto_end_without_a_reason_leaves_the_field_out_of_its_dump() -> None:
    ended = AutoEnded(outcome=AUTO_DONE, phases=2, summary="x")

    assert "reason" not in ended.model_dump()
    assert "reason" not in ended.model_dump_json()


def test_an_auto_end_with_a_reason_dumps_it_and_reads_back_as_it_was() -> None:
    ended = AutoEnded(outcome=AUTO_PLANNER_FAILED, phases=1, summary="", reason="turn errored")

    assert ended.model_dump()["reason"] == "turn errored"
    assert event_adapter.validate_json(ended.model_dump_json()) == ended


def test_message_sent_dumps_its_attached_files() -> None:
    attached = AttachedFile(name="notes.md", media_type="text/markdown", size=2)
    event = MessageSent(command_id="c1", agent=PLANNER, text="", attachments=(attached,))

    assert event.model_dump()["attachments"] == (
        {"name": "notes.md", "media_type": "text/markdown", "size": 2},
    )


def test_rejects_message_to_no_agent() -> None:
    with pytest.raises(ValidationError):
        SendMessage(agent="", text="hi")


def test_settings_default_to_claude_default_model_and_restricted_tools() -> None:
    assert Settings() == Settings(model=None, tool_access="restricted", effort=None)


@pytest.mark.parametrize("effort", ["low", "medium", "high", "xhigh", "max"])
def test_settings_take_each_effort(effort: Effort) -> None:
    assert Settings(effort=effort).effort == effort


@pytest.mark.parametrize("effort", ["ultracode", "extreme"])
def test_rejects_unknown_effort(effort: str) -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate({"effort": effort})


def test_settings_without_effort_from_the_wire_have_none() -> None:
    settings = Settings.model_validate({"model": "opus"}, context={"wire": True})
    assert settings.effort is None


def test_update_settings_round_trip() -> None:
    command = UpdateSettings(settings=Settings(model="opus", tool_access="full", effort="max"))
    assert command_adapter.validate_json(command.model_dump_json()) == command


def test_settings_changed_round_trip() -> None:
    event = SettingsChanged(settings=Settings(tool_access="off"), model_choices=("opus", "sonnet"))
    assert event_adapter.validate_json(event.model_dump_json()) == event


def test_settings_are_the_planners_unless_they_name_a_role() -> None:
    assert UpdateSettings(settings=Settings()).role == PLANNER
    assert SettingsChanged(settings=Settings()).role == PLANNER
    named = UpdateSettings(role="architect", settings=Settings())
    assert command_adapter.validate_json(named.model_dump_json()) == named


def test_settings_from_an_older_peer_without_a_role_are_the_planners() -> None:
    wire = {"type": "settings_changed", "settings": {"model": "opus"}}
    event = event_adapter.validate_python(wire, context={"wire": True})
    assert isinstance(event, SettingsChanged) and event.role == PLANNER


def test_a_catalog_from_an_older_peer_has_no_role_or_mapped_skills() -> None:
    agent = {"name": "coder", "label": "Coder", "conversational": False}
    workspace = {"id": "w1", "label": "auth", "sessions": [], "agents": [agent]}
    wire = {
        "type": "catalog",
        "workspaces": [workspace],
        "agents": [agent],
        "triggers": [],
        "lanes": [],
    }
    catalog = event_adapter.validate_python(wire, context={"wire": True})
    assert isinstance(catalog, Catalog)
    [entry] = catalog.workspaces
    assert (entry.mapped_skills, entry.agents[0].skills, catalog.agents[0].skills) == ((), (), ())


def test_rejects_settings_for_no_role() -> None:
    with pytest.raises(ValidationError):
        UpdateSettings(role="", settings=Settings())


def test_rejects_unknown_tool_access() -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate({"tool_access": "sometimes"})


def test_task_commands_round_trip() -> None:
    task = TaskSpec(prompt="fix the bug", settings=Settings(model="opus", tool_access="full"))
    for command in (AddTask(task=task), EditTask(task_id="1", task=task), RunTasks()):
        assert command_adapter.validate_json(command.model_dump_json()) == command
    assert TaskSpec(prompt="write docs").settings == Settings()


def test_session_commands_and_events_round_trip() -> None:
    attach = Attach(workspace="w1", session="s1")
    for command in (attach, ActivateSession(session="s1"), NewSession(name="auth")):
        assert command_adapter.validate_json(command.model_dump_json()) == command
    summary = SessionSummary(id="s1", name="auth", counts={"pending": 2}, current=True)
    entry = WorkspaceEntry(id="w1", label="auth", path="/src/auth", sessions=(summary,))
    listed = Catalog(workspaces=(entry,), agents=(), triggers=(), lanes=())
    assert event_adapter.validate_json(listed.model_dump_json()) == listed


def test_reset_conversation_command_and_event_round_trip() -> None:
    command = ResetConversation(agent=PLANNER)
    event = ConversationReset(agent=PLANNER)
    assert command_adapter.validate_json(command.model_dump_json()) == command
    assert event_adapter.validate_json(event.model_dump_json()) == event


def test_reset_conversation_needs_an_agent() -> None:
    with pytest.raises(ValidationError):
        ResetConversation(agent="")


def test_history_asks_for_200_events_unless_given() -> None:
    assert History(session="s1", before_seq=10).limit == 200


def test_an_older_peers_history_without_a_role_asks_for_every_roles_events() -> None:
    text = '{"command_id": "c1", "payload": {"type": "history", "session": "s1", "before_seq": 10}}'
    command = decode_command(text).payload
    assert isinstance(command, History) and command.role is None


@pytest.mark.parametrize("limit", [1, 500])
def test_history_asks_for_1_to_500_events(limit: int) -> None:
    assert History(session="s1", before_seq=10, limit=limit).limit == limit


@pytest.mark.parametrize("limit", [0, 501])
def test_history_asking_for_fewer_than_1_or_more_than_500_events_is_invalid(limit: int) -> None:
    with pytest.raises(ValidationError):
        History(session="s1", before_seq=10, limit=limit)


def test_rejects_empty_task_prompt() -> None:
    with pytest.raises(ValidationError):
        TaskSpec(prompt="")


def test_task_state_starts_pending() -> None:
    assert TaskState(id="1", task=TaskSpec(prompt="x")).status == "pending"
    assert TaskState(id="1", task=TaskSpec(prompt="x")).fixes is None
    assert StepState(name="Unit tests").status == "pending"


def test_state_and_log_events_round_trip() -> None:
    events = (
        BusyChanged(busy=True),
        TasksChanged(
            tasks=(
                TaskState(id="1", task=TaskSpec(prompt="one"), status="unverified"),
                TaskState(id="2", task=TaskSpec(prompt="fix it"), fixes="1"),
                TaskState(id="3", task=TaskSpec(prompt="three"), status="verifying"),
            )
        ),
        TaskListChanged(
            changed=(TaskState(id="4", task=TaskSpec(prompt="four")),),
            removed=("2",),
            order=("1", "3", "4"),
        ),
        VerificationStarted(task_id="3", step=0),
        VerificationSkipped(task_id="2", reason="no_changes"),
        VerificationChanged(steps=(StepState(name="Lint", status="skipped"),)),
        VerificationChanged(steps=(StepState(name="Types", status="reused"),)),
        TaskStarted(task_id="2"),
        VerificationChanged(steps=(StepState(name="Unit tests", status="failed"),)),
        VerificationFinished(task_id="1", step=0, result="failed"),
        VerificationFinished(task_id="1", step=1, result="reused"),
    )
    for event in events:
        assert event_adapter.validate_json(event.model_dump_json()) == event


@pytest.mark.parametrize(
    ("older", "result"),
    [
        ('"passed": true', "passed"),
        ('"passed": false', "failed"),
        ('"passed": true, "run": "fresh"', "passed"),
        ('"passed": false, "run": "fresh"', "failed"),
        ('"passed": true, "run": "reused"', "reused"),
    ],
)
def test_an_older_verification_finish_reads_as_the_result_it_meant(
    older: str, result: VerificationResult
) -> None:
    old = f'{{"type": "verification_finished", "task_id": "1", "step": 0, {older}}}'
    expected = VerificationFinished(task_id="1", step=0, result=result)
    assert event_adapter.validate_json(old) == expected
    assert decode_event(f'{{"seq": 1, "payload": {old}}}') == EventEnvelope(seq=1, payload=expected)


def test_a_verification_finish_without_a_result_or_a_pass_is_refused() -> None:
    with pytest.raises(ValidationError):
        event_adapter.validate_json('{"type": "verification_finished", "task_id": "1", "step": 0}')
    with pytest.raises(ValidationError):
        event_adapter.validate_json(
            '{"type": "verification_finished", "task_id": "1", "step": 0, "passed": "yes"}'
        )


def test_rejects_unknown_task_status() -> None:
    with pytest.raises(ValidationError):
        TaskState.model_validate({"id": "1", "task": {"prompt": "x"}, "status": "sleeping"})


def test_task_spec_defaults_to_coder_role() -> None:
    assert TaskSpec(prompt="x").role == "coder"
    task = TaskSpec(prompt="review it", role="reviewer")
    assert command_adapter.validate_json(AddTask(task=task).model_dump_json()) == AddTask(task=task)


def test_a_task_spec_names_no_skills_unless_given_and_round_trips_with_them() -> None:
    assert TaskSpec(prompt="x").skills == ()
    task = TaskSpec(prompt="add a flag", skills=("python", "application"))
    assert command_adapter.validate_json(AddTask(task=task).model_dump_json()) == AddTask(task=task)


def test_a_task_spec_from_an_older_peer_without_skills_names_none() -> None:
    task = TaskSpec.model_validate({"prompt": "x", "role": "coder"}, context={"wire": True})
    assert task.skills == ()


def test_rejects_empty_role() -> None:
    with pytest.raises(ValidationError):
        TaskSpec(prompt="x", role="")


def test_task_state_defaults_to_manual_origin_and_no_attempts() -> None:
    state = TaskState(id="1", task=TaskSpec(prompt="x"))
    assert (state.origin, state.attempt, state.max_attempts) == ("manual", 0, 0)


def test_task_origin_is_any_name() -> None:
    state = TaskState.model_validate({"id": "1", "task": {"prompt": "x"}, "origin": "magic"})
    assert state.origin == "magic"


def test_task_state_with_origin_attempts_and_gave_up_round_trips() -> None:
    state = TaskState(
        id="4",
        task=TaskSpec(prompt="tidy"),
        status="gave_up",
        origin="review",
        attempt=2,
        max_attempts=5,
    )
    event = TasksChanged(tasks=(state,))
    assert event_adapter.validate_json(event.model_dump_json()) == event


def test_agent_events_round_trip() -> None:
    events = (
        AgentStarted(agent_id="agent-1", role="coder", task_id="1"),
        AgentRequest(
            agent_id="agent-1", request_id="r1", tool="complete_task", arguments={"summary": "done"}
        ),
        AgentReply(agent_id="agent-1", request_id="r1", text="Checks failed", is_error=True),
        ProgressNoted(agent_id="agent-1", task_id="1", note="tests written"),
        TaskGaveUp(agent_id="agent-1", task_id="1", reason="needs a decision"),
        AgentExited(agent_id="agent-1", reason="crashed"),
    )
    for event in events:
        assert event_adapter.validate_json(event.model_dump_json()) == event


def test_rejects_unknown_agent_exit_reason() -> None:
    with pytest.raises(ValidationError):
        AgentExited.model_validate({"agent_id": "a", "reason": "vanished"})


def test_turn_events_name_their_agent_when_one_runs_them() -> None:
    assert TurnStarted(turn_id="t").agent_id is None
    events = (
        TurnStarted(turn_id="t", agent_id="agent-1"),
        AssistantMessage(turn_id="t", text="hi", agent_id="agent-1"),
        ToolCallStarted(turn_id="t", call_id="c", name="Read", arguments={}, agent_id="agent-1"),
        ToolCallFinished(turn_id="t", call_id="c", output="", agent_id="agent-1"),
        TurnFinished(turn_id="t", reason="completed", agent_id="agent-1"),
        ErrorOccurred(turn_id="t", code=INTERNAL, message="boom", agent_id="agent-1"),
    )
    for event in events:
        assert event_adapter.validate_json(event.model_dump_json()) == event


def test_task_state_carries_its_review_batch_and_round() -> None:
    state = TaskState(id="1", task=TaskSpec(prompt="x"), origin="review", batch="b", round=2)
    event = TasksChanged(tasks=(state,))
    assert event_adapter.validate_json(event.model_dump_json()) == event
    assert TaskState(id="1", task=TaskSpec(prompt="x")).round == 0


def test_fire_trigger_round_trips_with_input_defaulting_to_empty() -> None:
    for command in (
        FireTrigger(trigger=SUPER_REVIEW),
        FireTrigger(trigger="mine", input={"x": "1"}),
    ):
        assert command_adapter.validate_json(command.model_dump_json()) == command
    parsed = command_adapter.validate_json('{"type": "fire_trigger", "trigger": "t"}')
    assert parsed == FireTrigger(trigger="t", input={})
    assert SUPER_REVIEW == "super-review"


def test_task_origins_keep_the_names_saved_sessions_use() -> None:
    assert (MANUAL_ORIGIN, PLANNER_ORIGIN, REVIEW_ORIGIN) == ("manual", "planner", "review")
    assert TaskState(id="1", task=TaskSpec(prompt="p")).origin == MANUAL_ORIGIN


def test_the_reviews_origins_are_their_triggers_names() -> None:
    assert (REVIEW_ORIGIN, SUPER_REVIEW) == ("review", "super-review")


def test_fire_trigger_needs_a_trigger_name() -> None:
    with pytest.raises(ValidationError):
        FireTrigger(trigger="")


def test_planning_and_draft_messages_round_trip() -> None:
    for command in (
        AcceptTask(task_id="3"),
        RemoveTask(task_id="3"),
        SendMessage(agent=PLANNER, text="plan"),
        CancelTurn(lane="planner"),
    ):
        assert command_adapter.validate_json(command.model_dump_json()) == command
    event = BusyChanged(busy=True, lane="planner")
    assert event_adapter.validate_json(event.model_dump_json()) == event
    assert BusyChanged(busy=True).lane == "work"
    assert CancelTurn().lane == "work"
    with pytest.raises(ValidationError):
        SendMessage(agent=PLANNER, text="hi", to="conversation")  # type: ignore[call-arg]
    draft = TaskState(id="1", task=TaskSpec(prompt="x"), status="draft", origin="planner")
    assert TaskState.model_validate(draft.model_dump()) == draft


def test_agent_cancelling_and_review_status_round_trip() -> None:
    command = CancelAgent(agent_id="agent-2")
    assert command_adapter.validate_json(command.model_dump_json()) == command
    event = ReviewStatus(paused=True, open_batches=2)
    assert event_adapter.validate_json(event.model_dump_json()) == event


def test_a_titled_verification_change_round_trips() -> None:
    event = VerificationChanged(steps=(StepState(name="Lint"),), title="Startup check")
    assert event_adapter.validate_json(event.model_dump_json()) == event
    assert VerificationChanged(steps=()).title == ""


def test_usage_adds_up_and_counts_every_kind_of_token() -> None:
    first = Usage(input_tokens=1, output_tokens=2, cost_usd=0.5, turns=1, duration_ms=10)
    second = Usage(cache_creation_input_tokens=3, cache_read_input_tokens=4, cost_usd=0.25)
    total = first + second
    assert total == Usage(
        input_tokens=1,
        output_tokens=2,
        cache_creation_input_tokens=3,
        cache_read_input_tokens=4,
        cost_usd=0.75,
        turns=1,
        duration_ms=10,
    )
    assert total.tokens == 10
    assert total.read_tokens == 8
    assert Usage().tokens == 0


def test_usage_adds_credits_apart_from_dollars() -> None:
    assert Usage(cost_usd=1.2) + Usage(credits=0.62) == Usage(cost_usd=1.2, credits=0.62)
    assert Usage().credits == 0
    with pytest.raises(ValidationError):
        Usage(credits=-0.5)


def test_turns_and_tasks_carry_usage_when_known() -> None:
    assert TurnFinished(turn_id="t", reason="completed").usage is None
    assert TaskState(id="1", task=TaskSpec(prompt="x")).usage == Usage()
    usage = Usage(input_tokens=5, cost_usd=0.1)
    event = TurnFinished(turn_id="t", reason="completed", usage=usage)
    assert event_adapter.validate_json(event.model_dump_json()) == event
    with pytest.raises(ValidationError):
        Usage(input_tokens=-1)


def test_usage_changed_round_trips_with_its_times() -> None:
    resets = datetime(2026, 10, 16, 15, 40, tzinfo=UTC)
    event = UsageChanged(
        limits=(UsageLimit(label="Session", percent=52.0, resets_at=resets),),
        status="rate_limited",
        retry_at=datetime(2026, 10, 16, 12, 5, tzinfo=UTC),
    )
    assert event_adapter.validate_json(event.model_dump_json()) == event
    assert UsageChanged() == UsageChanged(limits=(), status="ok", detail="", retry_at=None)
    with pytest.raises(ValidationError):
        UsageLimit(label="Week", percent=101)


def test_usage_changed_names_its_runtime_and_without_one_is_claudes() -> None:
    event = UsageChanged(runtime="kiro")
    assert event_adapter.validate_json(event.model_dump_json()) == event
    assert event_adapter.validate_json('{"type": "usage_changed"}') == UsageChanged(
        runtime="claude"
    )


def test_a_message_naming_no_runtime_means_the_default_one() -> None:
    entry = AgentEntry(name="coder", label="coder", conversational=False)
    assert (UsageChanged().runtime, entry.runtime) == (DEFAULT_RUNTIME, DEFAULT_RUNTIME)
    assert DEFAULT_RUNTIME == "claude"


def test_usage_limit_rejects_a_naive_reset_time() -> None:
    with pytest.raises(ValidationError):
        UsageLimit(label="Week", percent=1, resets_at=datetime(2026, 10, 16))


def test_usage_changed_rejects_a_naive_retry_time() -> None:
    with pytest.raises(ValidationError):
        UsageChanged(status="rate_limited", retry_at=datetime(2026, 10, 16))


def test_usage_changed_json_rejects_a_zoneless_time() -> None:
    payload = '{"type": "usage_changed", "retry_at": "2026-10-16T15:40:00"}'
    with pytest.raises(ValidationError):
        event_adapter.validate_json(payload)


def test_an_error_needs_a_code() -> None:
    with pytest.raises(ValidationError):
        ErrorOccurred.model_validate({"message": "boom"})


def test_a_snapshot_round_trips_with_its_running_agents_and_their_open_requests() -> None:
    request = OpenRequest(request_id="r1", tool="get_task")
    agent = RunningAgent(agent_id="agent-1", role=CODER, task_id="1", open_requests=(request,))
    snapshot = Snapshot(
        session=SessionSummary(id="s1", name="auth", current=True),
        settings=Settings(model="opus"),
        model_choices=("opus",),
        busy={WORK_LANE: True, PLANNER_LANE: False},
        tasks=(TaskState(id="1", task=TaskSpec(prompt="Add a flag."), status="running"),),
        steps=(StepState(name="Unit tests"),),
        steps_title="Startup check",
        review=ReviewStatus(paused=False, open_batches=1),
        agents=(agent,),
    )

    assert event_adapter.validate_json(snapshot.model_dump_json()) == snapshot


def test_a_state_change_sets_its_session_active_running_viewed_and_doing() -> None:
    summary = SessionSummary(id="s1", name="auth", current=True, active=True)
    doing = (Activity(kind="task_run", task_id="t1"),)
    changed = SessionStateChanged(
        session="s1", active=False, state="running", viewers=2, activity=doing
    )

    updated = with_state(summary, changed)

    update = {"active": False, "state": "running", "viewers": 2, "activity": doing}
    assert updated == summary.model_copy(update=update)


def test_a_state_change_sets_its_sessions_pause_and_clears_it() -> None:
    summary = SessionSummary(id="s1", name="auth", active=True)
    until = datetime(2026, 10, 23, 14, 20, tzinfo=UTC)
    paused = SessionStateChanged(
        session="s1",
        active=True,
        state="idle",
        viewers=1,
        paused_until=until,
        paused_for=PAUSED_FOR_API_UNAVAILABLE,
        paused_runtime="claude",
    )
    cleared_pause = {"paused_until": None, "paused_for": None, "paused_runtime": None}
    resumed = paused.model_copy(update=cleared_pause)

    shown = with_state(summary, paused)
    cleared = with_state(shown, resumed)

    assert (shown.paused_until, shown.paused_for, shown.paused_runtime) == (
        until,
        "api_unavailable",
        "claude",
    )
    assert (cleared.paused_until, cleared.paused_for, cleared.paused_runtime) == (None, None, None)


def test_a_state_change_leaves_other_sessions_alone() -> None:
    summary = SessionSummary(id="s1", name="auth", active=True)
    changed = SessionStateChanged(session="s2", active=False, state="running", viewers=2)

    assert with_state(summary, changed) == summary


@pytest.mark.parametrize("command", [ShowReport, DeleteReport])
def test_report_ids_are_bounded_by_sqlites_integers(
    command: type[ShowReport] | type[DeleteReport],
) -> None:
    assert command(id=LARGEST_REPORT_ID).id == LARGEST_REPORT_ID
    with pytest.raises(ValidationError):
        command(id=LARGEST_REPORT_ID + 1)


def test_a_depth_change_from_an_older_peer_without_a_default_gives_the_planners_default() -> None:
    changed = PlannerDepthChanged.model_validate(
        {"type": "planner_depth_changed", "in_effect": "product"}, context={"wire": True}
    )

    assert changed.default == DEFAULT_PLANNER_DEPTH


def test_a_snapshot_without_depth_fields_reports_the_planners_default_depth() -> None:
    snapshot = Snapshot(
        session=SessionSummary(id="s1", name="auth"),
        settings=Settings(),
        model_choices=(),
        busy={WORK_LANE: False, PLANNER_LANE: False},
        tasks=(),
        steps=(),
        review=None,
        agents=(),
    )

    assert (
        snapshot.planner_depth,
        snapshot.planner_depth_in_effect,
        snapshot.planner_depth_default,
    ) == (None, DEFAULT_PLANNER_DEPTH, DEFAULT_PLANNER_DEPTH)


def test_unsettled_statuses_are_pending_running_and_verifying() -> None:
    assert frozenset({"running", "verifying", "pending"}) == UNSETTLED_STATUSES
