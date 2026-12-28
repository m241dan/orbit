import type { TaskState } from "../../protocol";
import { makeProver, makeScenario, NOTHING_HELD, review } from "../../testing/flow";
import { buildReviewIndex } from "../lensStrip";
import type { TaskStatus } from "../tasks";
import { type FlowContext, type FlowFilter, selectFlowTasks } from "./filters";
import {
  buildMetro,
  isDraftStart,
  listMetroStations,
  METRO_STATIONS,
  type Metro,
  type MetroFrame,
  type MetroLine,
  routeBranch,
} from "./metro";
import { LANDED_SPOKE } from "./orbital";
import { buildScenarioIndex } from "./scenarioGate";
import type { FlowStation } from "./stages";
import type { FlowWindow } from "./window";

const EDGE_FADE = 0.4;

const FADE_STEPS = 12;

const FADE_STEP = 150_000;

function task(id: string, status: TaskStatus, extra: Partial<TaskState> = {}): TaskState {
  return { id, status, task: { prompt: `Task ${id}\nmore` }, ...extra };
}

function buildLensFailedWithFindings(...rest: TaskState[]): TaskState[] {
  return [
    task("1", "completed"),
    review("2", "1", "bugs-reviewer", "error", { reason: "agent crashed" }),
    review("3", "1", "fit-reviewer", "completed", {
      findings: [
        { id: "F1", lens: "fit", title: "Wrong layer" },
        { id: "F2", lens: "fit", title: "Stray helper" },
      ],
    }),
    ...rest,
  ];
}

function buildProving(status: TaskStatus, ...rest: TaskState[]): TaskState[] {
  return [
    task("1", "completed"),
    review("2", "1", "bugs-reviewer", "completed", {
      findings: [{ id: "F1", lens: "bugs", title: "Off by one", proof: "pending" }],
    }),
    makeProver("3", "1", "completed"),
    makeProver("4", "1", status),
    ...rest,
  ];
}

function findLine(
  tasks: readonly TaskState[],
  id: string,
  context: FlowContext = NOTHING_HELD,
): MetroLine {
  return buildMetro(selectFlowTasks(tasks, "all", context), context).lines.find(
    (line) => line.id === id,
  ) as MetroLine;
}

function findColumn(station: FlowStation): number {
  return METRO_STATIONS.findIndex((each) => each.station === station);
}

function findPlace(tasks: readonly TaskState[], id: string, context = NOTHING_HELD) {
  const { station, reach, reason, column } = findLine(tasks, id, context);
  return { station, reach, reason: reason?.text ?? null, column };
}

