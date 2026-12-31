import type { Activity, AgentEntry, FindingState, MergeHold, TaskState } from "../protocol";
import {
  ACTIVE_STATUSES,
  buildTaskRows,
  describeReason,
  extractTitle,
  filterLane,
  findActiveTask,
  findWaitRows,
  followTop,
  isAcceptable,
  isWaitingToMerge,
  listLanesPresent,
  listTitles,
  listWaitingToMerge,
  mapRoleLanes,
  OPEN_STATUSES,
  QUEUED_STATUSES,
  type RowContext,
  stepLane,
  subtitleTaskList,
  type TaskStatus,
  tagLane,
  titleReason,
  titleTaskList,
  wordHoldPill,
  wordTaskActions,
  wordTaskListSub,
  wordTaskMenu,
} from "./tasks";

function task(id: string, prompt = "go", extra: Partial<TaskState> = {}): TaskState {
  return { id, task: { prompt }, ...extra };
}

const NO_CONTEXT: RowContext = {
  agents: [],
  waits: [],
  waitingToMerge: [],
  mappedSkills: [],
  tasks: [],
};

function showRow(state: TaskState, context: Partial<RowContext> = {}) {
  const [row] = buildTaskRows([state], { ...NO_CONTEXT, ...context });
  if (row === undefined) {
    throw new Error(`task ${state.id} should have a row`);
  }
  return row;
}

function describeDetails(state: TaskState, context: Partial<RowContext> = {}): string {
  return showRow(state, context).details;
}

function buildAgent(name: string, extra: Partial<AgentEntry> = {}): AgentEntry {
  return { name, label: name, conversational: false, ...extra };
}

test("a task's row is headed by its id, its status icon, title and role", () => {
  expect(showRow(task("7", "Add a flag\n\nmore", { status: "completed" }))).toEqual({
    id: "7",
    acceptable: false,
    fix: false,
    status: "completed",
    title: "Add a flag",
    tag: "coder",
    details: "default · read + web",
    blocking: false,
    strip: null,
    reason: null,
  });
});

test("only a draft's row can be accepted", () => {
  expect(showRow(task("12", "go", { status: "draft" })).acceptable).toBe(true);
});

test("a draft is acceptable and every other status isn't", () => {
  const statuses: TaskStatus[] = [
    "pending",
    "running",
    "verifying",
    "completed",
    "unverified",
    "cancelled",
    "error",
    "gave_up",
  ];
  expect(isAcceptable(task("1", "go", { status: "draft" }))).toBe(true);
  expect(statuses.filter((status) => isAcceptable(task("1", "go", { status })))).toEqual([]);
  expect(isAcceptable(task("1"))).toBe(false);
});

test("a fix task is indented under the task it fixes", () => {
  const row = showRow(task("13", "Fix it", { fixes: "12" }));
  expect([row.fix, row.status]).toEqual([true, "pending"]);
});

test("a task's row shows the status it stands at, pending when it says none", () => {
  expect(showRow(task("12", "go", { status: "running" })).status).toBe("running");
  expect(showRow(task("12", "go")).status).toBe("pending");
});

test("a task with a reason shows it on a line under its row", () => {
  const row = showRow(task("1", "go", { status: "unverified", reason: "Unit tests failed" }));
  expect(row.reason).toBe("↳ Unit tests failed");
});

test.each<[{ role?: string }, AgentEntry[], string]>([
  [{ role: "reviewer" }, [buildAgent("reviewer", { lane: "review" })], "reviewer · review"],
  [{}, [buildAgent("coder")], "coder"],
  [{}, [], "coder"],
  [{ role: "gone" }, [], "gone"],
])("a task of %j among the agents %j is tagged %s", (spec, agents, tag) => {
  const state: TaskState = { id: "1", task: { prompt: "go", ...spec } };
  expect(showRow(state, { agents }).tag).toBe(tag);
});

test.each([
  ["review", "review"],
  ["work", ""],
  [null, ""],
])("the lane %s alone is tagged %j", (lane, tag) => {
  expect(tagLane(lane)).toBe(tag);
});

