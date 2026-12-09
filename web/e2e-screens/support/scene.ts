/**
 * The mockups' moment, as the scripted control plane serves it: the workspace `auth-service`, its
 * session `auth rework` mid-run, and the batch `bug-sweep`, copied from the sample data of
 * `design/web-redesign/session.html` and `batch.html`.
 */

import type { Payload, Served } from "../../e2e/support/controlPlane";
import type {
  AgentEntry,
  BatchSummary,
  RepoProgress,
  Snapshot,
  TaskState,
  TriggerEntry,
  WorkspaceEntry,
} from "../../src/protocol";

/** The roles of `auth-service`: the planner and experimenter conversational, then the workers. */
const ROLES: AgentEntry[] = [
  { name: "planner", label: "Planner", conversational: true, lane: "planner" },
  { name: "experimenter", label: "Experimenter", conversational: true, lane: "planner" },
  { name: "coder", label: "Coder", conversational: false, lane: "work" },
  { name: "reviewer", label: "Reviewer", conversational: false, lane: "review" },
];

/** The triggers the session's header offers. */
const TRIGGERS: TriggerEntry[] = [
  { name: "review", label: "review", manual: true },
  { name: "super-review", label: "super-review", manual: true },
  { name: "knowledge-review", label: "knowledge-review", manual: true },
  { name: "overview", label: "overview", manual: true },
];

/** The three workspaces, `auth-service` holding the session the scenes view. */
const WORKSPACES: WorkspaceEntry[] = [
  {
    id: "w1",
    label: "auth-service",
    path: "/src/auth-service",
    agents: ROLES,
    sessions: [
      { id: "s1", name: "auth rework", active: true, state: "running" },
      { id: "s2", name: "session tokens v2", last_active: "2026-12-06T16:00:00Z" },
      { id: "s3", name: "flaky CI investigation", last_active: "2026-12-03T11:00:00Z" },
      { id: "s4", name: "dependency bumps", last_active: "2026-11-28T09:00:00Z" },
    ],
  },
  { id: "w2", label: "billing-worker", path: "/src/billing-worker", sessions: [] },
  { id: "w3", label: "web-app", path: "/src/web-app", sessions: [] },
];

/** The rate-limiting work: tasks #7–#11 and fix #13, in the mockup's order and states. */
const TASKS: TaskState[] = [
  {
    id: "7",
    status: "completed",
    task: {
      prompt: "Add a token bucket",
      role: "coder",
      settings: { model: "sonnet", workspace_level: "write" },
    },
    usage: { cost_usd: 0.22 },
  },
  {
    id: "8",
    status: "verifying",
    task: {
      prompt: "Wire the limiter into login",
      role: "coder",
      settings: { model: "fable", workspace_level: "shell" },
    },
    usage: { cost_usd: 0.41 },
  },
  {
    id: "9",
    status: "unverified",
    reason: "Unit tests failed",
    task: {
      prompt: "Tests for burst and refill",
      role: "coder",
      settings: { model: "sonnet", workspace_level: "shell" },
    },
    usage: { cost_usd: 0.18 },
  },
  {
    id: "13",
    status: "pending",
    fixes: "9",
    attempt: 1,
    max_attempts: 5,
    task: { prompt: "Fix failing check: Unit tests", role: "coder" },
  },
  {
    id: "10",
    status: "running",
    queued_as: "review",
    task: { prompt: "Review 8e41c2a", role: "bugs-reviewer" },
    usage: { cost_usd: 0.06 },
  },
  {
    id: "11",
    status: "draft",
    edited: true,
    proposed_by: "planner",
    task: {
      prompt:
        'Document the limit in the API guide\n\nAdd a "Rate limits" section to docs/api.md: five ' +
        "login attempts a minute per IP, the 429 answer and its Retry-After header. Link it from " +
        "the login endpoint's entry.",
      role: "coder",
      settings: { model: "sonnet", workspace_level: "write", web: false },
    },
  },
];

/** The 88 lines agent-3 read of the login route. */
const ROUTES_SOURCE = Array.from({ length: 88 }, (_, index) => `line ${index + 1}`).join("\n");

/** The diff agent-3's edit of the login route made, which the inspector shows. */
const ROUTES_EDIT = {
  file_path: "src/auth/routes.py",
  old_string: "    body = await request.json()\n    user = authenticate(body)\n",
  new_string: [
    "    ip = client_ip(request)",
    "    wait = limiter.take(ip)",
    "    if wait:",
    "        return JSONResponse(",
    '            {"error": "too many attempts"},',
    "            status_code=429,",
    '            headers={"Retry-After": str(ceil(wait))},',
    "        )",
    "    body = await request.json()",
    "    user = authenticate(body)",
    "",
  ].join("\n"),
};

