/**
 * The mockups' moment, as the scripted control plane serves it: the workspace `auth-service`, its
 * session `auth rework` mid-run, agents running in `billing-worker`, the batch `bug-sweep`, and
 * the batch `nightly-docs` finishing, copied from the sample data of
 * `design/web-redesign/session.html` and `batch.html`; the same moment with the work and the
 * reviews of `alt-a-work.html` and `alt-a-reviews.html`; and that work with its runs' times and
 * tokens, for the Flow tabs of `flow-1-orbital.html`, `flow-2-metro.html` and `flow-4-trace.html`.
 */

import type { Payload, Served } from "../../e2e/support/controlPlane";
import type {
  AgentEntry,
  AgentRef,
  BatchSummary,
  FindingState,
  RepoProgress,
  Snapshot,
  TaskState,
  TriggerEntry,
  WorkspaceEntry,
} from "../../src/protocol";
import { nameBatchSession } from "../../src/view/batches";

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

/** The mockups' moment, which the page's clock stops at, the sessions' ages counted from. */
export const MOMENT = new Date("2026-12-08T10:53:00Z");

/** The three workspaces, `auth-service` holding the session the scenes view. */
const WORKSPACES: WorkspaceEntry[] = [
  {
    id: "w1",
    label: "auth-service",
    path: "/src/auth-service",
    agents: ROLES,
    sessions: [
      { id: "s1", name: "auth rework", active: true, state: "running" },
      { id: "s2", name: "session tokens v2", last_active: "2026-12-06T09:00:00Z" },
      { id: "s3", name: "flaky CI investigation", last_active: "2026-12-03T09:00:00Z" },
      { id: "s4", name: "dependency bumps", last_active: "2026-11-28T09:00:00Z" },
    ],
  },
  {
    id: "w2",
    label: "billing-worker",
    path: "/src/billing-worker",
    sessions: [{ id: "b1", name: "invoice retries", active: true, state: "running" }],
  },
  { id: "w3", label: "web-app", path: "/src/web-app", sessions: [] },
];

