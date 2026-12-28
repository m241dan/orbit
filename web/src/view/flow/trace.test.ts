import type { TaskState } from "../../protocol";
import { makeProver, makeScenario, NOTHING_HELD, review } from "../../testing/flow";
import { buildReviewIndex } from "../lensStrip";
import type { TaskStatus } from "../tasks";
import { type FlowContext, type FlowFilter, selectFlowTasks } from "./filters";
import { LANDED_SPOKE } from "./orbital";
import { buildScenarioIndex } from "./scenarioGate";
import { buildTrace, GATE_COLUMNS, listCollapsed, listTraceRows, type Trace } from "./trace";
import { LIVE_WINDOW } from "./window";

const T0 = Date.parse("2026-12-09T10:00:00Z");
function writeTime(minutes: number): string {
  return new Date(T0 + minutes * 60_000).toISOString();
}

const NOW = T0 + 60 * 60_000;

function task(id: string, status: TaskStatus, extra: Partial<TaskState> = {}): TaskState {
  return { id, status, task: { prompt: `Task ${id}\nmore` }, ...extra };
}

function makeLanded(id: string, start: number, end: number, extra: Partial<TaskState> = {}) {
  return task(id, "completed", {
    commit: `${id}abcdef0123`,
    started_at: writeTime(start),
    ended_at: writeTime(end),
    ...extra,
  });
}

function trace(tasks: readonly TaskState[], context: FlowContext = NOTHING_HELD): Trace {
  return buildTrace(selectFlowTasks(tasks, "all", context), context, NOW);
}

function traceAt(tasks: readonly TaskState[], filter: FlowFilter, now: number): Trace {
  return buildTrace(selectFlowTasks(tasks, filter, NOTHING_HELD), NOTHING_HELD, now);
}

function findGroup(tasks: readonly TaskState[], key: string, context = NOTHING_HELD) {
  return trace(tasks, context).groups.find((group) => group.key === key) as Trace["groups"][number];
}

const LENS_ROLES = [
  "fit-reviewer",
  "bugs-reviewer",
  "tests-reviewer",
  "logic-reviewer",
  "security-reviewer",
  "performance-reviewer",
];

const REVIEWED: TaskState[] = [
  makeLanded("7", 0, 10),
  ...LENS_ROLES.map((role, n) =>
    review(`${20 + n}`, "7", role, "completed", {
      started_at: writeTime(12 + n),
      ended_at: writeTime(20 + n),
      findings:
        role === "security-reviewer"
          ? [{ id: "F1", lens: "security", title: "Leak", blocking: true, outcome: "filed" }]
          : [],
    }),
  ),
  review("30", "7", "merge", "running", { origin: "merge-pass", started_at: writeTime(30) }),
];

test("landed tasks 7, the newest, and 5 make rows 7 then 5 with their short commits", () => {
  const { gates } = trace([makeLanded("5", 0, 5), task("6", "running"), makeLanded("7", 6, 12)]);

  expect(gates.map(({ id, commit }) => ({ id, commit }))).toEqual([
    { id: "7", commit: "7abcdef" },
    { id: "5", commit: "5abcdef" },
  ]);
});

test("a landing without an end time sorts after timed ones, later tasks first", () => {
  const { gates } = trace([
    task("1", "completed", { commit: "aaa" }),
    task("2", "completed", { commit: "bbb" }),
    makeLanded("3", 0, 5),
  ]);

  expect(gates.map((row) => row.id)).toEqual(["3", "2", "1"]);
});

test.each<[string, TaskState, string]>([
  ["a completed task's checks passed", makeLanded("1", 0, 1), "passed"],
  ["a verifying task's checks run", task("1", "verifying", { commit: "c" }), "running"],
  ["an unverified task's checks failed", task("1", "unverified", { commit: "c" }), "failed"],
  ["a running task's checks are pending", task("1", "running", { commit: "c" }), "pending"],
])("%s", (_name, landedTask, look) => {
  expect(trace([landedTask]).gates[0]?.cells[0]).toEqual({ look, label: `Checks: ${look}` });
});

test("a security lens with a blocking filed finding makes S blocking, the merge pass running", () => {
  const looks = trace(REVIEWED).gates[0]?.cells.map((cell) => cell.look);

  expect(looks).toEqual([
    "passed",
    "clean",
    "clean",
    "clean",
    "clean",
    "blocking",
    "clean",
    "none",
    "running",
  ]);
});

