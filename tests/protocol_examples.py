from datetime import UTC, datetime

from orbit.protocol import (
    COMMAND_WORK,
    CONTROL_PLANE_STREAM,
    FILED_OUTCOME,
    PAUSED_FOR_API_UNAVAILABLE,
    PAUSED_FOR_USAGE_LIMIT,
    PLANNER,
    PLANNER_LANE,
    PROVEN_PROOF,
    PROVER,
    REVIEW_ORIGIN,
    SCENARIO_ORIGIN,
    SCENARIO_WRITER,
    TEST_PROOF,
    UNPROVEN_PROOF,
    AcceptTask,
    ActivateSession,
    Activity,
    AddTask,
    AddWorkspace,
    AgentContainer,
    AgentEntry,
    AgentExited,
    AgentRef,
    AgentReply,
    AgentRequest,
    AgentsChanged,
    AgentStarted,
    AnswerScenario,
    ApprovalDecided,
    ApprovalRequested,
    ApproveScenarios,
    AssistantMessage,
    Attach,
    AttachedFile,
    Attachment,
    AutoEnded,
    BatchChanged,
    BatchDeleted,
    BatchFinished,
    BuildHabitat,
    BusyChanged,
    CancelAgent,
    CancelTurn,
    Catalog,
    Command,
    CommandAccepted,
    CommandEnvelope,
    CommandRefused,
    ConfirmHabitat,
    ConsultationAnswered,
    ConsultationAsked,
    ContractChanged,
    ContractService,
    ContractStep,
    ConversationReset,
    DecideApproval,
    DecideToolCall,
    DeleteBatch,
    DeleteReport,
    DeleteSession,
    DirectoryEntry,
    DirectoryListing,
    EditContract,
    EditTask,
    ErrorOccurred,
    Event,
    EventEnvelope,
    FindingProofState,
    FindingShown,
    FindingState,
    FireTrigger,
    HabitatAwaiting,
    HabitatChanged,
    HabitatProgress,
    HabitatStep,
    Hello,
    HiddenTest,
    History,
    HistoryPage,
    ListDirectory,
    ListReports,
    LogGap,
    MemoryUse,
    MergeHold,
    MessageSent,
    NewSession,
    Notice,
    OpenRequest,
    OwnershipDeclined,
    OwnershipOffered,
    OwnershipTaken,
    PairChanged,
    PeerMessageSent,
    PlannerDepthChanged,
    ProgressNoted,
    ProvedFinding,
    ReadMemoryUse,
    ReasoningMessage,
    ReleaseHold,
    RemoveTask,
    RemoveWorkspace,
    RenameSession,
    ReportShown,
    ReportsListed,
    ReportSummary,
    ResetConversation,
    ResumeBatch,
    ResumeStorage,
    RetireScenarios,
    ReviewStatus,
    RoleMemoryUse,
    RunningAgent,
    RunTasks,
    ScenarioChanged,
    ScenarioShown,
    ScenarioStepState,
    ScenarioVerdictState,
    SendMessage,
    SessionRef,
    SessionStateChanged,
    SessionSummary,
    SetPlannerDepth,
    Settings,
    SettingsChanged,
    ShowFinding,
    ShowReport,
    ShowScenario,
    ShowTask,
    Snapshot,
    StartBatch,
    StepState,
    StopBatch,
    TakeOwnership,
    TaskChanged,
    TaskGaveUp,
    TaskListChanged,
    TaskMerged,
    TasksChanged,
    TaskShown,
    TaskSpec,
    TaskStarted,
    TaskState,
    ToolCallDecided,
    ToolCallFinished,
    ToolCallHeld,
    ToolCallStarted,
    TriggerEntry,
    TurnFinished,
    TurnStarted,
    UnrecordedRunsState,
    UpdateSettings,
    Usage,
    UsageChanged,
    UsageLimit,
    UsageTotal,
    UsageTotals,
    VerificationChanged,
    VerificationFinished,
    VerificationSkipped,
    VerificationStarted,
    Watch,
    Welcome,
    WorkspaceCloning,
    WorkspaceEntry,
    WorkspaceUsage,
)
from orbit.protocol.batches import (
    BatchSpec,
    BatchSummary,
    HandoffCounts,
    RepoProgress,
    StageSpec,
)