test.each<[string, TaskState, Partial<RowContext>, string]>([
  [
    "settings",
    task("1", "go", { task: { prompt: "go", settings: { model: "opus", web: false } } }),
    {},
    "opus · read",
  ],
  ["the fix it's on", task("1", "go", { attempt: 1, max_attempts: 5 }), {}, " · fix 1/5"],
  [
    "what it spent in credits",
    task("1", "go", { status: "completed", usage: { credits: 0.62, turns: 1 } }),
    {},
    " · 0.62 credits",
  ],
  [
    "that its usage is unknown",
    task("1", "go", { usage: { input_tokens: 1500, cost_usd: 0.2 } }),
    { agents: [buildAgent("coder", { usage_known: false })] },
    " · usage unknown",
  ],
  [
    "that it waits for a coder",
    task("1"),
    { waits: [{ taskId: "1", note: "waiting: 3 coders busy", statuses: ["pending"] }] },
    " · waiting: 3 coders busy",
  ],
  [
    "that it waits to merge",
    task("1", "go", { status: "completed" }),
    { waitingToMerge: ["1"] },
    " · waiting to merge",
  ],
  [
    "who edited a draft, then its skills",
    task("5", "x", {
      task: { prompt: "x", skills: ["python"] },
      status: "draft",
      proposed_by: "planner",
      edited: true,
      usage: { input_tokens: 1000, cost_usd: 0.5 },
    }),
    {},
    " · 1k tok · $0.50 · edited by planner · skills: python",
  ],
])("the details line says %s", (_what, state, notes, ending) => {
  expect(describeDetails(state, notes)).toMatch(new RegExp(`${escapeRegExp(ending)}$`));
});

function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

test("a task that started no longer says it waits", () => {
  const state = task("1", "go", { status: "running" });
  const waits = [{ taskId: "1", note: "waiting: 3 coders busy", statuses: ["pending" as const] }];
  expect(describeDetails(state, { waits })).toBe("default · read + web");
});

test("a fix or an edit whose numbers or role are missing says what it knows", () => {
  expect(describeDetails(task("1", "go", { attempt: 2 }))).toBe("default · read + web · fix 2/0");
  const draft = task("5", "x", { status: "draft", edited: true });
  expect(describeDetails(draft)).toBe("default · read + web · edited by ");
});

test("an accepted draft no longer says who edited it", () => {
  const state = task("5", "x", { status: "pending", edited: true, proposed_by: "planner" });
  expect(describeDetails(state)).toBe("default · read + web");
});

test.each<[string[], string[] | null, string[], string]>([
  [
    ["python"],
    ["code-style", "review-bugs"],
    ["application", "python", "layers", "orbit"],
    " · skills: code-style, review-bugs + python, application, layers, orbit",
  ],
  [["code-style", "python"], ["code-style"], [], " · skills: code-style + python"],
  [["python"], ["code-style", "code-style"], [], " · skills: code-style + python"],
  [["python"], null, ["layers"], " · skills: python, layers"],
  [["python"], [], [], " · skills: python"],
  [[], ["code-style"], [], " · skills: code-style"],
  [[], null, [], ""],
])("a task naming %j with role skills %j and mapped %j says %j", (skills, role, mapped, said) => {
  const state = task("1", "x", { task: { prompt: "x", skills } });
  const agents = role === null ? [] : [buildAgent("coder", { skills: role })];
  expect(describeDetails(state, { agents, mappedSkills: mapped })).toBe(
    `default · read + web${said}`,
  );
});

function waitingForCoder(busy: number | null): Activity[] {
  return [
    { kind: "task_run", task_id: "t1" },
    { kind: "waiting_for_coder", position: 1, busy },
  ];
}

test("the task about to run says how many coders are busy, or just that it waits", () => {
  expect(findWaitRows(waitingForCoder(3))).toEqual([
    { taskId: "t1", note: "waiting: 3 coders busy", statuses: ["pending"] },
  ]);
  expect(findWaitRows(waitingForCoder(null))[0]?.note).toBe("waiting for a coder");
  expect(findWaitRows([{ kind: "waiting_for_coder" }])).toEqual([]);
});

test("a task whose checks or runs wait says where, while it runs or verifies", () => {
  const activity: Activity[] = [
    { kind: "task_run", task_id: "t1" },
    { kind: "waiting_for_memory", task_id: "t5", free_bytes: 1.2e9, needed_bytes: 2e9 },
    { kind: "waiting_for_checks", task_id: "t4", position: 1 },
    { kind: "waiting_for_checks", position: 2 },
  ];
  expect(findWaitRows(activity)).toEqual([
    {
      taskId: "t4",
      note: "waiting for checks: next in line",
      statuses: ["running", "verifying"],
    },
    {
      taskId: "t5",
      note: "waiting for memory: 1.2 GB free, needs 2 GB",
      statuses: ["pending", "running", "verifying"],
    },
  ]);
});