test("an unreviewed landed task's lenses, provers and merge show none", () => {
  const cells = trace([makeLanded("1", 0, 1)]).gates[0]?.cells ?? [];

  const labels = cells.map((cell) => cell.label);

  expect(cells.slice(1).map((cell) => cell.look)).toEqual(Array(8).fill("none"));
  expect([labels[5], labels[7], labels[8]]).toEqual([
    "Security: none",
    "Provers: none",
    "Merge pass: none",
  ]);
});

test("a merge pass done reads passed", () => {
  const tasks = [
    makeLanded("7", 0, 1),
    review("8", "7", "merge", "completed", { origin: "merge-pass" }),
  ];

  expect(trace(tasks).gates[0]?.cells[8]).toEqual({ look: "passed", label: "Merge pass: done" });
});

test.each<[string, TaskStatus, string, string]>([
  ["a running prover reads running", "running", "running", "Provers: running"],
  ["provers done read passed", "completed", "passed", "Provers: done"],
])("%s at the prove gate", (_name, status, look, label) => {
  const tasks = [
    makeLanded("7", 0, 1),
    makeProver("8", "7", "completed"),
    makeProver("9", "7", status),
  ];

  expect(trace(tasks).gates[0]?.cells[7]).toEqual({ look, label });
});

test("a review with six lenses and two provers counts six lenses", () => {
  const tasks = [
    ...REVIEWED,
    makeProver("40", "7", "completed", { started_at: writeTime(31), ended_at: writeTime(33) }),
    makeProver("41", "7", "running", { started_at: writeTime(32) }),
  ];
  const group = findGroup(tasks, "review-7");

  expect(group.head.note).toBe("6 lenses · 1 finding");
  expect(group.children.slice(-2).map((child) => child.label)).toEqual(["prover", "prover"]);
});

test("no hold gives no sentence", () => {
  expect(trace([makeLanded("1", 0, 1)], { ...NOTHING_HELD, waitingToMerge: ["8"] }).why).toBeNull();
});

test("a hold by stress with 8 and 14 waiting says so, exactly", () => {
  const context = {
    ...NOTHING_HELD,
    mergeHolds: [{ commit: "abc", set: "stress", reason: "stress failed" }],
    waitingToMerge: ["8", "14"],
  };

  expect(trace([makeLanded("8", 0, 1), makeLanded("14", 1, 2)], context).why).toBe(
    "Merges are held by stress: stress failed. Waiting to merge: #8, #14.",
  );
});

test("a hold with a verifying task listed waiting names only the completed one", () => {
  const context = {
    ...NOTHING_HELD,
    mergeHolds: [{ commit: "abc", set: "stress", reason: "stress failed" }],
    waitingToMerge: ["8", "14"],
  };
  const tasks = [makeLanded("8", 0, 1), task("14", "verifying", { started_at: writeTime(1) })];

  expect(trace(tasks, context).why).toBe(
    "Merges are held by stress: stress failed. Waiting to merge: #8.",
  );
});

test("two holds with nothing waiting name each, and nothing waiting", () => {
  const context = {
    ...NOTHING_HELD,
    mergeHolds: [
      { commit: "abc", set: "stress", reason: "stress failed" },
      { commit: "abc", set: "fuzz", reason: "a crash" },
    ],
  };

  expect(trace([], context).why).toBe("Merges are held by stress: stress failed; fuzz: a crash.");
});

test("a running task's span ends at now, its verify span when timed", () => {
  const group = findGroup(
    [task("1", "verifying", { started_at: writeTime(0), verify_started_at: writeTime(5) })],
    "task-1",
  );

  expect(group.kind).toBe("task");
  expect(group.head).toMatchObject({ label: "#1 Task 1", kind: "code", start: T0, end: NOW });
  expect(group.children).toMatchObject([{ label: "verify", kind: "checks", end: NOW }]);
});

test("a finished verify ends at its own end, else at the task's", () => {
  const timed = makeLanded("1", 0, 10, {
    verify_started_at: writeTime(5),
    verify_ended_at: writeTime(8),
  });
  const untimedEnd = makeLanded("2", 0, 10, { verify_started_at: writeTime(5) });

  expect(findGroup([timed], "task-1").children[0]?.end).toBe(Date.parse(writeTime(8)));
  expect(findGroup([untimedEnd], "task-2").children[0]?.end).toBe(Date.parse(writeTime(10)));
});

test("a task reviewed by six lenses and a merge pass gets a review of #7 span covering them", () => {
  const group = findGroup(REVIEWED, "review-7");

  expect(group.kind).toBe("review");
  expect(group.head).toMatchObject({
    task: "7",
    label: "review of #7",
    note: "6 lenses · 1 finding",
    kind: "review",
    start: Date.parse(writeTime(12)),
    end: NOW,
  });
  expect(group.children.map((child) => child.label)).toEqual([...LENS_ROLES, "merge pass"]);
  expect(group.children[4]?.note).toBe("F1 blocking");
});