/** The agents running, in `auth-service`'s session and in `billing-worker`'s. */
const AGENTS: AgentRef[] = [
  { agent_id: "agent-3", role: "coder", task_id: "8", workspace: "w1", session: "s1" },
  { agent_id: "agent-4", role: "reviewer", task_id: "10", workspace: "w1", session: "s1" },
  { agent_id: "agent-1", role: "coder", task_id: "2", workspace: "w2", session: "b1" },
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

/** The two lines of the login route agent-3's edit replaced, lines 23 and 24 before it. */
const ROUTES_OLD = ["    body = await request.json()", "    user = authenticate(body)"];

/** The fourteen lines agent-3's edit put in their place, lines 23 to 36 after it. */
const ROUTES_NEW = [
  "    ip = client_ip(request)",
  "    wait = limiter.take(ip)",
  "    if wait:",
  "        return JSONResponse(",
  '            {"error": "too many attempts"},',
  "            status_code=429,",
  '            headers={"Retry-After": str(ceil(wait))},',
  "        )",
  "    try:",
  "        body = await request.json()",
  "    except ValueError:",
  '        return JSONResponse({"error": "bad request"}, status_code=400)',
  "    user = authenticate(body, ip=ip)",
  "    limiter.forget(ip)",
];

/** The diff agent-3's edit of the login route made, two lines removed and fourteen added. */
const ROUTES_EDIT = {
  file_path: "src/auth/routes.py",
  old_string: ROUTES_OLD.join("\n"),
  new_string: ROUTES_NEW.join("\n"),
};

/**
 * What the edit answered: Claude Code's numbered snippet of the edited file, from line 21, which
 * the inspector numbers the diff by. It runs past line 35 because the fourteen added lines end
 * at 36, and a snippet that cuts them short numbers none of them.
 */
const ROUTES_EDITED = [
  "The file src/auth/routes.py has been updated. Here's the result of running `cat -n` on a " +
    "snippet of the edited file:",
  ...[
    '@router.post("/login")',
    "async def login(request: Request):",
    ...ROUTES_NEW,
    "    if user is None:",
    "        raise Unauthorized()",
  ].map((line, index) => `${String(21 + index).padStart(6)}→${line}`),
].join("\n");

/** The token bucket agent-3 wrote, 41 lines. */
const LIMITS_SOURCE = [
  '"""A token bucket per client, limiting how often each may try to log in."""',
  "",
  "import time",
  "from collections.abc import Callable",
  "from dataclasses import dataclass",
  "",
  "",
  "@dataclass",
  "class Bucket:",
  '    """The tokens a client has left, as of ``at``."""',
  "",
  "    tokens: float",
  "    at: float",
  "",
  "",
  "class Limiter:",
  '    """Up to ``burst`` tries at once per client, refilled at ``rate`` a second."""',
  "",
  "    def __init__(self, burst: int, rate: float, clock: Callable[[], float]) -> None:",
  "        self._burst = burst",
  "        self._rate = rate",
  "        self._clock = clock",
  "        self._buckets: dict[str, Bucket] = {}",
  "",
  "    def take(self, key: str) -> float:",
  '        """Take a token for ``key``: 0 if one was left, else the seconds until one is."""',
  "        now = self._clock()",
  "        bucket = self._buckets.get(key, Bucket(self._burst, now))",
  "        tokens = min(self._burst, bucket.tokens + (now - bucket.at) * self._rate)",
  "        if tokens < 1:",
  "            self._buckets[key] = Bucket(tokens, now)",
  "            return (1 - tokens) / self._rate",
  "        self._buckets[key] = Bucket(tokens - 1, now)",
  "        return 0.0",
  "",
  "    def forget(self, key: str) -> None:",
  '        """Forget ``key``\'s bucket, as after a login that succeeded."""',
  "        self._buckets.pop(key, None)",
  "",
  "",
  "limiter = Limiter(burst=5, rate=5 / 60, clock=time.monotonic)",
].join("\n");

/** What the failed test run printed, after the line Claude Code adds saying its exit code. */
const TESTS_FAILED = [
  "Exit code 1",
  "F...........",
  "FAILED tests/auth/test_limits.py::test_refill_after_burst - assert 0.0 == 12.0",
  "1 failed, 11 passed in 0.41s",
].join("\n");

/**
 * The planner's exchange with the user, then agent-3's run on task 8; agent-4's review comes live,
 * as `REVIEW_STARTED` and `REVIEW_READ`.
 */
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
  { type: "task_started", task_id: "8" },
  { type: "turn_started", agent_id: "agent-3", turn_id: "t2" },
  ...agentCalls(),
  {
    type: "assistant_message",
    agent_id: "agent-3",
    turn_id: "t2",
    text:
      "The route now calls `limiter.take(ip)` before checking credentials, and answers 429 with " +
      "`Retry-After` rounded up to whole seconds.",
  },
  {
    type: "turn_finished",
    agent_id: "agent-3",
    turn_id: "t2",
    reason: "completed",
    usage: { input_tokens: 310_000, output_tokens: 4_000, duration_ms: 95_000 },
  },
  { type: "turn_started", agent_id: "agent-3", turn_id: "t4" },
  {
    type: "agent_request",
    agent_id: "agent-3",
    request_id: "r1",
    tool: "complete_task",
    arguments: { summary: "Wire the limiter into login" },
  },
];

/**
 * agent-4's review turn starting, which the scenes push live once the page has loaded, so its
 * clock runs from a moment of their choosing rather than the Snapshot's arrival.
 */
export const REVIEW_STARTED: Payload = { type: "turn_started", agent_id: "agent-4", turn_id: "t3" };

/** agent-4's Read in its review turn, which the scenes push live after `REVIEW_STARTED`. */
export const REVIEW_READ: Payload = {
  type: "tool_call_started",
  agent_id: "agent-4",
  turn_id: "t3",
  call_id: "r-read",
  name: "Read",
  arguments: { file_path: "src/auth/limits.py" },
};

/** agent-3's five tool calls: a read, an edit, a write, a failed test run and a passing one. */
function agentCalls(): Payload[] {
  const calls: [string, string, Record<string, unknown>, string, boolean][] = [
    ["a1", "Read", { file_path: "src/auth/routes.py" }, ROUTES_SOURCE, false],
    ["a2", "Edit", ROUTES_EDIT, ROUTES_EDITED, false],
    ["a3", "Write", { file_path: "src/auth/limits.py", content: LIMITS_SOURCE }, "Written.", false],
    ["a4", "Bash", { command: "uv run pytest tests/auth -q" }, TESTS_FAILED, true],
    ["a5", "Bash", { command: "uv run pytest tests/auth -q" }, "12 passed in 0.38s", false],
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
    { type: "tool_call_finished", agent_id: "agent-3", turn_id: "t2", call_id, output, is_error },
  ]);
}