test.each<[string, TaskState[], FlowContext, object]>([
  [
    "a draft task sits drafted at Draft, its line solid there and dotted beyond",
    [task("1", "draft")],
    NOTHING_HELD,
    { station: "draft", reach: "drafted", reason: null, column: 0 },
  ],
  [
    "a queued task waits at Draft",
    [task("1", "pending")],
    NOTHING_HELD,
    { station: "draft", reach: "here", reason: null, column: 0 },
  ],
  [
    "a running task is at Code",
    [task("1", "running")],
    NOTHING_HELD,
    { station: "code", reach: "here", reason: null, column: 1 },
  ],
  [
    "a verifying task is at Checks",
    [task("1", "verifying")],
    NOTHING_HELD,
    { station: "checks", reach: "here", reason: null, column: 2 },
  ],
  [
    "an error before verifying fails at Code with its reason",
    [task("1", "error", { reason: "agent crashed" })],
    NOTHING_HELD,
    { station: "code", reach: "failed", reason: "agent crashed", column: 1 },
  ],
  [
    "an error after verifying started fails at Checks with its reason",
    [task("1", "error", { reason: "unit tests failed", verify_started_at: "2026-12-09T10:00" })],
    NOTHING_HELD,
    { station: "checks", reach: "failed", reason: "unit tests failed", column: 2 },
  ],
  [
    "a task that gave up without a reason fails at Code with an empty reason",
    [task("1", "gave_up")],
    NOTHING_HELD,
    { station: "code", reach: "failed", reason: "", column: 1 },
  ],
  [
    "a completed task waiting to merge is held at Land",
    [task("1", "completed")],
    { ...NOTHING_HELD, waitingToMerge: ["1"] },
    { station: "land", reach: "held", reason: null, column: 3 },
  ],
  [
    "a landed task with no review reaches Done",
    [task("1", "completed")],
    NOTHING_HELD,
    { station: "done", reach: "passed", reason: null, column: 7 },
  ],
  [
    "a landed task with running lenses is at Lenses",
    [task("1", "completed"), review("2", "1", "bugs-reviewer", "running")],
    NOTHING_HELD,
    { station: "lenses", reach: "here", reason: null, column: 4 },
  ],
  [
    "a landed task with a lens waiting is at Lenses",
    [task("1", "completed"), review("2", "1", "bugs-reviewer", "pending")],
    NOTHING_HELD,
    { station: "lenses", reach: "here", reason: null, column: 4 },
  ],
  [
    "a landed task whose clean review ended reaches Done",
    [task("1", "completed"), review("2", "1", "bugs-reviewer", "completed")],
    NOTHING_HELD,
    { station: "done", reach: "passed", reason: null, column: 7 },
  ],
  [
    "a landed task whose findings wait for a merge pass is at Merge pass",
    [
      task("1", "completed"),
      review("2", "1", "bugs-reviewer", "completed", {
        findings: [{ id: "F1", lens: "bugs", title: "Off by one" }],
      }),
    ],
    NOTHING_HELD,
    { station: "merge", reach: "here", reason: null, column: 6 },
  ],
  [
    "a landed task whose merge pass runs is at Merge pass",
    [
      task("1", "completed"),
      review("2", "1", "bugs-reviewer", "completed"),
      review("3", "1", "merger", "running", { origin: "merge-pass" }),
    ],
    NOTHING_HELD,
    { station: "merge", reach: "here", reason: null, column: 6 },
  ],
  [
    "a landed task whose merge pass is done reaches Done",
    [
      task("1", "completed"),
      review("2", "1", "bugs-reviewer", "completed"),
      review("3", "1", "merger", "completed", { origin: "merge-pass" }),
    ],
    NOTHING_HELD,
    { station: "done", reach: "passed", reason: null, column: 7 },
  ],
  [
    "a landed task whose merge pass erred fails at Merge pass with its reason",
    [
      task("1", "completed"),
      review("2", "1", "bugs-reviewer", "completed"),
      review("3", "1", "merger", "error", { origin: "merge-pass", reason: "rebase failed" }),
    ],
    NOTHING_HELD,
    { station: "merge", reach: "failed", reason: "rebase failed", column: 6 },
  ],
  [
    "a landed task whose merge pass was cancelled fails at Merge pass, saying so",
    [
      task("1", "completed"),
      review("2", "1", "bugs-reviewer", "completed"),
      review("3", "1", "merger", "cancelled", { origin: "merge-pass" }),
    ],
    NOTHING_HELD,
    { station: "merge", reach: "failed", reason: "merge pass failed", column: 6 },
  ],
  [
    "a landed task with a failed lens and the rest clean fails at Lenses with its reason",
    [
      task("1", "completed"),
      review("2", "1", "fit-reviewer", "completed"),
      review("3", "1", "bugs-reviewer", "error", { reason: "agent crashed" }),
      review("4", "1", "tests-reviewer", "completed"),
    ],
    NOTHING_HELD,
    { station: "lenses", reach: "failed", reason: "agent crashed", column: 4 },
  ],
  [
    "a landed task with a lens that gave up without a reason fails at Lenses, saying so",
    [task("1", "completed"), review("2", "1", "bugs-reviewer", "gave_up")],
    NOTHING_HELD,
    { station: "lenses", reach: "failed", reason: "lens failed", column: 4 },
  ],
  [
    "a landed task with one lens running and another failed is at Lenses",
    [
      task("1", "completed"),
      review("2", "1", "fit-reviewer", "running"),
      review("3", "1", "bugs-reviewer", "error"),
    ],
    NOTHING_HELD,
    { station: "lenses", reach: "here", reason: null, column: 4 },
  ],
  [
    "a landed task with a failed lens and findings waiting for a merge pass is at Merge pass",
    buildLensFailedWithFindings(),
    NOTHING_HELD,
    { station: "merge", reach: "here", reason: null, column: 6 },
  ],
  [
    "a landed task with a failed lens whose merge pass runs is at Merge pass",
    buildLensFailedWithFindings(review("4", "1", "merger", "running", { origin: "merge-pass" })),
    NOTHING_HELD,
    { station: "merge", reach: "here", reason: null, column: 6 },
  ],
  [
    "a landed task with a failed lens whose merge pass is done reaches Done",
    buildLensFailedWithFindings(review("4", "1", "merger", "completed", { origin: "merge-pass" })),
    NOTHING_HELD,
    { station: "done", reach: "passed", reason: null, column: 7 },
  ],
  [
    "a landed task with a failed lens whose merge pass erred fails at Merge pass",
    buildLensFailedWithFindings(
      review("4", "1", "merger", "error", { origin: "merge-pass", reason: "rebase failed" }),
    ),
    NOTHING_HELD,
    { station: "merge", reach: "failed", reason: "rebase failed", column: 6 },
  ],
  [
    "a landed task whose prover runs is at Prove",
    buildProving("running"),
    NOTHING_HELD,
    { station: "prove", reach: "here", reason: null, column: 5 },
  ],
  [
    "a landed task whose prover waits is at Prove",
    buildProving("pending"),
    NOTHING_HELD,
    { station: "prove", reach: "here", reason: null, column: 5 },
  ],
  [
    "a landed task whose prover runs with its merge pass still waiting is at Prove",
    buildProving("running", review("5", "1", "merger", "pending", { origin: "merge-pass" })),
    NOTHING_HELD,
    { station: "prove", reach: "here", reason: null, column: 5 },
  ],
  [
    "a landed task whose provers are done and merge pass runs is at Merge pass",
    buildProving("completed", review("5", "1", "merger", "running", { origin: "merge-pass" })),
    NOTHING_HELD,
    { station: "merge", reach: "here", reason: null, column: 6 },
  ],
  [
    "a landed task whose prover runs after its merge pass started is at Merge pass",
    buildProving("running", review("5", "1", "merger", "running", { origin: "merge-pass" })),
    NOTHING_HELD,
    { station: "merge", reach: "here", reason: null, column: 6 },
  ],
  [
    "a landed task whose provers are done and merge pass is done reaches Done",
    buildProving("completed", review("5", "1", "merger", "completed", { origin: "merge-pass" })),
    NOTHING_HELD,
    { station: "done", reach: "passed", reason: null, column: 7 },
  ],
])("%s", (_name, tasks, context, expected) => {
  expect(findPlace(tasks, "1", context)).toEqual(expected);
});