test("a finished review ends at its latest end, its findings' notes naming each", () => {
  const tasks = [
    makeLanded("7", 0, 10),
    review("8", "7", "bugs-reviewer", "completed", {
      started_at: writeTime(11),
      ended_at: writeTime(15),
      findings: [{ id: "F2", lens: "bugs", title: "Off" }],
    }),
    review("9", "7", "fit-reviewer", "completed", {
      started_at: writeTime(12),
      ended_at: writeTime(18),
    }),
    review("10", "7", "tests-reviewer", "pending"),
  ];
  const group = findGroup(tasks, "review-7");

  expect(group.head).toMatchObject({
    end: Date.parse(writeTime(18)),
    note: "2 lenses · 1 finding",
  });
  expect(group.children.map((child) => child.note)).toEqual(["F2", ""]);
});

test("a single lens with no findings reads 1 lens, and a roleless review task review", () => {
  const tasks = [
    makeLanded("7", 0, 10),
    {
      ...review("8", "7", "x", "running", { started_at: writeTime(11) }),
      task: { prompt: "Review" },
    },
  ];

  expect(findGroup(tasks, "review-7").head.note).toBe("1 lens");
  expect(findGroup(tasks, "review-7").children[0]?.label).toBe("review");
});

test("a fix is its own group, noting what it fixes", () => {
  const tasks = [
    makeLanded("7", 0, 10),
    task("8", "running", { fixes: "7", started_at: writeTime(11) }),
  ];

  expect(trace(tasks).groups.map((group) => group.key)).toEqual(["task-7", "task-8"]);
  expect(findGroup(tasks, "task-8").head.note).toBe("fix of #7");
});

test("two tasks without times give the note, and leave the waterfall out", () => {
  const result = trace([task("1", "completed"), task("2", "gave_up")]);

  expect(result.untimed).toBe("2 earlier tasks have no times and aren't shown.");
  expect(result.groups).toEqual([]);
  expect(result.axis).toBeNull();
});

test("queued tasks without times are not counted, ended ones are", () => {
  const ran = [makeLanded("1", 0, 10)];

  expect(trace([...ran, task("2", "pending")]).untimed).toBeNull();
  expect(trace([...ran, task("2", "draft")]).untimed).toBeNull();
  expect(trace([...ran, task("2", "pending"), task("3", "completed")]).untimed).toBe(
    "1 earlier task has no times and isn't shown.",
  );
  expect(trace([...ran, task("2", "gave_up")]).untimed).toBe(
    "1 earlier task has no times and isn't shown.",
  );
});

test("the note is absent when every task has times", () => {
  expect(trace([makeLanded("1", 0, 1)]).untimed).toBeNull();
});

test("past the limit the waterfall keeps the latest tasks, noting those left out", () => {
  const tasks = Array.from({ length: 32 }, (_, n) => makeLanded(String(n + 1), n, n + 1));
  const result = trace(tasks);
  const kept = tasks.slice(2).map((each) => `task-${each.id}`);

  expect(result.groups.map((group) => group.key)).toEqual(kept);
  expect(result.leftOut).toBe(`2 earlier tasks aren't shown; the waterfall keeps the latest 30.`);
  expect(result.axis?.start).toBe(Date.parse(writeTime(2)));
  expect(result.items).toEqual(tasks.slice(2).map((each) => each.id));
  expect(traceAt(tasks, "all", 0).items).toEqual(result.items);
  expect(result.gates).toHaveLength(32);
});

test("a task left out keeps its review out too, and untimed tasks don't count toward the limit", () => {
  const tasks = [
    makeLanded("1", 0, 1),
    review("r1", "1", "bugs-reviewer", "completed", {
      started_at: writeTime(1),
      ended_at: writeTime(2),
    }),
    task("u", "completed"),
    ...Array.from({ length: 30 }, (_, n) => makeLanded(String(n + 2), n + 2, n + 3)),
  ];
  const result = trace(tasks);

  expect(result.groups.some((group) => group.key === "review-1")).toBe(false);
  expect(result.items).not.toContain("r1");
  expect(result.leftOut).toBe(`1 earlier task isn't shown; the waterfall keeps the latest 30.`);
  expect(result.untimed).toBe("1 earlier task has no times and isn't shown.");
});

test("within the limit there's no note on tasks left out", () => {
  expect(trace([makeLanded("1", 0, 1)]).leftOut).toBeNull();
});