test("a command waiting for memory shows on its task's row as a command", () => {
  const activity: Activity[] = [
    {
      kind: "waiting_for_memory",
      task_id: "t5",
      free_bytes: 0,
      needed_bytes: 2e9,
      work: "command",
    },
  ];

  expect(findWaitRows(activity)).toEqual([
    {
      taskId: "t5",
      note: "command waiting for memory: 0 GB free, needs 2 GB",
      statuses: ["pending", "running", "verifying"],
    },
  ]);
});

test("a row's notes come from the catalog's role, the waits and the merges", () => {
  const context = {
    agents: [
      {
        name: "reviewer",
        label: "Reviewer",
        conversational: false,
        lane: "review",
        usage_known: false,
        skills: ["code-style"],
      },
      { name: "coder", label: "Coder", conversational: false },
    ],
    waits: findWaitRows(waitingForCoder(2)),
    waitingToMerge: ["t1"],
    mappedSkills: ["layers"],
    tasks: [],
  };
  const review: TaskState = {
    id: "t1",
    status: "completed",
    task: { prompt: "r", role: "reviewer" },
  };
  const coded = task("t2");
  const gone = task("t3", "x", { task: { prompt: "x", role: "gone" } });
  const rows = buildTaskRows([review, coded, gone], context);
  expect(rows.map((row) => [row.tag, row.details, row.strip, row.blocking])).toEqual([
    [
      "reviewer · review",
      "default · read + web · usage unknown · skills: code-style + layers · waiting to merge",
      null,
      false,
    ],
    ["coder", "default · read + web · skills: layers", null, false],
    ["gone", "default · read + web · skills: layers", null, false],
  ]);
});

test("the ids waiting to merge keep the list's order and leave out unfinished and unlisted tasks", () => {
  const tasks = [
    task("1", "x", { status: "completed" }),
    task("2", "x", { status: "verifying" }),
    task("3", "x", { status: "completed" }),
    task("4", "x", { status: "running" }),
    task("5", "x", { status: "completed" }),
  ];

  expect(listWaitingToMerge(tasks, ["5", "2", "4", "1", "9"])).toEqual(["5", "1"]);
});

test("only a completed task listed waiting to merge is waiting, so its row alone says so", () => {
  const completed = task("1", "x", { status: "completed" });
  const verifying = task("2", "x", { status: "verifying" });
  const unlisted = task("3", "x", { status: "completed" });
  const waiting = ["1", "2"];
  const context = { agents: [], waits: [], waitingToMerge: waiting, mappedSkills: [], tasks: [] };

  expect([completed, verifying, unlisted].map((each) => isWaitingToMerge(each, waiting))).toEqual([
    true,
    false,
    false,
  ]);
  expect(buildTaskRows([completed, verifying], context).map((row) => row.details)).toEqual([
    "default · read + web · waiting to merge",
    "default · read + web",
  ]);
});

test("a title is a prompt's first line that isn't blank", () => {
  expect(extractTitle("\n  Add it  \nmore")).toBe("Add it");
  expect(extractTitle("")).toBe("");
});

const AGENTS = [
  { name: "coder", label: "Coder", conversational: false },
  { name: "reviewer", label: "Reviewer", conversational: false, lane: "review" },
  { name: "auditor", label: "Auditor", conversational: false, lane: "security" },
];

test("the lanes present are those the tasks run in, in the catalog's order", () => {
  const lanes = mapRoleLanes(AGENTS);
  const tasks: TaskState[] = [
    { id: "1", task: { prompt: "a", role: "auditor" } },
    { id: "2", task: { prompt: "b", role: "reviewer" } },
    { id: "3", task: { prompt: "c", role: "gone" } },
  ];
  expect(listLanesPresent(tasks, lanes)).toEqual(["review", "security"]);
  expect(filterLane(tasks, lanes, "review").map((each) => each.id)).toEqual(["2"]);
  expect(filterLane(tasks, lanes, null)).toBe(tasks);
});

test("the lane filter cycles from all through each lane back to all", () => {
  const present = ["review", "security"];
  expect(stepLane(null, present)).toBe("review");
  expect(stepLane("review", present)).toBe("security");
  expect(stepLane("security", present)).toBeNull();
  expect(stepLane(null, [])).toBeNull();
  expect(stepLane("gone", present)).toBeNull();
});