WHEN = datetime(2026, 10, 18, 9, 30, tzinfo=UTC)
BATCH_SPEC = BatchSpec(
    name="bug-sweep",
    repos=("/code/one", "https://github.com/o/two.git"),
    parallel=2,
    hub="/code/findings",
    stages=(
        StageSpec(
            title="Analyse",
            goal="Survey the repository.",
            done="A bundle describes it.",
            handoff="Add {repo}: {summary}",
        ),
    ),
)
BATCH = BatchSummary(
    name="bug-sweep",
    spec=BATCH_SPEC,
    state="running",
    repos=(
        RepoProgress(
            repo="/code/one", workspace_id="w1", stage=0, state="running", reason="", phase=2
        ),
        RepoProgress(
            repo="https://github.com/o/two.git",
            workspace_id=None,
            stage=0,
            state="failed",
            reason="in batch nightly",
            phase=0,
            added=True,
        ),
    ),
    handoffs=HandoffCounts(queued=1, landed=3, failed=1),
    handoff_queue=("Add /code/one: Surveyed it.",),
    handoff_tasks=("t7",),
)
SETTINGS = Settings(model="opus", tool_access="full", effort="high")
CONTAINER = AgentContainer(container_id="0123456789abcdef", digest="sha256:5a1ce")
SPEC = TaskSpec(
    prompt="Fix the bug", settings=SETTINGS, role="reviewer", skills=("python", "application")
)
USAGE = Usage(
    input_tokens=10,
    output_tokens=20,
    cache_creation_input_tokens=30,
    cache_read_input_tokens=40,
    cost_usd=0.25,
    credits=0.5,
    turns=2,
    duration_ms=1500,
)
TASK = TaskState(
    id="t1",
    task=SPEC,
    status="unverified",
    fixes="t0",
    origin=REVIEW_ORIGIN,
    attempt=1,
    max_attempts=3,
    batch="b1",
    round=2,
    usage=USAGE,
    reason="Unit tests failed",
    reason_detail="1 failed",
    proposed_by="planner",
    edited=True,
)
REVIEWED_TASK = TaskState(
    id="t2",
    task=SPEC,
    status="completed",
    reviewed=("t1",),
    findings=(
        FindingState(
            id="f1",
            title="Fix the crash",
            lens="bugs-reviewer",
            blocking=True,
            outcome=FILED_OUTCOME,
            task="t3",
            reason="Out of scope",
            proof=PROVEN_PROOF,
            proof_kind=TEST_PROOF,
        ),
        FindingState(
            id="f2",
            title="Retry forever",
            lens="bugs-reviewer",
            proof=UNPROVEN_PROOF,
            proof_reason="The case can't happen.",
        ),
    ),
    commit="1a2b3c4d",
    started_at=WHEN,
    ended_at=WHEN,
    verify_started_at=WHEN,
    verify_ended_at=WHEN,
)
SCENARIO_TASK = TaskState(
    id="t4",
    task=TaskSpec(prompt="Write the hidden scenarios of phase 2", role=SCENARIO_WRITER),
    origin=SCENARIO_ORIGIN,
    scenarios=(3, 5),
)
PROVER_TASK = TaskState(
    id="t5",
    task=TaskSpec(prompt="Prove finding f1 of the review of commit 1a2b3c4", role=PROVER),
    origin="prove",
    queued_as="review",
    proves=ProvedFinding(task="t2", finding="f1"),
)
SUMMARY = SessionSummary(
    id="s1",
    name="Morning",
    last_active=WHEN,
    counts={"completed": 2, "error": 1},
    usage=USAGE,
    current=True,
    locked=True,
    unreadable="corrupt",
    active=True,
    state="running",
    viewers=2,
    activity=(Activity(kind="task_run", task_id="t1"), Activity(kind="planner")),
    paused_until=WHEN,
    paused_for=PAUSED_FOR_USAGE_LIMIT,
    paused_runtime="claude",
)
STEP = StepState(name="Unit tests", status="failed")
REVIEW = ReviewStatus(paused=True, open_batches=2)
HOLD = MergeHold(set="stress", commit="1a2b3c4d", reason="Stress tests failed")
FINDING_HOLD = MergeHold(
    set="bugs-reviewer", commit="5e6f7a8b", reason="blocking finding", finding="Fix the crash"
)