/** The planner's exchange with the user, then agent-3's run on task 8 and agent-4's review. */
const TRANSCRIPT: Payload[] = [
  {
    type: "message_sent",
    agent: "planner",
    command_id: "m1",
    text: "Add rate limiting to the login endpoint. Five attempts a minute per IP, and return a Retry-After header.",
  },
  { type: "turn_started", turn_id: "t1" },
  ...[1, 2, 3].map(
    (index): Payload => ({
      type: "tool_call_started",
      turn_id: "t1",
      call_id: `p${index}`,
      name: "Read",
      arguments: {
        file_path: ["src/auth/routes.py", "src/auth/middleware.py", "src/app.py"][index - 1],
      },
    }),
  ),
  {
    type: "tool_call_started",
    turn_id: "t1",
    call_id: "p4",
    name: "Grep",
    arguments: { pattern: "middleware" },
  },
  ...[1, 2, 3, 4].map(
    (index): Payload => ({
      type: "tool_call_finished",
      turn_id: "t1",
      call_id: `p${index}`,
      output: "…",
    }),
  ),
  {
    type: "assistant_message",
    turn_id: "t1",
    text:
      "I read `auth/routes.py` and the existing middleware. I'd split this into three tasks, each " +
      "landing on its own:\n\n" +
      "1. Add a token bucket in `auth/limits.py`, keyed by client IP\n" +
      "2. Wire it into the login route, answering 429 with `Retry-After`\n" +
      "3. Tests for burst and refill, with a fake clock\n\n" +
      "I've added them as drafts. Accept them in the task list, or tell me what to change.",
  },
  {
    type: "turn_finished",
    turn_id: "t1",
    reason: "completed",
    usage: { input_tokens: 1_200_000, output_tokens: 8_000, duration_ms: 72_000 },
  },
  { type: "message_sent", agent: "planner", command_id: "m2", text: "Looks good, run them." },
  { type: "agent_started", agent_id: "agent-3", role: "coder", task_id: "8" },
  { type: "turn_started", agent_id: "agent-3", turn_id: "t2" },
  {
    type: "assistant_message",
    agent_id: "agent-3",
    turn_id: "t2",
    text:
      "The route now calls `limiter.take(ip)` before checking credentials, and answers 429 with " +
      "`Retry-After` rounded up to whole seconds.",
  },
  ...agentCalls(),
  {
    type: "agent_request",
    agent_id: "agent-3",
    request_id: "r1",
    tool: "complete_task",
    arguments: { summary: "Wire the limiter into login" },
  },
  { type: "agent_started", agent_id: "agent-4", role: "reviewer", task_id: "10" },
  { type: "turn_started", agent_id: "agent-4", turn_id: "t3" },
  {
    type: "tool_call_started",
    agent_id: "agent-4",
    turn_id: "t3",
    call_id: "r-read",
    name: "Read",
    arguments: { file_path: "src/auth/limits.py" },
  },
];

/** agent-3's five tool calls, the last still running. */
function agentCalls(): Payload[] {
  const calls: [string, string, Record<string, unknown>, string | null, boolean][] = [
    ["a1", "Read", { file_path: "src/auth/routes.py" }, ROUTES_SOURCE, false],
    ["a2", "Edit", ROUTES_EDIT, "The file was updated.", false],
    ["a3", "Write", { file_path: "src/auth/limits.py", content: "…" }, "Written.", false],
    ["a4", "Bash", { command: "uv run pytest tests/auth -q" }, "1 failed, 11 passed", true],
    ["a5", "Bash", { command: "uv run pytest tests/auth -q" }, null, false],
  ];
  return calls.flatMap(([call_id, name, args, output, is_error]): Payload[] => [
    {
      type: "tool_call_started",
      agent_id: "agent-3",
      turn_id: "t2",
      call_id,
      name,
      arguments: args,
    },
    ...(output === null
      ? []
      : [
          {
            type: "tool_call_finished",
            agent_id: "agent-3",
            turn_id: "t2",
            call_id,
            output,
            is_error,
          } as const,
        ]),
  ]);
}