test("a task waiting to merge is marked on the path, others not", () => {
  const tasks = [makeLanded("7", 0, 10), makeLanded("8", 0, 12)];
  const context = { ...NOTHING_HELD, waitingToMerge: ["8"] };

  expect(findGroup(tasks, "task-8", context).head.mark).toBe("path");
  expect(findGroup(tasks, "task-7", context).head.mark).toBe("none");
});

test("a verifying task listed waiting to merge under a hold is not marked on the path", () => {
  const tasks = [makeLanded("8", 0, 12), task("14", "verifying", { started_at: writeTime(11) })];
  const context = {
    ...NOTHING_HELD,
    mergeHolds: [{ commit: "abc", set: "stress", reason: "stress failed" }],
    waitingToMerge: ["8", "14"],
  };

  expect(findGroup(tasks, "task-14", context).head.mark).toBe("none");
  expect(findGroup(tasks, "task-8", context).head.mark).toBe("path");
});

test("an open fix filed for a blocking finding is marked on the path, a landed one not", () => {
  const filing = (fix: string): TaskState =>
    review(`r${fix}`, "7", "security-reviewer", "completed", {
      findings: [{ id: "F1", lens: "s", title: "Leak", blocking: true, task: fix }],
    });
  const tasks = [
    makeLanded("7", 0, 10),
    filing("14"),
    filing("15"),
    task("14", "running", { started_at: writeTime(11) }),
    makeLanded("15", 11, 12),
  ];

  expect(findGroup(tasks, "task-14").head.mark).toBe("path");
  expect(findGroup(tasks, "task-15").head.mark).toBe("none");
});

test("an open fix filed for a finding that isn't blocking is not marked on the path", () => {
  const tasks = [
    makeLanded("7", 0, 10),
    review("r7", "7", "security-reviewer", "completed", {
      findings: [
        { id: "F1", lens: "s", title: "Leak", blocking: true, task: "15" },
        { id: "F2", lens: "s", title: "Style", blocking: false, task: "16" },
      ],
    }),
    task("15", "running", { started_at: writeTime(11) }),
    task("16", "running", { started_at: writeTime(11) }),
  ];

  expect(findGroup(tasks, "task-16").head.mark).toBe("none");
  expect(findGroup(tasks, "task-15").head.mark).toBe("path");
});

test("each span carries its task's tokens, a review's the sum of its tasks'", () => {
  const usage = (tokens: number) => ({ input_tokens: tokens, output_tokens: 1 });
  const tasks = [
    makeLanded("7", 0, 10, { usage: usage(99), verify_started_at: writeTime(5) }),
    review("8", "7", "bugs-reviewer", "completed", {
      started_at: writeTime(11),
      ended_at: writeTime(12),
      usage: usage(9),
    }),
    review("9", "7", "fit-reviewer", "running", { started_at: writeTime(11) }),
  ];
  const own = findGroup(tasks, "task-7");
  const reviewed = findGroup(tasks, "review-7");

  expect([own.head.tokens, own.children[0]?.tokens]).toEqual([100, 100]);
  expect(reviewed.children.map((child) => child.tokens)).toEqual([10, 0]);
  expect(reviewed.head.tokens).toBe(10);
});

test("items follow the waterfall's order, each task once", () => {
  const tasks = [
    makeLanded("7", 0, 10, { verify_started_at: writeTime(5) }),
    review("9", "7", "bugs-reviewer", "completed", {
      started_at: writeTime(11),
      ended_at: writeTime(12),
    }),
    task("3", "pending"),
    makeLanded("5", 1, 3),
  ];

  expect(trace(tasks).items).toEqual(["7", "9", "5"]);
  expect(traceAt(tasks, "all", 0).items).toEqual(["7", "9", "5"]);
});

test("the filter keeps its tasks' rows and groups, review tasks drawing no group of their own", () => {
  const tasks = [makeLanded("7", 0, 10), task("8", "running", { started_at: writeTime(1) })];
  const result = buildTrace(selectFlowTasks(tasks, "work", NOTHING_HELD), NOTHING_HELD, NOW);

  expect(result.gates).toEqual([]);
  expect(result.groups.map((group) => group.key)).toEqual(["task-8"]);
});

test("the axis runs from the earliest start to now, with ticks at round minutes", () => {
  const axis = trace([makeLanded("1", 3, 10)]).axis;

  expect(axis?.start).toBe(Date.parse(writeTime(3)));
  expect(axis?.end).toBe(NOW);
  expect(axis?.ticks.map((tick) => (tick.at - T0) / 60_000)).toEqual([10, 20, 30, 40, 50, 60]);
});