test("the active task is the topmost running or verifying one", () => {
  expect(findActiveTask([task("1"), task("2", "x", { status: "completed" })])).toBeNull();
  const tasks = [
    task("1"),
    task("2", "x", { status: "verifying" }),
    task("3", "y", { status: "running" }),
  ];
  expect(findActiveTask(tasks)).toBe(1);
});

test("running is running and verifying, queued is draft and pending, and open is both", () => {
  expect([...ACTIVE_STATUSES].sort()).toEqual(["running", "verifying"]);
  expect([...QUEUED_STATUSES].sort()).toEqual(["draft", "pending"]);
  expect([...OPEN_STATUSES].sort()).toEqual([...QUEUED_STATUSES, ...ACTIVE_STATUSES].sort());
});

test("the title says when the list is held and the lane it's narrowed to", () => {
  expect(titleTaskList("following", null)).toBe("Task list");
  expect(titleTaskList("held", null)).toBe("Task list · held");
  expect(titleTaskList("following", "review")).toBe("Task list · review");
  expect(titleTaskList("held", "review")).toBe("Task list · held · review");
});

function hold(set: string, finding?: string): MergeHold {
  return { set, commit: "1a2b3c4d5e", reason: "failed", ...(finding ? { finding } : {}) };
}

test("the head's note says which task the list follows, or that it's held, and its lane", () => {
  expect(wordTaskListSub("following", "8", null)).toBe("following #8");
  expect(wordTaskListSub("following", null, null)).toBe("");
  expect(wordTaskListSub("held", null, null)).toBe("held");
  expect(wordTaskListSub("following", "8", "review")).toBe("following #8 · review");
  expect(wordTaskListSub("held", null, "review")).toBe("held · review");
});

test("the title names the sets holding merges before held and the lane", () => {
  expect(titleTaskList("held", "review", [hold("stress")])).toBe(
    "Task list · merges held: stress failed · held · review",
  );
  expect(titleTaskList("following", null, [])).toBe("Task list");
});

test("merges held joins the sets with commas, then counts blocking findings", () => {
  const titled = (holds: MergeHold[]) => titleTaskList("following", null, holds);
  expect(titled([hold("stress"), hold("soak")])).toBe(
    "Task list · merges held: stress, soak failed",
  );
  expect(titled([hold("stress"), hold("bugs-reviewer", "Fix it")])).toBe(
    "Task list · merges held: stress failed, blocking finding",
  );
  expect(titled([hold("a", "x"), hold("b", "y")])).toBe(
    "Task list · merges held: blocking findings",
  );
});

test("the top bar's hold pill words why merges are held, and shows nothing without a hold", () => {
  expect(wordHoldPill([hold("stress")])).toBe("Merges held: stress failed");
  expect(wordHoldPill([hold("stress"), hold("bugs-reviewer", "Fix it")])).toBe(
    "Merges held: stress failed, blocking finding",
  );
  expect(wordHoldPill([])).toBeNull();
});

test("the subtitle is empty for a session that has spent nothing", () => {
  expect(subtitleTaskList({})).toBe("");
  expect(subtitleTaskList({ cost_usd: 0, input_tokens: 0 })).toBe("");
});

test("the subtitle shows the tokens and dollars the session spent", () => {
  expect(subtitleTaskList({ input_tokens: 1_000, output_tokens: 500, cost_usd: 0.3 })).toBe(
    "1.5k tok · $0.30",
  );
});

test("the subtitle shows a cost without tokens", () => {
  expect(subtitleTaskList({ cost_usd: 2.5 })).toBe("$2.50");
});

test("the subtitle shows credits alone when only credits were spent", () => {
  expect(subtitleTaskList({ credits: 0.62 })).toBe("0.62 credits");
});

test("the subtitle shows credits beside dollars", () => {
  expect(subtitleTaskList({ input_tokens: 1_500, cost_usd: 0.3, credits: 0.62 })).toBe(
    "1.5k tok · $0.30 · 0.62 credits",
  );
});

const ROWS: [number, number][] = [
  [0, 2],
  [2, 2],
  [4, 3],
  [7, 2],
  [9, 2],
];

test.each<[string, number, number, number | null]>([
  ["a row in view needs no scroll", 1, 0, null],
  ["a row below the view scrolls up to the view's bottom", 3, 0, 4],
  ["a row above the view comes in with the row above it", 2, 8, 2],
  ["the top row needs no row above it", 0, 4, 0],
])("%s", (_what, index, viewTop, top) => {
  expect(followTop(ROWS, index, viewTop, 5)).toBe(top);
});