test.each<[string, TaskState[], string | null]>([
  ["a failure at Code sits beside the notes", [task("1", "error", { reason: "x" })], "beside"],
  [
    "a failure at Lenses sits below the lens letters",
    [task("1", "completed"), review("2", "1", "bugs-reviewer", "error")],
    "below",
  ],
  [
    "a failure at Merge pass with findings sits below the merge note",
    buildLensFailedWithFindings(review("4", "1", "merger", "error", { origin: "merge-pass" })),
    "below",
  ],
  [
    "a failure at Merge pass without findings sits beside the notes",
    [
      task("1", "completed"),
      review("2", "1", "bugs-reviewer", "completed"),
      review("3", "1", "merger", "error", { origin: "merge-pass" }),
    ],
    "beside",
  ],
  ["a line that didn't fail has no reason", [task("1", "running")], null],
])("%s", (_name, tasks, tier) => {
  expect(findLine(tasks, "1").reason?.tier ?? null).toBe(tier);
});

test("a line carries its id, its title's first line and a stable hue", () => {
  const line = findLine([task("7", "running")], "7");

  expect(line.title).toBe("Task 7");
  expect(line.hue).toBe(findLine([task("7", "draft")], "7").hue);
  expect(line.hue).toBeGreaterThanOrEqual(1);
  expect(line.hue).toBeLessThanOrEqual(6);
});

const REVIEWED: TaskState[] = [
  task("7", "completed"),
  task("8", "running"),
  review("20", "7", "fit-reviewer", "completed"),
  review("21", "7", "bugs-reviewer", "running", {
    findings: [
      { id: "F1", lens: "bugs", title: "Off by one", task: "14" },
      { id: "F2", lens: "bugs", title: "Edge", task: "15" },
    ],
  }),
  task("14", "pending"),
  task("15", "running"),
];

test("a landed task with running lenses carries the strip's letters under Lenses", () => {
  expect(findLine(REVIEWED, "7").lenses).toEqual({ text: "F B", column: findColumn("lenses") });
  expect(findLine(REVIEWED, "8").lenses).toBeNull();
});

test("Merge pass says how many findings its review reported and the fixes filed", () => {
  expect(findLine(REVIEWED, "7").mergeNote).toEqual({
    text: "2 findings → 2 fixes",
    column: findColumn("merge"),
  });
  expect(findLine(REVIEWED, "8").mergeNote).toBeNull();
});

test("one finding and one fix read in the singular", () => {
  const tasks = [
    task("7", "completed"),
    review("21", "7", "bugs-reviewer", "completed", {
      findings: [{ id: "F1", lens: "bugs", title: "Off by one", task: "14" }],
    }),
  ];

  expect(findLine(tasks, "7").mergeNote?.text).toBe("1 finding → 1 fix");
});

test("a clean review has no Merge pass note", () => {
  const tasks = [task("7", "completed"), review("21", "7", "bugs-reviewer", "completed")];

  expect(findLine(tasks, "7").mergeNote).toBeNull();
});

test("a fix filed from task 7's finding branches from 7's Merge pass, labelled with it", () => {
  expect(findLine(REVIEWED, "14").branch).toEqual({
    from: "7",
    row: 0,
    column: 6,
    label: "fix F1",
    lane: 1,
  });
});

test("a fix filed from two of task 7's findings branches from 7's Merge pass, labelled with both", () => {
  const tasks = [
    task("7", "completed"),
    review("21", "7", "bugs-reviewer", "completed", {
      findings: [
        { id: "F1", lens: "bugs", title: "Off by one", task: "14" },
        { id: "F2", lens: "bugs", title: "Edge", task: "14" },
      ],
    }),
    task("14", "pending"),
  ];

  expect(findLine(tasks, "14").branch).toEqual({
    from: "7",
    row: 0,
    column: findColumn("merge"),
    label: "fix F1, F2",
    lane: 0,
  });
});

test("a fix of task 9's checks also filed from task 7's finding branches from 7's Merge pass", () => {
  const tasks = [
    task("7", "completed"),
    task("9", "error"),
    review("21", "7", "bugs-reviewer", "completed", {
      findings: [{ id: "F1", lens: "bugs", title: "Off by one", task: "14" }],
    }),
    task("14", "pending", { fixes: "9" }),
  ];

  expect(findLine(tasks, "14").branch).toEqual({
    from: "7",
    row: 0,
    column: findColumn("merge"),
    label: "fix F1",
    lane: 0,
  });
});