test("the axis ends at the latest span when the server's times run ahead of now", () => {
  const behind = T0 - 3_000;
  const tasks = [
    task("1", "running", { started_at: new Date(T0 - 2_000).toISOString() }),
    makeLanded("2", -30, 5),
  ];
  const result = buildTrace(selectFlowTasks(tasks, "all", NOTHING_HELD), NOTHING_HELD, behind);
  const spans = result.groups.flatMap((group) => [group.head, ...group.children]);

  expect(result.axis?.start).toBe(Date.parse(writeTime(-30)));
  expect(result.axis?.end).toBe(Date.parse(writeTime(5)));
  expect(spans.every((span) => span.end <= (result.axis?.end ?? 0))).toBe(true);
  expect(result.axis?.ticks.length).toBeGreaterThan(0);
});

test("a lone task started after now gets an axis that isn't inverted", () => {
  const started = T0 - 2_000;
  const tasks = [task("1", "running", { started_at: new Date(started).toISOString() })];
  const axis = buildTrace(
    selectFlowTasks(tasks, "all", NOTHING_HELD),
    NOTHING_HELD,
    T0 - 3_000,
  ).axis;

  expect(axis?.start).toBe(started);
  expect(axis?.end).toBe(started);
});

test("the axis's ticks under a day apart read their time of day in the time zone given", () => {
  const tasks = [makeLanded("1", 3, 10)];
  const axis = buildTrace(
    selectFlowTasks(tasks, "all", NOTHING_HELD),
    NOTHING_HELD,
    NOW,
    "session",
    "America/New_York",
  ).axis;

  expect(axis?.ticks.map((tick) => tick.label)).toEqual([
    "05:10",
    "05:20",
    "05:30",
    "05:40",
    "05:50",
    "06:00",
  ]);
});

test("the axis's ticks a day or more apart read their date too in the time zone given", () => {
  const tasks = [makeLanded("1", -10 * 1440, 10)];
  const axis = buildTrace(
    selectFlowTasks(tasks, "all", NOTHING_HELD),
    NOTHING_HELD,
    NOW,
    "session",
    "UTC",
  ).axis;

  expect(axis?.ticks.map((tick) => tick.label)).toEqual([
    "Nov 30 00:00",
    "Dec 3 00:00",
    "Dec 6 00:00",
    "Dec 9 00:00",
  ]);
});

function listTraceTicks(start: number, end: number, timeZone?: string): number[] {
  const tasks = [
    task("1", "completed", {
      started_at: new Date(start).toISOString(),
      ended_at: new Date(end).toISOString(),
    }),
  ];
  const flow = selectFlowTasks(tasks, "all", NOTHING_HELD);
  const axis = buildTrace(flow, NOTHING_HELD, end, "session", timeZone).axis;
  return axis?.ticks.map((tick) => tick.at) ?? [];
}

test.each<[string, number, number, number[]]>([
  ["a few minutes tick each minute", 0.5, 3, [1, 2, 3]],
  ["an hour from a round minute ticks every quarter", 0, 60, [0, 15, 30, 45, 60]],
  ["two days tick every eight hours", 0, 2 * 1440, [360, 840, 1320, 1800, 2280, 2760]],
  ["five days tick daily", 0, 5 * 1440, Array.from({ length: 5 }, (_, n) => 840 + n * 1440)],
  [
    "ten days tick every second day",
    0,
    10 * 1440,
    Array.from({ length: 5 }, (_, n) => 840 + 1440 + n * 2 * 1440),
  ],
])("%s", (_name, start, end, minutes) => {
  const ticks = listTraceTicks(T0 + start * 60_000, T0 + end * 60_000, "UTC");

  expect(ticks.map((tick) => (tick - T0) / 60_000)).toEqual(minutes);
});

test.each([30, 365])("%i days tick at most six times", (days) => {
  expect(listTraceTicks(T0 - days * 1440 * 60_000, T0).length).toBeLessThanOrEqual(6);
});

test.each(["America/New_York", "Asia/Kolkata"])(
  "the axis's day ticks fall on midnight in %s, the labels' time zone",
  (timeZone) => {
    const tasks = [makeLanded("1", -10 * 1440, 10)];
    const axis = buildTrace(
      selectFlowTasks(tasks, "all", NOTHING_HELD),
      NOTHING_HELD,
      NOW,
      "session",
      timeZone,
    ).axis;
    const labels = axis?.ticks.map((tick) => tick.label) ?? [];

    expect(labels.length).toBeGreaterThan(0);
    expect(labels.every((label) => label.endsWith(" 00:00"))).toBe(true);
  },
);