def command(payload: Command) -> CommandEnvelope:
    return CommandEnvelope(
        workspace="w1",
        traceparent="00-trace-span-01",
        tracestate="k=v",
        command_id="c1",
        session="s1",
        payload=payload,
    )


def event(payload: Event) -> EventEnvelope:
    return EventEnvelope(
        workspace="w1",
        traceparent="00-trace-span-01",
        tracestate="k=v",
        seq=7,
        session="s1",
        payload=payload,
    )


REPORT_TIME = datetime(2026, 10, 25, 12, 0, tzinfo=UTC)

PAIR = PairChanged(
    pair_id="p1",
    state="working",
    provider_task="t1",
    provider_workspace="w1",
    consumer_task="t7",
    consumer_workspace="w2",
    contract_version=2,
    messages_used=3,
    revisions_used=1,
)

SCENARIO = ScenarioChanged(
    scenario_id=1,
    title="A late login is refused",
    sentence="Given an expired token, when a user logs in, then the login is refused.",
    author="scenario-writer",
    approval="approved",
    status="failing",
    needs=("3", "4"),
    written=True,
    unrecorded=UnrecordedRunsState(count=2, since=WHEN, reason="killed"),
    blocked_by="4",
    without="someone types 10,000 hours and one test runs for over a year",
    adds="a limit of one week",
    verdict=ScenarioVerdictState(kind="code", words="An expired token's login is let in."),
    stopped="Orbit stopped fixing it after 3 fixes.",
    fix_attempts=3,
    fix_limit=3,
    write_attempts=1,
    write_limit=3,
    approved_by="standing",
)

HABITAT = HabitatChanged(
    workspace_id="w1",
    state="broken",
    source="configured",
    dockerfile_path="docker/dev.Dockerfile",
    target="dev",
    digest="sha256:slice",
    proven_at=WHEN,
    failure="The checks failed in the habitat.",
)