test("a fix of task 9's checks branches from 9's Checks", () => {
  const tasks = [task("8", "running"), task("9", "error"), task("12", "running", { fixes: "9" })];

  expect(findLine(tasks, "12").branch).toEqual({
    from: "9",
    row: 1,
    column: 2,
    label: "fix of checks",
    lane: 0,
  });
});

test("a fix line's track starts at Code, any other line's at Draft", () => {
  expect(findLine(REVIEWED, "14").start).toBe(findColumn("code"));
  expect(findLine(REVIEWED, "8").start).toBe(findColumn("draft"));
});

test("a queued fix line, standing at Draft, has reached Code, where its line starts", () => {
  const line = findLine(REVIEWED, "14");

  expect(line.column).toBe(findColumn("draft"));
  expect(line.reached).toBe(findColumn("code"));
});

test("a line that isn't a fix has reached the column it stands at", () => {
  const line = findLine(REVIEWED, "8");

  expect(line.reached).toBe(line.column);
});

test("a fix line past Code has reached the column it stands at", () => {
  const tasks = [task("8", "running"), task("9", "error"), task("12", "verifying", { fixes: "9" })];
  const line = findLine(tasks, "12");

  expect(line.column).toBeGreaterThan(findColumn("code"));
  expect(line.reached).toBe(line.column);
});

test("only a line whose track starts at Draft starts at Draft", () => {
  expect(isDraftStart(findLine(REVIEWED, "8"))).toBe(true);
  expect(isDraftStart(findLine(REVIEWED, "14"))).toBe(false);
});

test("two fixes from one Merge pass get lanes 1 and 0, the later nearest the column", () => {
  expect([findLine(REVIEWED, "14").branch?.lane, findLine(REVIEWED, "15").branch?.lane]).toEqual([
    1, 0,
  ]);
});

const FRAME: MetroFrame = {
  x: (column) => 64 + column * 150,
  y: (row) => 72 + (row + 0.5) * 84,
  ring: 12,
  notesBottom: 44,
};

function buildConsecutiveFixes(
  first: string,
  firstFix: string,
  second: string,
  secondFix: string,
): TaskState[] {
  return [
    task(first, "completed"),
    task(second, "completed"),
    review("20", first, "bugs-reviewer", "completed", {
      findings: [{ id: "F1", lens: "bugs", title: "Off by one", task: firstFix }],
    }),
    review("21", second, "bugs-reviewer", "completed", {
      findings: [{ id: "F1", lens: "bugs", title: "Edge", task: secondFix }],
    }),
    task(firstFix, "pending"),
    task(secondFix, "pending"),
  ];
}

const OVERLAPPING = buildConsecutiveFixes("7", "14", "8", "15");

test("fixes of two consecutive reviewed tasks get lanes 1 and 0, the later nearest the column", () => {
  expect([
    findLine(OVERLAPPING, "14").branch?.lane,
    findLine(OVERLAPPING, "15").branch?.lane,
  ]).toEqual([1, 0]);
});

test("fixes of two consecutive reviewed tasks run their verticals apart", () => {
  const [first, second] = ["14", "15"].map((id) => {
    const line = findLine(OVERLAPPING, id);
    return routeBranch(line.branch as NonNullable<MetroLine["branch"]>, line.row, FRAME);
  });

  expect(first?.source).not.toBe(second?.source);
});

test("a Merge pass branch and a Checks branch from one task both get lane 0", () => {
  const tasks = [
    task("7", "completed"),
    review("21", "7", "bugs-reviewer", "completed", {
      findings: [{ id: "F1", lens: "bugs", title: "Off by one", task: "14" }],
    }),
    task("14", "pending"),
    task("15", "pending", { fixes: "7" }),
  ];

  expect([findLine(tasks, "14").branch?.lane, findLine(tasks, "15").branch?.lane]).toEqual([0, 0]);
});

test("branches at one column whose verticals don't overlap both get lane 0", () => {
  const tasks = [
    task("7", "completed"),
    review("20", "7", "bugs-reviewer", "completed", {
      findings: [{ id: "F1", lens: "bugs", title: "Off by one", task: "8" }],
    }),
    task("8", "completed"),
    task("9", "completed"),
    review("21", "9", "bugs-reviewer", "completed", {
      findings: [{ id: "F1", lens: "bugs", title: "Edge", task: "10" }],
    }),
    task("10", "pending"),
  ];

  expect([findLine(tasks, "8").branch?.lane, findLine(tasks, "10").branch?.lane]).toEqual([0, 0]);
});

test("a branch overlapping two chained later branches runs outside the outermost of them", () => {
  const tasks = [
    task("7", "completed"),
    task("8", "completed"),
    review("20", "8", "bugs-reviewer", "completed", {
      findings: [{ id: "F1", lens: "bugs", title: "Edge", task: "9" }],
    }),
    task("9", "pending"),
    task("10", "completed"),
    review("21", "7", "bugs-reviewer", "completed", {
      findings: [{ id: "F1", lens: "bugs", title: "Off by one", task: "11" }],
    }),
    task("11", "pending"),
    review("22", "10", "bugs-reviewer", "completed", {
      findings: [{ id: "F1", lens: "bugs", title: "Leak", task: "12" }],
    }),
    task("12", "pending"),
  ];

  expect(["11", "9", "12"].map((id) => findLine(tasks, id).branch?.lane)).toEqual([1, 2, 0]);
});