test("the axis's hour ticks fall on round hours in a half-hour time zone", () => {
  const tasks = [makeLanded("1", -12 * 60, 10)];
  const axis = buildTrace(
    selectFlowTasks(tasks, "all", NOTHING_HELD),
    NOTHING_HELD,
    NOW,
    "session",
    "Asia/Kolkata",
  ).axis;
  const labels = axis?.ticks.map((tick) => tick.label) ?? [];

  expect(labels.length).toBeGreaterThan(0);
  expect(labels.every((label) => label.endsWith(":00"))).toBe(true);
});

test.each(["America/New_York", "Asia/Kolkata", "Asia/Kathmandu"])(
  "30 and 365 days tick at most six times in %s",
  (timeZone) => {
    const counts = [30, 365].map(
      (days) => listTraceTicks(T0 - days * 1440 * 60_000, T0, timeZone).length,
    );

    expect(counts.every((count) => count <= 6)).toBe(true);
  },
);

test("ticks across a change of clocks stay on midnight", () => {
  const start = Date.parse("2026-10-25T00:00:00Z");
  const ticks = listTraceTicks(start, start + 10 * 1440 * 60_000, "America/New_York");
  const hours = ticks.map((tick) =>
    new Date(tick).toLocaleTimeString("en-US", { timeZone: "America/New_York", hourCycle: "h23" }),
  );

  expect(hours.every((hour) => hour.startsWith("00:00"))).toBe(true);
});

test("a day whose midnight is skipped ticks at its first instant", () => {
  const start = Date.parse("2026-09-01T04:00:00Z");
  const end = Date.parse("2026-09-11T03:00:00Z");
  const ticks = listTraceTicks(start, end, "America/Santiago");
  const labels = ticks.map((tick) =>
    new Date(tick).toLocaleString("en-US", {
      timeZone: "America/Santiago",
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    }),
  );
  const days = labels.map((label) => Number(label.split(/[ ,]/)[1]));

  expect(labels).toEqual([
    "Sep 2, 00:00",
    "Sep 4, 00:00",
    "Sep 6, 01:00",
    "Sep 8, 00:00",
    "Sep 10, 00:00",
  ]);
  expect(ticks.every((tick, n) => n === 0 || tick > (ticks[n - 1] ?? tick))).toBe(true);
  expect(days.every((day, n) => n === 0 || day - (days[n - 1] ?? day) === 2)).toBe(true);
});

test("an hour a change of clocks skips ticks once the clock has jumped, never before", () => {
  const start = Date.parse("2026-03-08T05:30:00Z");
  const ticks = listTraceTicks(start, start + 270 * 60_000, "America/New_York");
  const hours = ticks.map((tick) =>
    new Date(tick).toLocaleTimeString("en-US", { timeZone: "America/New_York", hourCycle: "h23" }),
  );

  expect(hours).toEqual(["01:00:00", "03:00:00", "03:00:00", "04:00:00", "05:00:00", "06:00:00"]);
});

function isOpen(tasks: readonly TaskState[], filter: FlowFilter = "all"): boolean {
  return traceAt(tasks, filter, 0).motion === "running";
}

test("Trace is open while a shown task started and hasn't ended", () => {
  expect(isOpen([makeLanded("1", 0, 1), task("2", "pending")])).toBe(false);
  expect(isOpen([task("2", "running", { started_at: writeTime(0) })])).toBe(true);
  expect(trace([task("2", "running", { started_at: writeTime(0) })]).motion).toBe("running");
  expect(trace([makeLanded("1", 0, 1)]).motion).toBe("still");
});

test("Trace is open while a shown review runs, though the task it reviews ended", () => {
  const tasks = [
    makeLanded("7", 0, 10),
    review("9", "7", "bugs-reviewer", "running", { started_at: writeTime(11) }),
  ];

  expect(isOpen(tasks)).toBe(true);
});

test("Trace is still when the only open span's task is dropped by the filter", () => {
  const open = task("8", "running", { started_at: writeTime(1) });

  expect(isOpen([makeLanded("7", 0, 10), open], "review")).toBe(false);
});

test("Trace is still when the only open task isn't Work and draws no span", () => {
  const stray = review("9", "99", "bugs-reviewer", "running", { started_at: writeTime(1) });

  expect(isOpen([makeLanded("7", 0, 10), stray])).toBe(false);
});

test("Trace is still when the only open task is older than the waterfall keeps", () => {
  const stuck = task("0", "running", { started_at: writeTime(0) });
  const landed = Array.from({ length: 30 }, (_, n) => makeLanded(String(n + 1), n + 1, n + 2));

  expect(isOpen([stuck, ...landed])).toBe(false);
});