/** What else the session's Snapshot says: its agents, tasks, checks, holds and the held call. */
const SNAPSHOT: Partial<Snapshot> = {
  session: { id: "s1", name: "auth rework", active: true, state: "running" },
  agents: [
    {
      agent_id: "agent-3",
      role: "coder",
      task_id: "8",
      spent: { cost_usd: 0.41 },
      open_requests: [{ request_id: "r1", tool: "complete_task" }],
    },
    { agent_id: "agent-4", role: "reviewer", task_id: "10", spent: { cost_usd: 0.06 } },
  ],
  busy: { planner: false, work: true, review: true },
  tasks: TASKS,
  steps: [
    { name: "Lint", status: "passed" },
    { name: "Types", status: "passed" },
    { name: "Unit tests", status: "running" },
    { name: "Coverage", status: "pending" },
  ],
  steps_title: "Verification · task 8",
  waiting_to_merge: ["8"],
  merge_holds: [{ commit: "8e41c2a", reason: "stress failed", set: "stress" }],
  tool_calls: [
    {
      type: "tool_call_held",
      agent_id: "agent-3",
      role: "coder",
      call: 1,
      server: "github",
      tool: "github__create_issue",
      arguments: { title: "Flaky test: test_refill_after_burst", labels: ["ci"] },
    },
  ],
  model_choices: ["fable", "opus", "sonnet"],
  model_ids: { fable: "claude-fable-5-1", opus: "claude-opus-5-5", sonnet: "claude-sonnet-5-5" },
  settings: { model: "fable", effort: "high", workspace_level: "read", web: true },
  planner_depth: "behaviour",
  planner_depth_in_effect: "behaviour",
  role_spent: { planner: { input_tokens: 1_200_000, output_tokens: 8_000, cost_usd: 0.84 } },
};

/**
 * The states of `bug-sweep`'s 100 repositories, which the batch page counts as the mockup does: 37
 * done, 4 running (`notifications` cloning among them), 55 waiting (the queued among them), 2
 * stuck and 2 failed.
 */
function sweepRepos(): RepoProgress[] {
  const named: RepoProgress[] = [
    repo("payments-api", 1, "running", "", 3),
    repo("/code/ledger", 3, "done"),
    repo("search-indexer", 1, "stuck", "the planner planned nothing more"),
    repo("notifications", 0, "cloning"),
    repo("admin-portal", 2, "failed", "checks failed 3 times"),
    repo("https://git.lan/infra/edge-proxy", 0, "queued"),
    repo("mobile-bff", 3, "done"),
    repo("reporting", 1, "waiting", "waiting for a coder slot"),
  ];
  const rest: [RepoProgress["state"], number, number][] = [
    ["done", 35, 3],
    ["running", 2, 1],
    ["queued", 53, 0],
    ["stuck", 1, 1],
    ["failed", 1, 2],
  ];
  const filler = rest.flatMap(([state, count, stage]) =>
    Array.from({ length: count }, (_, index) =>
      repo(`/code/${state}-${index + 1}`, stage, state, "", state === "running" ? 2 : 0),
    ),
  );
  return [...named, ...filler];
}

/** The progress of `name` at `stage`, in `state`, for `reason`, at `phase`. */
function repo(
  name: string,
  stage: number,
  state: RepoProgress["state"],
  reason = "",
  phase = 0,
): RepoProgress {
  const opened = state !== "queued" && state !== "cloning";
  // Each repository opened is its own workspace, which the batch keeps out of the picker.
  const workspace = opened ? `batch-${name}` : null;
  return { repo: name, workspace_id: workspace, stage, state, reason, phase };
}

/** The batch `bug-sweep`, running, 37 of its 100 repositories done. */
const SWEEP: BatchSummary = {
  name: "bug-sweep",
  state: "running",
  spec: {
    name: "bug-sweep",
    repos: sweepRepos().map((each) => each.repo),
    stages: [
      { title: "Map", goal: "Map the repository." },
      { title: "Find bugs", goal: "Find them." },
      { title: "Fix and land", goal: "Fix and land them." },
      { title: "Report", goal: "Report what landed." },
    ],
  },
  repos: sweepRepos(),
};

/** What the control plane serves for every scene. */
export const SCENE: Served = {
  workspaces: WORKSPACES,
  triggers: TRIGGERS,
  transcripts: { s1: TRANSCRIPT },
  snapshots: { s1: SNAPSHOT },
  usage: {
    type: "usage_changed",
    status: "ok",
    limits: [
      { label: "Session", percent: 42, resets_at: "2026-12-08T15:40:00Z" },
      { label: "Week", percent: 80, resets_at: "2026-12-14T09:00:00Z" },
    ],
  },
  batches: [SWEEP],
};