test("a branch leaving the row where another's vertical ends shares its lane", () => {
  const tasks = [
    task("7", "completed"),
    review("20", "7", "bugs-reviewer", "completed", {
      findings: [{ id: "F1", lens: "bugs", title: "Off by one", task: "8" }],
    }),
    task("8", "completed"),
    review("21", "8", "bugs-reviewer", "completed", {
      findings: [{ id: "F1", lens: "bugs", title: "Edge", task: "9" }],
    }),
    task("9", "pending"),
  ];

  expect([findLine(tasks, "8").branch?.lane, findLine(tasks, "9").branch?.lane]).toEqual([0, 0]);
});

function routeSiblings(frame: MetroFrame) {
  return ["14", "15"].map((id) => {
    const line = findLine(REVIEWED, id);
    return {
      row: line.row,
      route: routeBranch(line.branch as NonNullable<MetroLine["branch"]>, line.row, frame),
    };
  });
}

test("each sibling branch ends at the Code node's top, its verticals apart", () => {
  const routes = routeSiblings(FRAME);

  for (const { row, route } of routes) {
    expect(route.end).toBe(FRAME.x(findColumn("code")));
    expect(route.bottom).toBe(FRAME.y(row) - FRAME.ring);
    expect(route.source).not.toBe(route.end);
    expect(route.path.endsWith(`V${route.bottom}`)).toBe(true);
  }
  expect(routes[0]?.route.source).not.toBe(routes[1]?.route.source);
});

test.each([84, 64])(
  "a branch turns between the row above's notes and the fix row's ring, rows %i apart",
  (gap) => {
    const frame = { ...FRAME, y: (row: number) => 72 + (row + 0.5) * gap };

    for (const { row, route } of routeSiblings(frame)) {
      expect(route.turn).toBeGreaterThan(frame.y(row - 1) + frame.notesBottom);
      expect(route.turn).toBeLessThan(frame.y(row) - frame.ring);
    }
  },
);

test("no branch's vertical runs within the merge note, which starts right of its column", () => {
  const note = FRAME.x(findColumn("merge")) + 10;

  for (const { route } of routeSiblings(FRAME)) {
    expect(route.source).toBeLessThan(note);
    expect(route.end).toBeLessThan(note);
  }
});

test("a fix of a task not drawn has no branch, and a task fixing nothing none", () => {
  const tasks = [task("9", "completed"), task("12", "running", { fixes: "9" })];

  expect(
    buildMetro(selectFlowTasks(tasks, "work", NOTHING_HELD), NOTHING_HELD).lines[0]?.branch,
  ).toBeNull();
  expect(findLine(tasks, "9").branch).toBeNull();
});

test("a fix filed from a task not drawn has no branch", () => {
  expect(
    buildMetro(selectFlowTasks(REVIEWED, "work", NOTHING_HELD), NOTHING_HELD).lines.map(
      (line) => line.branch,
    ),
  ).toEqual([null, null, null]);
});

test("review tasks get no line", () => {
  expect(
    buildMetro(selectFlowTasks(REVIEWED, "all", NOTHING_HELD), NOTHING_HELD).lines.map(
      (line) => line.id,
    ),
  ).toEqual(["7", "8", "14", "15"]);
});

test("the Work filter drops landed lines", () => {
  expect(buildMetro(selectFlowTasks(REVIEWED, "work", NOTHING_HELD), NOTHING_HELD).items).toEqual([
    "8",
    "14",
    "15",
  ]);
});

test("items list the lines' ids top to bottom, each line's row its place", () => {
  const metro = buildMetro(selectFlowTasks(REVIEWED, "all", NOTHING_HELD), NOTHING_HELD);

  expect(metro.items).toEqual(["7", "8", "14", "15"]);
  expect(metro.lines.map((line) => line.row)).toEqual([0, 1, 2, 3]);
  expect(metro).toMatchObject({ columns: 8, rows: 4 });
});

test("with no more lines than the limit nothing is left out", () => {
  const tasks = Array.from({ length: 30 }, (_, n) => task(`${n + 1}`, "running"));
  const metro = buildMetro(selectFlowTasks(tasks, "all", NOTHING_HELD), NOTHING_HELD);

  expect(metro.lines).toHaveLength(30);
  expect(metro.leftOut).toBeNull();
});

test("past the limit the map keeps the latest lines, rows from 0, and says how many are left out", () => {
  const tasks = Array.from({ length: 32 }, (_, n) => task(`${n + 1}`, "running"));
  const metro = buildMetro(selectFlowTasks(tasks, "all", NOTHING_HELD), NOTHING_HELD);

  expect(metro.items).toEqual(tasks.slice(2).map((each) => each.id));
  expect(metro.lines.map((line) => line.row)).toEqual(tasks.slice(2).map((_, row) => row));
  expect(metro.rows).toBe(30);
  expect(metro.leftOut).toBe(`2 earlier tasks aren't shown; Metro keeps the latest 30.`);
});