test("a group's rows hold its head and children, a collapsed group its head alone", () => {
  const { groups } = trace([
    makeLanded("1", 0, 10, { verify_started_at: writeTime(5) }),
    makeLanded("2", 0, 1),
  ]);

  expect(
    listTraceRows(groups, new Set()).map(({ key, depth, group }) => [key, depth, group]),
  ).toEqual([
    ["task-1", 0, "task-1"],
    ["task-1-0", 1, null],
    ["task-2", 0, null],
  ]);
  expect(listTraceRows(groups, new Set(["task-1"])).map((row) => row.key)).toEqual([
    "task-1",
    "task-2",
  ]);
});

test.each<FlowFilter>(["all", "review"])(
  "Trace under %s is the same with the session's review index passed in as with its own",
  (filter) => {
    const index = buildReviewIndex(REVIEWED);
    const passed = selectFlowTasks(REVIEWED, filter, NOTHING_HELD, index);

    expect(buildTrace(passed, NOTHING_HELD, NOW)).toEqual(traceAt(REVIEWED, filter, NOW));
  },
);

const WINDOWED: TaskState[] = [
  makeLanded("1", 0, 10),
  makeLanded("2", 25, 40),
  makeLanded("3", 45, 55),
  task("4", "running", { started_at: writeTime(50) }),
];

function traceLive(tasks: readonly TaskState[]): Trace {
  return buildTrace(selectFlowTasks(tasks, "all", NOTHING_HELD), NOTHING_HELD, NOW, "live");
}

test("in Live the axis spans the window and the work before it is one history row, first", () => {
  const result = traceLive(WINDOWED);

  expect(result.axis?.start).toBe(NOW - LIVE_WINDOW);
  expect(result.groups.map((group) => group.key)).toEqual(["task-2", "task-3", "task-4"]);
  expect(result.history).toEqual({
    label: "1 landed earlier",
    tasks: [{ id: "1", title: "Task 1" }],
  });
  expect(result.items).toEqual([LANDED_SPOKE, "2", "3", "4"]);
});

test("in Live the cap applies to the tasks left after the history folds out", () => {
  const older = ["h1", "h2", "h3"].map((id, n) => makeLanded(id, n, n + 1));
  const recent = Array.from({ length: 31 }, (_, n) => makeLanded(String(n + 1), 30 + n * 0.5, 50));
  const result = traceLive([...older, ...recent]);

  expect(result.groups.map((group) => group.key)).toEqual(
    recent.slice(1).map((each) => `task-${each.id}`),
  );
  expect(result.leftOut).toBe(`1 earlier task isn't shown; the waterfall keeps the latest 30.`);
  expect(result.history).toEqual({
    label: "3 landed earlier",
    tasks: older.map(({ id }) => ({ id, title: `Task ${id}` })),
  });
});

test("in Live a span that started before the window is clipped to its edge", () => {
  const head = traceLive(WINDOWED).groups[0]?.head;

  expect(head?.start).toBe(NOW - LIVE_WINDOW);
  expect(head?.end).toBe(Date.parse(writeTime(40)));
});

test("in Session all four are groups on an axis from the earliest start, with no history row", () => {
  const result = trace(WINDOWED);

  expect(result.groups.map((group) => group.key)).toEqual(["task-1", "task-2", "task-3", "task-4"]);
  expect(result.axis?.start).toBe(T0);
  expect(result.history).toBeNull();
  expect(result.windowGates).toBeNull();
});

test("in Live an untimed task that landed before the window folds into the history row", () => {
  const result = traceLive([...WINDOWED, task("5", "completed", { ended_at: writeTime(5) })]);

  expect(result.history?.label).toBe("2 landed earlier");
  expect(result.untimed).toBeNull();
});

test("with nothing before the window Live has no history row", () => {
  const result = traceLive(WINDOWED.slice(1));

  expect(result.history).toBeNull();
  expect(result.items).toEqual(["2", "3", "4"]);
});

const FAILED_EARLIER = task("9", "unverified", {
  commit: "9abcdef0123",
  started_at: writeTime(20),
  ended_at: writeTime(29),
});

test("in Live a task whose checks failed before the window keeps its own group", () => {
  const result = traceLive([FAILED_EARLIER]);

  expect(result.groups.map((group) => group.key)).toEqual(["task-9"]);
  expect(result.history).toBeNull();
});

test("in Live only the landed task beside a failed one folds into the history row", () => {
  const result = traceLive([makeLanded("1", 0, 10), FAILED_EARLIER]);

  expect(result.groups.map((group) => group.key)).toEqual(["task-9"]);
  expect(result.history).toEqual({
    label: "1 landed earlier",
    tasks: [{ id: "1", title: "Task 1" }],
  });
});