test("a tall row shows from its top when the row above can't fit", () => {
  expect(followTop(ROWS, 2, 8, 4)).toBe(4);
  expect(followTop([], 0, 4, 4)).toBe(0);
});

test("the why modal names the task by its id and says why in full", () => {
  const failed = task("40", "go", { status: "error", reason: "boom", reason_detail: "trace" });
  expect(titleReason(failed)).toBe("Why task 40 failed");
  expect(titleReason({ ...failed, status: "cancelled" })).toBe("Why task 40 stopped");
  expect(describeReason(failed)).toBe("boom\n\ntrace");
  expect(describeReason({ ...failed, reason_detail: "" })).toBe("boom");
  expect(describeReason(task("1"))).toBe("");
});

function reviewOf7(id: string, role: string, findings: readonly FindingState[]): TaskState {
  return {
    id,
    status: "completed",
    queued_as: "review",
    reviewed: ["7"],
    findings: [...findings],
    task: { prompt: "Review", role },
  };
}

const REVIEWS_OF_7 = [
  reviewOf7("r1", "security-reviewer", [
    {
      id: "F1",
      title: "Skew",
      lens: "security-reviewer",
      blocking: true,
      outcome: "filed",
      task: "14",
    },
  ]),
  reviewOf7("r2", "bugs-reviewer", [
    { id: "F2", title: "Edge", lens: "bugs-reviewer", outcome: "merged", task: "15" },
  ]),
];

test.each<[string, TaskState, Partial<RowContext>, string]>([
  [
    "a landed task's short commit and what it spent",
    task("7", "go", { commit: "8e41c2a9f0", usage: { input_tokens: 1000, cost_usd: 0.22 } }),
    {},
    "landed 8e41c2a · 1k tok · $0.22",
  ],
  [
    "a landed task that spent nothing, its commit alone",
    task("7", "go", { commit: "8e41c2a" }),
    {},
    "landed 8e41c2a",
  ],
  [
    "a filed fix's origin in place of its settings",
    task("14"),
    { tasks: REVIEWS_OF_7 },
    "from review of #7",
  ],
])("the details say %s", (_name, state, notes, details) => {
  expect(describeDetails(state, notes)).toBe(details);
});

test("a reviewed task's row carries its strip, and its fixes' rows their origin", () => {
  const context = {
    agents: [],
    waits: [],
    waitingToMerge: [],
    mappedSkills: [],
    tasks: REVIEWS_OF_7,
  };
  const [reviewed, blocking, plain] = buildTaskRows(
    [task("7", "go", { commit: "8e41c2a" }), task("14"), task("15")],
    context,
  );

  expect(reviewed?.strip?.squares.map((square) => square.label)).toEqual([
    "Bugs: findings",
    "Security: blocking",
  ]);
  expect(reviewed?.blocking).toBe(false);
  expect([blocking?.details, blocking?.blocking, blocking?.strip]).toEqual([
    "from review of #7",
    true,
    null,
  ]);
  expect([plain?.details, plain?.blocking]).toEqual(["from review of #7", false]);
});

test("a blocking fix that landed no longer says it blocks", () => {
  const context = {
    agents: [],
    waits: [],
    waitingToMerge: [],
    mappedSkills: [],
    tasks: REVIEWS_OF_7,
  };
  const [landed] = buildTaskRows([task("14", "go", { commit: "1234567" })], context);

  expect([landed?.details, landed?.blocking]).toEqual(["landed 1234567", false]);
});

test("a task's actions button and menu are named for its id", () => {
  expect(wordTaskActions("t7")).toBe("Actions for task t7");
  expect(wordTaskMenu("t7")).toBe("Task t7");
});

test("titles list each task by its id and its prompt's title, in order", () => {
  const tasks: TaskState[] = [
    { id: "2", task: { prompt: "\n  Add it  \nmore" } },
    { id: "1", task: { prompt: "Fix it" } },
  ];

  expect(listTitles(tasks)).toEqual([
    { id: "2", title: "Add it" },
    { id: "1", title: "Fix it" },
  ]);
});

test("a check waiting for a Forge pod place shows the place on its task's row", () => {
  const activity: Activity[] = [
    { kind: "waiting_for_memory", task_id: "t5", free_bytes: 0, needed_bytes: 0, pod_places: 1 },
  ];

  expect(findWaitRows(activity)).toEqual([
    {
      taskId: "t5",
      note: "waiting for a Forge pod place (local_pods 1)",
      statuses: ["pending", "running", "verifying"],
    },
  ]);
});