COMMANDS: tuple[CommandEnvelope, ...] = (
    command(Hello(client="tui", protocol_version=3, since=4)),
    command(SendMessage(agent=PLANNER, text="hello")),
    command(
        SendMessage(
            agent=PLANNER,
            text="",
            attachments=(Attachment(name="notes.md", media_type="text/markdown", content="aGk="),),
        )
    ),
    command(CancelTurn(lane=PLANNER_LANE)),
    command(UpdateSettings(settings=SETTINGS)),
    command(UpdateSettings(role="architect", settings=SETTINGS)),
    command(SetPlannerDepth(depth="product")),
    command(SetPlannerDepth(depth="auto")),
    command(SetPlannerDepth(depth="autonomous")),
    command(SetPlannerDepth(depth=None)),
    command(AddTask(task=SPEC)),
    command(EditTask(task_id="t1", task=SPEC)),
    command(RunTasks()),
    command(ReleaseHold()),
    command(FireTrigger(trigger="super-review", input={"focus": "tests"})),
    command(AcceptTask(task_id="t1")),
    command(ApproveScenarios(scenario_ids=(1, 2))),
    command(ApproveScenarios(scenario_ids=(4,), standing=True)),
    command(RetireScenarios(scenario_ids=(3,))),
    command(AnswerScenario(scenario_id=1, answer="Count the retries per upload.")),
    command(ShowScenario(scenario_id=1)),
    command(ShowScenario(scenario_id=1, test=True)),
    command(ShowFinding(task_id="t2", finding="F1")),
    command(RemoveTask(task_id="t1")),
    command(CancelAgent(agent_id="agent-1")),
    command(DecideApproval(consultation=7, decision="allow_hour")),
    command(DecideToolCall(call=3, decision="deny")),
    command(Attach(workspace="w1", session="s1")),
    command(ActivateSession(session="s1")),
    command(NewSession(name="Evening")),
    command(RenameSession(session_id="s1", name="Night")),
    command(DeleteSession(session_id="s1")),
    command(ResetConversation(agent=PLANNER)),
    command(History(session="s1", before_seq=101, limit=50)),
    command(History(session="s1", before_seq=101, role=PLANNER)),
    command(ResumeStorage()),
    command(TakeOwnership(take=True)),
    command(AddWorkspace(path="/src/orbit")),
    command(AddWorkspace(url="git@github.com:o/orbit.git")),
    command(RemoveWorkspace(workspace="w1")),
    command(RemoveWorkspace(workspace="w1", purge=True)),
    command(Watch(streams=(CONTROL_PLANE_STREAM,))),
    command(ListDirectory()),
    command(ListDirectory(path="/home/me/src")),
    command(StartBatch(spec=BATCH_SPEC)),
    command(StopBatch(name="bug-sweep")),
    command(StopBatch(name="bug-sweep", mode="now")),
    command(ResumeBatch(name="bug-sweep")),
    command(DeleteBatch(name="bug-sweep")),
    command(BuildHabitat(workspace_id="w1")),
    command(ConfirmHabitat(workspace_id="w1")),
    command(
        ConfirmHabitat(
            workspace_id="w1",
            verify=(HabitatStep(name="Tests", command=("uv", "run", "pytest")),),
            allowed_hosts=("pypi.org",),
        )
    ),
    command(ReadMemoryUse(workspace_id="w1")),
    command(EditContract(pair_id="p1", text="GET /items returns a list.")),
    command(
        EditContract(
            pair_id="p1",
            text="GET /items returns a list.",
            files={"api/openapi.yaml": "openapi: 3.1.0\n"},
            services=(
                ContractService(
                    workspace="api",
                    command=("uv", "run", "serve"),
                    port=8000,
                    ready="http://localhost:8000/health",
                ),
            ),
            steps=(
                ContractStep(
                    workspace="client",
                    command=("npm", "test"),
                    env={"API_URL": "http://localhost:8000"},
                ),
            ),
        )
    ),
    command(ListReports()),
    command(ShowReport(id=3)),
    command(ShowTask(session="s1", task="3")),
    command(DeleteReport(id=3)),
)