test("in Session neither a failed nor a landed task before the window folds", () => {
  const result = trace([makeLanded("1", 0, 10), FAILED_EARLIER]);

  expect(result.groups.map((group) => group.key)).toEqual(["task-1", "task-9"]);
  expect(result.history).toBeNull();
});

test("groups come in start order whatever the task order", () => {
  const shuffled = [WINDOWED[3], WINDOWED[2], WINDOWED[0], WINDOWED[1]] as TaskState[];

  expect(trace(shuffled).groups.map((group) => group.key)).toEqual([
    "task-1",
    "task-2",
    "task-3",
    "task-4",
  ]);
});

test("a review group follows its task, even when another task started before the review", () => {
  const tasks = [...REVIEWED, task("8", "running", { started_at: writeTime(5) })];

  expect(trace(tasks).groups.map((group) => group.key)).toEqual(["task-7", "review-7", "task-8"]);
});

test("landed groups first show collapsed and the running one open, in both windows", () => {
  const collapsed = ["task-2", "task-3"];

  expect([...listCollapsed(traceLive(WINDOWED).groups, new Map())]).toEqual(collapsed);
  expect([...listCollapsed(trace(WINDOWED).groups, new Map())]).toEqual(["task-1", ...collapsed]);
});

test("the user's choice for a group wins over how it first shows", () => {
  const { groups } = traceLive(WINDOWED);
  const choices = new Map([
    ["task-2", "open" as const],
    ["task-4", "collapsed" as const],
  ]);

  expect([...listCollapsed(groups, choices)]).toEqual(["task-3", "task-4"]);
});

test("in Live the window's gates list the two landings inside it, every gate all three", () => {
  const result = traceLive(WINDOWED);

  expect(result.windowGates?.map((row) => row.id)).toEqual(["3", "2"]);
  expect(result.gates.map((row) => row.id)).toEqual(["3", "2", "1"]);
});

function traceScenarios(...scenarios: ReturnType<typeof makeScenario>[]): Trace {
  const context = { ...NOTHING_HELD, scenarios: buildScenarioIndex(scenarios) };
  return trace([makeLanded("1", 0, 1), makeLanded("2", 2, 3), makeLanded("3", 4, 5)], context);
}

function listScenarioCells(built: Trace): Record<string, unknown> {
  return Object.fromEntries(built.gates.map((row) => [row.id, row.cells.at(-1)]));
}

test.each<[string, ReturnType<typeof makeScenario>[]]>([
  ["no scenarios", []],
  ["only retired scenarios", [makeScenario(1, "retired", ["1"])]],
])("with %s, Trace shows no Scen. gate", (_, scenarios) => {
  const built = traceScenarios(...scenarios);

  expect(built.columns).toBe(GATE_COLUMNS);
  expect(built.gates.every((row) => row.cells.length === GATE_COLUMNS.length)).toBe(true);
});

test("while scenarios exist, Trace shows a Scen. gate after Merge for each landed task", () => {
  const built = traceScenarios(
    makeScenario(3, "failing", ["1"], { title: "Refunds settle" }),
    makeScenario(4, "passing", ["2"], { title: "Login holds" }),
    makeScenario(5, "waiting", ["2"], { title: "Exports finish", approval: "draft" }),
  );

  expect(built.columns).toEqual([...GATE_COLUMNS, "Scen."]);
  expect(listScenarioCells(built)).toEqual({
    "1": { look: "failed", label: "S3 failing: Refunds settle" },
    "2": { look: "waiting", label: "S4 passing: Login holds\nS5 waiting: Exports finish" },
    "3": { look: "none", label: "Scenarios: none" },
  });
});

test("a landed task whose scenarios all pass shows a passing Scen. gate", () => {
  const built = traceScenarios(makeScenario(3, "passing", ["1"], { title: "Refunds settle" }));

  expect(listScenarioCells(built)["1"]).toEqual({
    look: "passed",
    label: "S3 passing: Refunds settle",
  });
});

test("in Live, the window's gates carry the Scen. gate too", () => {
  const context = {
    ...NOTHING_HELD,
    scenarios: buildScenarioIndex([makeScenario(3, "failing", ["1"])]),
  };
  const tasks = [makeLanded("1", 50, 55)];

  const built = buildTrace(selectFlowTasks(tasks, "all", context), context, NOW, "live");

  expect(built.windowGates?.[0]?.cells.at(-1)).toEqual({
    look: "failed",
    label: "S3 failing: Scenario 3",
  });
});