/** What else the session's Snapshot says: its agents, tasks, checks, holds and the held call. */
const SNAPSHOT: Partial<Snapshot> = {
  session: {
    id: "s1",
    name: "auth rework",
    active: true,
    state: "running",
    usage: { input_tokens: 1_200_000, output_tokens: 8_000, cost_usd: 0.84 },
  },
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
  waiting_to_merge: [],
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

/**
 * The batch `nightly-docs` finishing with all 12 of its repositories done, which the batch page's
 * scene sends for its toast. The catalog doesn't keep the batch, as the sidebar of `batch.html`
 * lists `bug-sweep` alone.
 */
export const NIGHTLY_FINISHED: Payload = {
  type: "batch_finished",
  name: "nightly-docs",
  done: 12,
  stuck: 0,
  failed: 0,
};

/**
 * The workspace of each repository `bug-sweep` opened, served with the batch's session, which
 * the batch page opens from the repository's row.
 */
const SWEEP_WORKSPACES: WorkspaceEntry[] = SWEEP.repos.flatMap(({ repo, workspace_id }) =>
  workspace_id === null
    ? []
    : [
        {
          id: workspace_id,
          label: repo,
          path: repo,
          sessions: [{ id: `${workspace_id}-session`, name: nameBatchSession(SWEEP.name) }],
        },
      ],
);

/** A task of the Work tab: `id`, titled `prompt`, in `status`, for the coder. */
function work(id: string, prompt: string, status: NonNullable<TaskState["status"]>): TaskState {
  return { id, status, queued_as: "task", task: { prompt, role: "coder" } };
}

/** The session scene's task `id`, queued as a task. */
function queueAsWork(id: string): TaskState {
  const state = TASKS.find((each) => each.id === id);
  if (state === undefined) {
    throw new Error(`no task ${id} in the session scene`);
  }
  return { ...state, queued_as: "task" };
}

/** What a review task reviewed: the task `reviewed`, landed as `commit`. */
interface Reviewed {
  readonly reviewed: string;
  readonly commit: string;
}

/**
 * A lens review task: `id`, for `role`, from the trigger named for its lens (`security-review`),
 * reviewing `of`, in `status`, reporting `findings`.
 */
function lens(
  id: string,
  role: string,
  of: Reviewed,
  status: NonNullable<TaskState["status"]>,
  findings: FindingState[] = [],
): TaskState {
  return {
    id,
    status,
    origin: role.replace(/-reviewer$/, "-review"),
    queued_as: "review",
    reviewed: [of.reviewed],
    findings,
    task: { prompt: `Review ${of.commit}`, role },
  };
}

/** The six lenses' review tasks of `of`, all clean, from `firstId` on, in `status`. */
function cleanLenses(firstId: number, of: Reviewed): TaskState[] {
  const roles = ["fit", "bugs", "tests", "logic", "security", "performance"];
  return roles.map((role, index) =>
    lens(String(firstId + index), `${role}-reviewer`, of, "completed"),
  );
}

/** #5, landed as `a77d2b1`. */
const OF_5: Reviewed = { reviewed: "5", commit: "a77d2b1" };

/** #6, landed as `3c19f0e`. */
const OF_6: Reviewed = { reviewed: "6", commit: "3c19f0e" };

/** #7, landed as `8e41c2a`. */
const OF_7: Reviewed = { reviewed: "7", commit: "8e41c2a" };

/** The findings #7's security review reported: F1 filed as #14, F3 dismissed. */
const SECURITY_FINDINGS: FindingState[] = [
  {
    id: "F1",
    title: "Bucket refills backwards if the clock steps back",
    lens: "security-reviewer",
    blocking: true,
    outcome: "filed",
    task: "14",
  },
  {
    id: "F3",
    title: "Bucket map grows without bound",
    lens: "security-reviewer",
    outcome: "dismissed",
    reason: "covered by task 12",
  },
];

/** The finding #7's bugs review reported: F2, merged into #15. */
const BUGS_FINDINGS: FindingState[] = [
  {
    id: "F2",
    title: "No test at exactly the refill boundary",
    lens: "bugs-reviewer",
    outcome: "merged",
    task: "15",
  },
];

/**
 * #7's review: its six lenses done, security first so the strip names #14 before #15, then its
 * merge pass, done.
 */
const REVIEW_OF_7: TaskState[] = [
  lens("26", "security-reviewer", OF_7, "completed", SECURITY_FINDINGS),
  lens("22", "fit-reviewer", OF_7, "completed"),
  lens("23", "bugs-reviewer", OF_7, "completed", BUGS_FINDINGS),
  lens("24", "tests-reviewer", OF_7, "completed"),
  lens("25", "logic-reviewer", OF_7, "completed"),
  lens("27", "performance-reviewer", OF_7, "completed"),
  { ...lens("28", "reviewer", OF_7, "completed"), origin: "merge-pass" },
];

/** #6's review: fit done, bugs (agent-4's #10) and tests running, the rest waiting. */
const REVIEW_OF_6: TaskState[] = [
  lens("29", "fit-reviewer", OF_6, "completed"),
  { ...lens("10", "bugs-reviewer", OF_6, "running"), usage: { cost_usd: 0.06 } },
  lens("30", "tests-reviewer", OF_6, "running"),
  lens("31", "logic-reviewer", OF_6, "pending"),
  lens("32", "security-reviewer", OF_6, "pending"),
  lens("33", "performance-reviewer", OF_6, "pending"),
];

/**
 * The work of `alt-a-work.html`: tasks #5–#9 and #11, #5–#7 landed, and fixes #14 (blocking,
 * running) and #15 of #7, queued as tasks; then the reviews of `alt-a-reviews.html`, in the order
 * that puts the newest group first as the mockup does: the super review pending, #5's all clean
 * with no merge pass, #7's done with its merge pass, and #6's running two.
 */
const WORK_TASKS: TaskState[] = [
  { ...queueAsWork("7"), commit: OF_7.commit },
  { ...work("14", "Guard the bucket against clock skew", "running"), fixes: "7" },
  { ...work("15", "Test refill at the boundary", "pending"), fixes: "7" },
  queueAsWork("8"),
  {
    ...work("6", "Extract client_ip helper", "completed"),
    commit: OF_6.commit,
    usage: { cost_usd: 0.09 },
  },
  {
    ...work("5", "Read the limiter's settings", "completed"),
    commit: OF_5.commit,
    usage: { cost_usd: 0.07 },
  },
  queueAsWork("9"),
  queueAsWork("11"),
  {
    id: "34",
    status: "pending",
    origin: "super-review",
    queued_as: "review",
    task: { prompt: "Super review", role: "style-reviewer" },
  },
  ...cleanLenses(16, OF_5),
  ...REVIEW_OF_7,
  ...REVIEW_OF_6,
];

/** What the control plane serves for every scene. */
export const SCENE: Served = {
  workspaces: [...WORKSPACES, ...SWEEP_WORKSPACES],
  agents: AGENTS,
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

/** What the control plane serves for the Work and Reviews scenes: the session with their tasks. */
export const WORK_SCENE: Served = {
  ...SCENE,
  snapshots: { s1: { ...SNAPSHOT, tasks: WORK_TASKS } },
};

/** The time `clock`, `10:44`, on the mockups' day, as the wire carries it; none for none. */
function atClock(clock: string | null): string | null {
  return clock === null ? null : `2026-12-08T${clock}:00Z`;
}

/** When a task of the Flow scenes ran, by the clock, and the tokens it spent. */
type Run = Pick<
  TaskState,
  "started_at" | "verify_started_at" | "verify_ended_at" | "ended_at" | "usage"
>;

/**
 * A Work task's run: started at `started`, its checks from `verified` to `checked`, ended at
 * `ended`, none of them yet where none is given, spending `tokens` in and a fortieth as many out.
 */
function worked(
  tokens: number,
  started: string,
  verified: string | null = null,
  checked: string | null = null,
  ended: string | null = null,
): Run {
  return {
    started_at: atClock(started),
    verify_started_at: atClock(verified),
    verify_ended_at: atClock(checked),
    ended_at: atClock(ended),
    usage: { input_tokens: tokens, output_tokens: Math.round(tokens / 40) },
  };
}

/** A review task's run: from `started` to `ended`, still running without it, spending `tokens`. */
function reviewed(tokens: number, started: string, ended: string | null = null): Run {
  return worked(tokens, started, null, null, ended);
}

/** `run`, costing `cost` in dollars beside its tokens. */
function costing(run: Run, cost: number): Run {
  return { ...run, usage: { ...run.usage, cost_usd: cost } };
}

/**
 * The runs of the Flow scenes' tasks, by their ids, between 09:40 and the mockups' moment, 10:53:
 * #1 to #3 landed by 10:15, before Live's window, #4 to #7 landed, #9 failing its checks, #8 verified and held at Land, and #14 coding; #5's, #7's and #6's review
 * tasks, #6's bugs and tests still running. The pending and the draft tasks haven't run.
 */
const RUNS: Readonly<Record<string, Run>> = {
  "1": worked(120_000, "09:40", "09:45", "09:48", "09:48"),
  "2": worked(160_000, "09:50", "09:56", "09:59", "09:59"),
  "3": worked(200_000, "10:01", "10:08", "10:12", "10:12"),
  "4": worked(180_000, "10:20", "10:24", "10:26", "10:26"),
  "5": worked(210_000, "10:22", "10:27", "10:30", "10:30"),
  "7": worked(640_000, "10:24", "10:32", "10:36", "10:36"),
  "6": worked(260_000, "10:26", "10:34", "10:38", "10:38"),
  "9": worked(520_000, "10:30", "10:37", "10:41", "10:41"),
  "8": worked(1_100_000, "10:38", "10:50", "10:52", "10:52"),
  "14": costing(worked(150_000, "10:47"), 0.04),
  ...Object.fromEntries(
    ["16", "17", "18", "19", "20", "21"].map((id) => [id, reviewed(40_000, "10:30", "10:35")]),
  ),
  ...Object.fromEntries(
    ["22", "23", "24", "25", "26", "27"].map((id) => [id, reviewed(60_000, "10:36", "10:44")]),
  ),
  "28": reviewed(90_000, "10:44", "10:47"),
  "29": reviewed(50_000, "10:38", "10:42"),
  "10": reviewed(70_000, "10:40"),
  "30": reviewed(45_000, "10:41"),
};

/** `task` with its run from `RUNS`, its cost kept beside the tokens; as it is without one. */
function addRun(task: TaskState): TaskState {
  const run = RUNS[task.id];
  return run === undefined ? task : { ...task, ...run, usage: { ...task.usage, ...run.usage } };
}

/** #4, landed as `19be4c0` before #5, as `flow-4-trace.html` has it. */
const TASK_4: TaskState = {
  ...work("4", "Add the limiter's settings", "completed"),
  commit: "19be4c0",
  usage: { cost_usd: 0.05 },
};

/** #1 to #3, newest first, landed before Live's window, so in Live they fold into its summary. */
const EARLIER_TASKS: TaskState[] = [
  {
    ...work("3", "Add the limiter's bucket", "completed"),
    commit: "5d20e7a",
    usage: { cost_usd: 0.05 },
  },
  {
    ...work("2", "Name the limiter's errors", "completed"),
    commit: "b81c3f4",
    usage: { cost_usd: 0.04 },
  },
  {
    ...work("1", "Sketch the rate limiter", "completed"),
    commit: "e09a6d2",
    usage: { cost_usd: 0.03 },
  },
];

/** `task` completed, as #8 is in the Flow scenes, verified and waiting to merge; else as it is. */
function completeHeld(task: TaskState): TaskState {
  return task.id === "8" ? { ...task, status: "completed" } : task;
}

/**
 * The Work and Reviews scenes' tasks, #4 then #3 to #1 among them after #5, each with its run, #8
 * completed.
 */
const FLOW_TASKS: TaskState[] = WORK_TASKS.flatMap((task) =>
  task.id === "5" ? [task, TASK_4, ...EARLIER_TASKS] : [task],
)
  .map(addRun)
  .map(completeHeld);

/** The agents of the Flow scenes: agent-3 on #8, agent-4 reviewing #6, agent-5 on #14. */
const FLOW_AGENTS: AgentRef[] = [
  ...AGENTS,
  { agent_id: "agent-5", role: "coder", task_id: "14", workspace: "w1", session: "s1" },
];

/**
 * What the control plane serves for the Flow scenes: the Work and Reviews scenes' tasks with
 * their runs, #4 and the earlier #1 to #3 added, agent-5 coding #14, and #8 completed and waiting to merge while `stress`
 * holds merges. No call is held: its card is the conversation's, so over Flow its modal would cover the
 * page, as the Flow mockups show none.
 */
export const FLOW_SCENE: Served = {
  ...SCENE,
  agents: FLOW_AGENTS,
  snapshots: {
    s1: {
      ...SNAPSHOT,
      tasks: FLOW_TASKS,
      agents: [
        ...(SNAPSHOT.agents ?? []),
        { agent_id: "agent-5", role: "coder", task_id: "14", spent: { cost_usd: 0.04 } },
      ],
      waiting_to_merge: ["8"],
      tool_calls: [],
    },
  },
};

/**
 * #14 changed to what the Flow scenes already show it as, which the Flow captures push once the
 * page has settled, so the task list follows #14 again with its rows laid out, where its first
 * follow can run before the list is tall enough to scroll.
 */
export const FOLLOW_AGAIN: Payload = {
  type: "task_changed",
  task: FLOW_TASKS.find((task) => task.id === "14") as TaskState,
};