test("one earlier task left out reads in the singular, and a fix of it has no branch", () => {
  const tasks = [
    task("1", "error"),
    ...Array.from({ length: 29 }, (_, n) => task(`${n + 2}`, "running")),
    task("99", "running", { fixes: "1" }),
  ];
  const metro = buildMetro(selectFlowTasks(tasks, "all", NOTHING_HELD), NOTHING_HELD);

  expect(metro.leftOut).toBe(`1 earlier task isn't shown; Metro keeps the latest 30.`);
  expect(metro.lines.at(-1)?.branch).toBeNull();
});

test("one verifying task makes the checks busy", () => {
  expect(
    buildMetro(selectFlowTasks([task("1", "verifying")], "all", NOTHING_HELD), NOTHING_HELD).chips
      .checks.text,
  ).toBe("checks busy");
});

test("with no task verifying the checks are free and no reviews run", () => {
  expect(
    buildMetro(selectFlowTasks([task("1", "running")], "all", NOTHING_HELD), NOTHING_HELD).chips,
  ).toEqual({
    checks: { text: "checks free", column: findColumn("checks") },
    reviews: { text: "0 reviews running", column: findColumn("lenses") },
  });
});

test("two running review tasks make 2 reviews running", () => {
  const tasks = [
    task("1", "completed"),
    review("2", "1", "bugs-reviewer", "running"),
    review("3", "1", "fit-reviewer", "verifying"),
    review("4", "1", "tests-reviewer", "completed"),
  ];

  expect(
    buildMetro(selectFlowTasks(tasks, "all", NOTHING_HELD), NOTHING_HELD).chips.reviews.text,
  ).toBe("2 reviews running");
});

test.each<FlowFilter>(["all", "review"])(
  "Metro under %s is the same with the session's review index passed in as with its own",
  (filter) => {
    const index = buildReviewIndex(REVIEWED);

    expect(
      buildMetro(selectFlowTasks(REVIEWED, filter, NOTHING_HELD, index), NOTHING_HELD),
    ).toEqual(buildMetro(selectFlowTasks(REVIEWED, filter, NOTHING_HELD), NOTHING_HELD));
  },
);

const NOW = Date.UTC(2026, 11, 10, 12);

function writeAgo(minutes: number): string {
  return new Date(NOW - minutes * 60_000).toISOString();
}

const AGED: TaskState[] = [
  task("1", "completed", { started_at: writeAgo(60), ended_at: writeAgo(50) }),
  task("2", "completed", { started_at: writeAgo(20), ended_at: writeAgo(10) }),
  task("3", "running", { started_at: writeAgo(5) }),
  task("4", "pending"),
];

function buildAt(
  tasks: readonly TaskState[],
  window: FlowWindow,
  context: FlowContext = NOTHING_HELD,
): Metro {
  return buildMetro(selectFlowTasks(tasks, "all", context), context, window, NOW);
}

test("in Live the lines run by last activity, a queued one first, history folding into the stub", () => {
  const metro = buildAt(AGED, "live");

  expect(metro.items).toEqual(["4", "3", "2", LANDED_SPOKE]);
  expect(metro.lines.map((line) => line.row)).toEqual([0, 1, 2]);
  expect(metro.rows).toBe(3);
  expect(metro.history).toEqual({
    label: "1 landed earlier",
    tasks: [{ id: "1", title: "Task 1" }],
  });
});

test("in Live a recent line fades and a line in flight is drawn at full strength", () => {
  const fades = new Map(buildAt(AGED, "live").lines.map((line) => [line.id, line.fade]));

  expect(fades.get("2")).toBeLessThan(1);
  expect(fades.get("3")).toBe(1);
  expect(fades.get("4")).toBe(1);
});

function readStepFade(step: number): number {
  return 1 - ((1 - EDGE_FADE) * step) / (FADE_STEPS - 1);
}

test("in Live a recent line fades in steps, from full just after it ends to the edge's fade", () => {
  const steps = Array.from({ length: FADE_STEPS }, (_, step) => readStepFade(step));
  const ages = [0.1, 1, 4, 7.3, 11, 16.2, 22, 28.9, 30];
  const tasks = ages.map((minutes, at) =>
    task(`${at + 1}`, "completed", { started_at: writeAgo(40), ended_at: writeAgo(minutes) }),
  );
  const fades = new Map(buildAt(tasks, "live").lines.map((line) => [line.id, line.fade]));

  expect([...fades.values()].every((fade) => steps.includes(fade))).toBe(true);
  expect(fades.get("1")).toBe(1);
  expect(fades.get("9")).toBe(EDGE_FADE);
});

const SPREAD: TaskState[] = Array.from({ length: 30 }, (_, at) =>
  task(`${at + 1}`, "completed", {
    started_at: writeAgo(40),
    ended_at: writeAgo((12 + 51 * at) / 60),
  }),
);

function readFades(tasks: readonly TaskState[], now: number): Map<string, number> {
  const metro = buildMetro(selectFlowTasks(tasks, "all", NOTHING_HELD), NOTHING_HELD, "live", now);
  return new Map(metro.lines.map((line) => [line.id, line.fade]));
}