EVENTS: tuple[EventEnvelope, ...] = (
    event(SettingsChanged(settings=SETTINGS, model_choices=("opus", "sonnet"))),
    event(
        SettingsChanged(
            settings=SETTINGS,
            model_choices=("opus", "fast"),
            model_ids={"opus": "opus", "fast": "claude-haiku-5-5"},
        )
    ),
    event(SettingsChanged(role="architect", settings=SETTINGS)),
    event(PlannerDepthChanged(depth="technical", in_effect="technical", default="product")),
    event(PlannerDepthChanged(in_effect="behaviour")),
    event(TurnStarted(turn_id="turn-1", agent_id="agent-1")),
    event(TurnStarted(turn_id="turn-2", agent_id="agent-1", container=CONTAINER)),
    event(AssistantMessage(turn_id="turn-1", agent_id="agent-1", text="Done")),
    event(ReasoningMessage(turn_id="turn-1", agent_id="agent-1", text="Check the tests.")),
    event(
        ToolCallStarted(
            turn_id="turn-1",
            agent_id="agent-1",
            call_id="call-1",
            name="Bash",
            arguments={"command": "ls", "timeout": 5, "flags": ["-a"], "env": None},
        )
    ),
    event(
        ToolCallStarted(
            turn_id="turn-1",
            agent_id="agent-1",
            call_id="call-2",
            name="@orbit/complete_task",
            arguments={"summary": "Fix it"},
            orbit_tool="complete_task",
        )
    ),
    event(
        ToolCallFinished(
            turn_id="turn-1", agent_id="agent-1", call_id="call-1", output="x", is_error=True
        )
    ),
    event(TurnFinished(turn_id="turn-1", agent_id="agent-1", reason="max_steps", usage=USAGE)),
    event(BusyChanged(busy=True, lane=PLANNER_LANE)),
    event(TasksChanged(tasks=(TASK,))),
    event(TaskListChanged(changed=(TASK,), removed=("t0",), order=(TASK.id,))),
    event(TaskChanged(task=TASK)),
    event(TaskChanged(task=REVIEWED_TASK)),
    event(TaskChanged(task=SCENARIO_TASK)),
    event(TaskChanged(task=PROVER_TASK)),
    event(TaskStarted(task_id="t1")),
    event(VerificationChanged(steps=(STEP,), title="Startup check")),
    event(VerificationChanged(steps=(STEP,), title="mutation", output="3 mutants survived")),
    event(VerificationStarted(task_id="t1", step=2)),
    event(VerificationSkipped(task_id="t1", reason="no_changes")),
    event(VerificationFinished(task_id="t1", step=2, result="passed")),
    event(ErrorOccurred(turn_id="turn-1", agent_id="agent-1", code="internal", message="boom")),
    event(ErrorOccurred(code="git_failed", message="Couldn't clone x: denied", url="x")),
    event(AgentStarted(agent_id="agent-1", role="coder", task_id="t1")),
    event(
        AgentRequest(
            agent_id="agent-1", request_id="r1", tool="complete_task", arguments={"summary": "x"}
        )
    ),
    event(AgentReply(agent_id="agent-1", request_id="r1", text="No", is_error=True)),
    event(ProgressNoted(agent_id="agent-1", task_id="t1", note="Reading")),
    event(TaskGaveUp(agent_id="agent-1", task_id="t1", reason="Contradicts itself")),
    event(AgentExited(agent_id="agent-1", reason="crashed")),
    event(TaskMerged(task_id="t1", result="conflict", detail="README.md", commit="abc123")),
    event(Notice(message="Heads up")),
    event(REVIEW),
    event(
        UsageChanged(
            limits=(UsageLimit(label="Week", percent=42.5, resets_at=WHEN),),
            status="rate_limited",
            detail="Too many requests",
            retry_at=WHEN,
            runtime="claude",
        )
    ),
    event(MessageSent(command_id="c1", agent=PLANNER, text="hello")),
    event(
        MessageSent(
            command_id="c2",
            agent=PLANNER,
            text="Plan from these.",
            attachments=(AttachedFile(name="notes.md", media_type="text/markdown", size=2),),
        )
    ),
    event(ConversationReset(agent=PLANNER)),
    event(AutoEnded(outcome="done", phases=2, summary="The flag works.")),
    event(AutoEnded(outcome="planner_failed", phases=1, summary="", reason="Claude Code crashed.")),
    event(
        ConsultationAsked(
            consultation=1, asker=PLANNER, consultant="experimenter", title="Check X", position=2
        )
    ),
    event(
        ConsultationAnswered(
            consultation=1,
            asker=PLANNER,
            consultant="experimenter",
            title="Check X",
            reply="X is 3",
            interrupted="it was cancelled",
        )
    ),
    event(
        ApprovalRequested(
            consultation=7, asker=PLANNER, consultant="experimenter", title="Check X", asked=6
        )
    ),
    event(ApprovalDecided(consultation=7, decision="deny")),
    event(
        ToolCallHeld(
            call=3,
            agent_id="agent-1",
            role="coder",
            server="github",
            tool="github__create_issue",
            arguments={"title": "Flaky test"},
        )
    ),
    event(ToolCallDecided(call=3, decision="expired")),
    event(LogGap(first_seq=1204, last_seq=1210)),
    event(OwnershipOffered()),
    event(OwnershipTaken()),
    event(OwnershipDeclined()),
    event(
        SessionStateChanged(
            session="s1",
            active=True,
            state="running",
            viewers=2,
            activity=(
                Activity(kind="task_run", task_id="t1"),
                Activity(kind="waiting_for_coder", position=2, busy=4),
                Activity(kind="waiting_for_checks", task_id="t1", position=1, busy=2),
                Activity(
                    kind="waiting_for_memory",
                    task_id="t1",
                    free_bytes=1_200_000_000,
                    needed_bytes=2_000_000_000,
                ),
                Activity(
                    kind="waiting_for_memory",
                    task_id="t1",
                    free_bytes=0,
                    needed_bytes=2_000_000_000,
                    work=COMMAND_WORK,
                ),
                Activity(kind="review", task_id="t2"),
                Activity(kind="planner"),
            ),
            paused_until=WHEN,
            paused_for=PAUSED_FOR_API_UNAVAILABLE,
            paused_runtime="claude",
            role_spent={PLANNER: USAGE, "experimenter": USAGE},
            caused_spent={PLANNER: {"experimenter": USAGE}},
            merge_holds=(HOLD, FINDING_HOLD),
            waiting_to_merge=("t3",),
        )
    ),
    event(SessionStateChanged(session="s2", active=False, state="idle", viewers=1)),
    event(HABITAT),
    event(HabitatChanged(workspace_id="w1", state="none", source="repository")),
    event(
        HabitatChanged(
            workspace_id="w1",
            state="proven",
            source="builder",
            awaiting=HabitatAwaiting(
                dockerfile_path="Containerfile",
                target="dev",
                verify=(HabitatStep(name="Tests", command=("uv", "run", "pytest")),),
                allowed_hosts=("pypi.org",),
                notes="Adds uv.",
            ),
        )
    ),
    event(HabitatProgress(workspace_id="w1", phase="build", line="STEP 1/4: FROM debian")),
    event(PAIR),
    event(
        PairChanged(
            pair_id="p1",
            state="draft",
            provider_task="t1",
            provider_workspace="w1",
            consumer_task="t7",
            consumer_workspace="w2",
        )
    ),
    event(ContractChanged(pair_id="p1", version=2, diff="--- contract v1\n+++ contract v2\n")),
    event(
        PeerMessageSent(
            id="m1",
            pair_id="p1",
            from_task="t7",
            from_workspace="w2",
            to_task="t1",
            to_workspace="w1",
            kind="mail",
            text="Does GET /items page?",
        )
    ),
    event(SCENARIO),
    event(
        SCENARIO.model_copy(
            update={"status": "disputed", "question": "Is a token expired at its expiry second?"}
        )
    ),
    event(
        ScenarioShown(
            scenario_id=1,
            interface="POST /login with a token; the reply's status",
            history=(
                ScenarioStepState(at=WHEN, kind="ran", count=2, result="failed"),
                ScenarioStepState(at=WHEN, kind="fix_queued", task_id="5"),
                ScenarioStepState(at=WHEN, kind="proposed", words="planner"),
            ),
        )
    ),
    event(
        ScenarioShown(
            scenario_id=1,
            interface="POST /login with a token; the reply's status",
            test=HiddenTest(
                files={"test_login.py": "def test_late_login(): ...\n"},
                command=("pytest", "test_login.py"),
                last_output="E   AssertionError: 200 != 401",
            ),
        )
    ),
    event(
        FindingShown(
            task_id="t2",
            finding="F1",
            body="parse() crashes on a file without a final newline.",
            note="Proved by a test: pytest spec/bug-regression/test_parse.py.",
            proof=FindingProofState(
                kind=TEST_PROOF,
                files={"spec/bug-regression/test_parse.py": "def test_parse(): ...\n"},
                command=("pytest", "spec/bug-regression/test_parse.py"),
                output="E   assert 2 == 3",
                state="confirmed",
                path="spec/bug-regression/test_parse.py",
            ),
            hidden_variant=True,
        )
    ),
    event(FindingShown(task_id="t2", finding="F2", body="Retries never stop.")),
    event(
        Snapshot(
            session=SUMMARY,
            settings=SETTINGS,
            model_choices=("opus",),
            model_ids={"opus": "opus"},
            busy={"work": True, PLANNER_LANE: False},
            role_settings={PLANNER: SETTINGS, "architect": Settings(effort="max")},
            tasks=(TASK,),
            steps=(STEP,),
            steps_title="mutation",
            steps_output="3 mutants survived",
            review=REVIEW,
            agents=(
                RunningAgent(
                    agent_id="agent-1",
                    role="coder",
                    task_id="t1",
                    open_requests=(OpenRequest(request_id="r1", tool="complete_task"),),
                    container=CONTAINER,
                    note="writing the tests",
                    started_at=WHEN,
                ),
            ),
            tool_calls=(
                ToolCallHeld(
                    call=3,
                    agent_id="agent-1",
                    role="coder",
                    server="github",
                    tool="github__create_issue",
                    arguments={"title": "Flaky test"},
                ),
            ),
            transcript=(event(AssistantMessage(turn_id="turn-1", text="Done.")),),
            storage_halt="Orbit stopped this session: saving the event log failed.",
            read_only=True,
            ownership_offered=True,
            active=False,
            open_session=SessionRef(id="s2", name="Today"),
            viewers=2,
            role_spent={PLANNER: USAGE},
            caused_spent={PLANNER: {"experimenter": USAGE}},
            merge_holds=(HOLD,),
            waiting_to_merge=("t3",),
            habitat=HABITAT,
            pairs=(PAIR,),
            scenarios=(SCENARIO,),
        )
    ),
    event(
        HistoryPage(
            session="s1",
            events=(event(AssistantMessage(turn_id="turn-1", text="Earlier.")),),
            more=True,
        )
    ),
    event(HistoryPage(session="s1", events=(), more=False, role=PLANNER)),
    event(
        TaskShown(
            session="s1", task=TaskState(id="3", task=TaskSpec(prompt="Fix it"), status="completed")
        )
    ),
    event(
        Catalog(
            workspaces=(
                WorkspaceEntry(
                    id="w1", label="Orbit", path="/src/orbit", read_only=True, sessions=(SUMMARY,)
                ),
            ),
            agents=(
                AgentEntry(name=PLANNER, label="Planner", conversational=True, lane=PLANNER_LANE),
                AgentEntry(
                    name="auditor",
                    label="auditor",
                    conversational=False,
                    lane="audit",
                    model="opus",
                    effort="high",
                    personal=True,
                    runtime="claude",
                    usage_known=False,
                ),
            ),
            triggers=(TriggerEntry(name="super-review", label="Super review", manual=True),),
            lanes=("work", PLANNER_LANE, "audit"),
            batches=(BATCH,),
        )
    ),
    event(BatchChanged(batch=BATCH)),
    event(BatchDeleted(name="bug-sweep")),
    event(BatchFinished(name="bug-sweep", done=90, stuck=7, failed=3)),
    event(
        WorkspaceCloning(
            url="git@github.com:o/orbit.git", name="orbit", phase="Receiving objects", percent=42
        )
    ),
    event(
        WorkspaceCloning(
            url="git@github.com:o/orbit.git",
            name="orbit",
            phase="Done",
            percent=100,
            workspace="w1",
        )
    ),
    event(
        AgentsChanged(
            agents=(
                AgentRef(
                    workspace="w1", session="s1", agent_id="agent-1", role="coder", task_id="t1"
                ),
            )
        )
    ),
    event(
        UsageTotals(
            workspaces=(WorkspaceUsage(workspace="w1", today=USAGE, lifetime=USAGE + USAGE),),
            total=UsageTotal(today=USAGE, lifetime=USAGE + USAGE),
        )
    ),
    event(
        DirectoryListing(
            path="/home/me/src",
            parent="/home/me",
            entries=(
                DirectoryEntry(name="orbit", is_repository=True, workspace="w1", hidden=False),
                DirectoryEntry(name=".cache", is_repository=False, hidden=True),
                DirectoryEntry(name="docs", is_repository=False, hidden=False, target="/srv/docs"),
            ),
            truncated=True,
            total=2001,
        )
    ),
    event(
        ReportsListed(
            reports=(ReportSummary(id=3, title="Timings", author="experimenter", time=REPORT_TIME),)
        )
    ),
    event(
        ReportShown(
            id=3, title="Timings", body="It took 3s.", author="experimenter", time=REPORT_TIME
        )
    ),
    event(
        MemoryUse(
            workspace_id="w1",
            roles=(
                RoleMemoryUse(
                    role="coder", turns=12, typical_mb=640, highest_mb=980, held_mb=1024, kills=1
                ),
                RoleMemoryUse(role="reviewer", turns=3, typical_mb=210, highest_mb=260, kills=0),
            ),
        )
    ),
    event(Welcome(command_id="c1", server_version="0.1.0")),
    event(CommandAccepted(command_id="c1")),
    event(CommandRefused(command_id="c1", code="busy", message="Running")),
)

EXAMPLES: tuple[CommandEnvelope | EventEnvelope, ...] = COMMANDS + EVENTS