test.each<[string, number]>([
  ["on a step's start", NOW],
  ["off a step's start", NOW + 70_000],
])("in Live a line ended near the window's edge is drawn at the edge's fade, %s", (_, now) => {
  const endedBefore = (minutes: number) => new Date(now - minutes * 60_000).toISOString();
  const near = [
    task("1", "completed", { started_at: writeAgo(40), ended_at: endedBefore(29.9) }),
    task("2", "completed", { started_at: writeAgo(40), ended_at: endedBefore(0.1) }),
  ];
  const fades = readFades(near, now);

  expect(fades.get("1")).toBe(EDGE_FADE);
  expect(fades.get("2")).toBe(1);
});

test("in Live every recent line keeps its fade on each tick within a step, however spread their ends", () => {
  const first = readFades(SPREAD, NOW);
  const ticks = Array.from({ length: FADE_STEP / 5_000 }, (_, at) => NOW + at * 5_000);

  expect(first.size).toBe(30);
  expect(ticks.map((now) => readFades(SPREAD, now))).toEqual(ticks.map(() => first));
});

test("in Live every recent line fades a step as the clock crosses a step's end", () => {
  const before = readFades(SPREAD, NOW + FADE_STEP - 1);
  const after = readFades(SPREAD, NOW + FADE_STEP);
  const fainter = new Map(
    [...before].map(([id, fade]) => [id, fade - (1 - EDGE_FADE) / (FADE_STEPS - 1)]),
  );

  expect([...after].map(([id, fade]) => [id, fade])).toEqual(
    [...fainter].map(([id, fade]) => [id, expect.closeTo(fade, 10)]),
  );
});

test("in Live two lines ending at different moments within one step fade on the same tick", () => {
  const pair = [
    task("1", "completed", { started_at: writeAgo(40), ended_at: writeAgo(140 / 60) }),
    task("2", "completed", { started_at: writeAgo(40), ended_at: writeAgo(50 / 60) }),
  ];
  const ticks = Array.from({ length: (3 * FADE_STEP) / 5_000 }, (_, at) => NOW + at * 5_000);
  const fades = ticks.map((now) => readFades(pair, now));

  expect(fades.every((each) => each.get("1") === each.get("2"))).toBe(true);
  expect(fades.map((each) => each.get("1"))).toEqual(
    ticks.map((now) => readStepFade(Math.floor((now - NOW) / FADE_STEP))),
  );
});

test("in Session the lines run in task order, at full strength, with no stub", () => {
  const metro = buildAt(AGED, "session");

  expect(metro.items).toEqual(["1", "2", "3", "4"]);
  expect(metro.lines.map((line) => line.fade)).toEqual([1, 1, 1, 1]);
  expect(metro.history).toBeNull();
});

test("in Live, a task held at Land long after it ended keeps its line at full strength", () => {
  const held = [task("1", "completed", { ended_at: writeAgo(50) })];
  const metro = buildAt(held, "live", { ...NOTHING_HELD, waitingToMerge: ["1"] });

  expect(metro.items).toEqual(["1"]);
  expect(metro.lines[0]?.fade).toBe(1);
  expect(metro.history).toBeNull();
});

test("in Live, a task failed before the window keeps its line, below newer work", () => {
  const tasks = [
    task("1", "error", { ended_at: writeAgo(50) }),
    task("2", "running", { started_at: writeAgo(5) }),
  ];

  expect(buildAt(tasks, "live").items).toEqual(["2", "1"]);
});

test("in Live, tasks last active at the same time run newest task first", () => {
  const tasks = [
    task("1", "running", { started_at: writeAgo(5) }),
    task("2", "running", { started_at: writeAgo(5) }),
  ];

  expect(buildAt(tasks, "live").items).toEqual(["2", "1"]);
});

test("in Live past the limit the map keeps the latest active lines and says how many are left out", () => {
  const tasks = Array.from({ length: 32 }, (_, n) =>
    task(`${n + 1}`, "running", { started_at: writeAgo(n + 1) }),
  );
  const metro = buildAt(tasks, "live");

  expect(metro.items).toEqual(tasks.slice(0, 30).map((each) => each.id));
  expect(metro.leftOut).toBe(`2 earlier tasks aren't shown; Metro keeps the latest 30.`);
});

const RISING: TaskState[] = [
  task("7", "completed", { ended_at: writeAgo(20) }),
  review("20", "7", "bugs-reviewer", "completed", {
    ended_at: writeAgo(19),
    findings: [
      { id: "F1", lens: "bugs", title: "Off by one", task: "14" },
      { id: "F2", lens: "bugs", title: "Edge", task: "15" },
    ],
  }),
  task("14", "running", { started_at: writeAgo(5) }),
  task("15", "running", { started_at: writeAgo(3) }),
];

test("in Live fixes run above the line they branch from, the earlier-turning outside", () => {
  const metro = buildAt(RISING, "live");
  const lanes = new Map(metro.lines.map((line) => [line.id, line.branch?.lane]));

  expect(metro.items).toEqual(["15", "14", "7"]);
  expect([lanes.get("15"), lanes.get("14")]).toEqual([0, 1]);
});

test("a rising branch runs up from its source's node into the fix's Code node from below", () => {
  const line = buildAt(RISING, "live").lines.find((each) => each.id === "14") as MetroLine;
  const route = routeBranch(line.branch as NonNullable<MetroLine["branch"]>, line.row, FRAME);

  expect(route.top).toBe(FRAME.y(2) - FRAME.ring);
  expect(route.bottom).toBe(FRAME.y(1) + FRAME.ring);
  expect(route.turn).toBeGreaterThan(FRAME.y(1) + FRAME.notesBottom);
  expect(route.turn).toBeLessThan(FRAME.y(2) - FRAME.ring);
  expect(route.end).toBe(FRAME.x(findColumn("code")));
  expect(route.path.endsWith(`V${route.bottom}`)).toBe(true);
});

test("a line carries its task's start and end, and the map the window and time it was built in", () => {
  const tasks = [
    task("7", "completed", {
      started_at: "2026-12-10T11:40:00Z",
      ended_at: "2026-12-10T11:55:00Z",
    }),
    task("8", "pending"),
  ];
  const now = Date.parse("2026-12-10T12:00:00Z");
  const metro = buildMetro(selectFlowTasks(tasks, "all", NOTHING_HELD), NOTHING_HELD, "live", now);
  const times = (id: string) => {
    const line = metro.lines.find((each) => each.id === id);
    return [line?.started, line?.ended];
  };

  expect(times("7")).toEqual([
    Date.parse("2026-12-10T11:40:00Z"),
    Date.parse("2026-12-10T11:55:00Z"),
  ]);
  expect(times("8")).toEqual([null, null]);
  expect(metro.window).toBe("live");
});

const REVIEWED_LANDED: readonly TaskState[] = [
  task("1", "completed", { commit: "abc1234" }),
  review("2", "1", "bugs-reviewer", "completed"),
];

function buildScenarioContext(...scenarios: ReturnType<typeof makeScenario>[]): FlowContext {
  return { ...NOTHING_HELD, scenarios: buildScenarioIndex(scenarios) };
}

function buildScenarioMetro(context: FlowContext): Metro {
  return buildMetro(selectFlowTasks(REVIEWED_LANDED, "all", context), context);
}

test("a landed, reviewed task whose scenario waits stands at Scenarios, here", () => {
  const metro = buildScenarioMetro(buildScenarioContext(makeScenario(3, "waiting", ["1"])));

  expect(metro.lines[0]).toMatchObject({ station: "scenarios", reach: "here", reason: null });
  expect(metro.stations[metro.lines[0]?.column ?? -1]?.label).toBe("Scenarios");
});

test("a landed, reviewed task whose scenario fails is failed at Scenarios with scenario failing", () => {
  const context = buildScenarioContext(makeScenario(3, "failing", ["1"]));

  expect(findPlace(REVIEWED_LANDED, "1", context)).toEqual({
    station: "scenarios",
    reach: "failed",
    reason: "scenario failing",
    column: 7,
  });
});

test("a landed, reviewed task whose scenarios pass reaches Done, past Scenarios", () => {
  const context = buildScenarioContext(makeScenario(3, "passing", ["1"]));

  expect(findPlace(REVIEWED_LANDED, "1", context)).toEqual({
    station: "done",
    reach: "passed",
    reason: null,
    column: 8,
  });
});

test("a landed task no scenario needs reaches Done while the session has scenarios", () => {
  const context = buildScenarioContext(makeScenario(3, "failing", ["9"]));

  expect(findPlace(REVIEWED_LANDED, "1", context)).toMatchObject({ station: "done", column: 8 });
});

test("a task held at Merge pass stays there whatever its scenario says", () => {
  const tasks = [
    task("1", "completed"),
    review("2", "1", "bugs-reviewer", "completed", {
      findings: [{ id: "F1", lens: "bugs", title: "Off by one" }],
    }),
  ];
  const context = buildScenarioContext(makeScenario(3, "failing", ["1"]));

  expect(findPlace(tasks, "1", context)).toMatchObject({ station: "merge", reach: "here" });
});

test("the Scenarios column stands between Merge pass and Done while scenarios exist", () => {
  const metro = buildScenarioMetro(buildScenarioContext(makeScenario(3, "waiting", ["1"])));

  expect(metro.stations.map(({ label }) => label)).toEqual([
    "Draft",
    "Code",
    "Checks",
    "Land",
    "Lenses",
    "Prove",
    "Merge pass",
    "Scenarios",
    "Done",
  ]);
  expect(metro.columns).toBe(9);
});

test.each<[string, FlowContext]>([
  ["no scenarios", NOTHING_HELD],
  ["only retired scenarios", buildScenarioContext(makeScenario(3, "retired", ["1"]))],
])("a session with %s draws no Scenarios column", (_, context) => {
  const metro = buildScenarioMetro(context);

  expect(metro.stations).toBe(METRO_STATIONS);
  expect(metro.columns).toBe(8);
  expect(metro.lines[0]).toMatchObject({ station: "done", column: 7 });
  expect(listMetroStations(context.scenarios)).toBe(METRO_STATIONS);
});
