/** The Orbital tab's view model: its spokes, the rings they reach, agents, arcs and the fold. */

import type { TaskState } from "../../protocol";
import { buildReviewIndex } from "../lensStrip";
import type { TaskStatus } from "../tasks";
import { type FlowContext, type FlowFilter, selectFlowTasks } from "./filters";
import type { AreaSize, ViewBox } from "./framing";
import { ORBITAL_LABEL_CHARS } from "./labels";
import {
  ARC_BULGE,
  anchorLabel,
  buildOrbital,
  CORE_RADIUS,
  DIAL_END,
  findArcSector,
  findBend,
  findClearAngle,
  findClearCentre,
  findLegendBox,
  fitRingLabels,
  GUIDE_OVERRUN,
  LABEL_GAP,
  LANDED_LEAST_SHARE,
  LANDED_SPOKE,
  type LabelledSpoke,
  LEAST_GAP,
  LEGEND_INSET,
  layOrbitalArea,
  listPasses,
  MIN_RADIUS,
  measureLabelBoxes,
  measureRingLabel,
  measureRingLabelAngle,
  ORBITAL_RINGS,
  type Orbital,
  type OrbitalSpoke,
  OUTER_RADIUS,
  placeLegend,
  placeSpokeLabel,
  SPOKE_MARGIN,
  wordCoreCount,
} from "./orbital";

const NOTHING_HELD: FlowContext = {
  waitingToMerge: [],
  mergeHolds: [],
  heldAgents: [],
  agentTasks: new Map(),
};

/** Task `id` at `status`, with `extra` fields. */
function task(id: string, status: TaskStatus, extra: Partial<TaskState> = {}): TaskState {
  return { id, status, task: { prompt: `Task ${id}\nmore` }, ...extra };
}

/** A review task `id` of the task `reviewed` in `role`, at `status`, with `extra` fields. */
function review(
  id: string,
  reviewed: string,
  role: string,
  status: TaskStatus,
  extra: Partial<TaskState> = {},
): TaskState {
  return task(id, status, {
    queued_as: "review",
    reviewed: [reviewed],
    task: { prompt: "Review", role },
    ...extra,
  });
}

/** The Orbital drawing of `tasks` under `context`, filtering nothing. */
function draw(tasks: readonly TaskState[], context: FlowContext = NOTHING_HELD): Orbital {
  return buildOrbital(selectFlowTasks(tasks, "all", context), context);
}

/** The spoke of `id` in the drawing of `tasks` under `context`. */
function findSpoke(
  tasks: readonly TaskState[],
  id: string,
  context: FlowContext = NOTHING_HELD,
): OrbitalSpoke {
  return draw(tasks, context).spokes.find((spoke) => spoke.id === id) as OrbitalSpoke;
}

/** `count` tasks at `status`, numbered from `from`. */
function listTasks(count: number, status: TaskStatus, from = 1): TaskState[] {
  return Array.from({ length: count }, (_, at) => task(String(from + at), status));
}

test("three tasks give three spokes 120° apart from the top", () => {
  const orbital = draw([task("1", "running"), task("2", "running"), task("3", "running")]);

  expect(orbital.spokes.map((spoke) => spoke.angle)).toEqual([0, 120, 240]);
  expect(orbital.count).toBe(3);
});

test.each<[string, TaskState[], string, object]>([
  ["a queued task reaches no ring yet", [task("1", "pending")], "1", { ring: null }],
  ["a running task reaches Code", [task("1", "running")], "1", { ring: "code" }],
  ["a verifying task reaches Verify", [task("1", "verifying")], "1", { ring: "verify" }],
  [
    "a landed task with lenses running reaches Lenses",
    [task("1", "completed"), review("2", "1", "bugs-reviewer", "running")],
    "1",
    { ring: "lenses", outcome: "open" },
  ],
  [
    "a landed task with findings reaches Merge pass",
    [
      task("1", "completed"),
      review("2", "1", "bugs-reviewer", "completed", {
        findings: [{ id: "F1", lens: "bugs", title: "Off by one" }],
      }),
    ],
    "1",
    { ring: "merge", outcome: "open" },
  ],
  [
    "a landed task with no review reaches Merge pass, landed",
    [task("1", "completed")],
    "1",
    { ring: "merge", outcome: "landed" },
  ],
  [
    "an error task is marked failed at Code",
    [task("1", "error")],
    "1",
    { ring: "code", outcome: "failed" },
  ],
  [
    "a task that failed its checks is marked failed at Verify",
    [task("1", "error", { verify_started_at: "2026-12-09T10:00:00Z" })],
    "1",
    { ring: "verify", outcome: "failed" },
  ],
])("%s", (_, tasks, id, expected) => {
  expect(findSpoke(tasks, id)).toMatchObject(expected);
});

test("a task waiting to merge reaches Verify, held there", () => {
  const context = { ...NOTHING_HELD, waitingToMerge: ["1"] };

  expect(findSpoke([task("1", "completed")], "1", context)).toMatchObject({
    ring: "verify",
    outcome: "open",
  });
});

test("a spoke reaching no ring ends at the core, and one reaching a ring at its radius", () => {
  const orbital = draw([task("1", "pending"), task("2", "verifying")]);

  expect(orbital.spokes.map((spoke) => spoke.radius)).toEqual([CORE_RADIUS, 0.5]);
});

test("a spoke is labelled with its task's id and title, a fix noted `fix`", () => {
  const orbital = draw([task("7", "completed"), task("8", "running", { fixes: "7" })]);

  expect(orbital.spokes.map(({ label, note }) => ({ label, note }))).toEqual([
    { label: "#7 Task 7", note: null },
    { label: "#8 Task 8", note: "fix" },
  ]);
});

test("review tasks draw no spoke", () => {
  const orbital = draw([task("1", "completed"), review("2", "1", "bugs-reviewer", "running")]);

  expect(orbital.items).toEqual(["1"]);
});

test("an agent running on task 8's checks is a dot on 8's spoke at Verify", () => {
  const context = { ...NOTHING_HELD, agentTasks: new Map([["agent-3", "8"]]) };

  const orbital = draw([task("7", "running"), task("8", "verifying")], context);

  expect(orbital.agents).toEqual([
    { agent: "agent-3", spoke: "8", ring: "verify", at: { angle: 180, radius: 0.5 } },
  ]);
});

test("an agent on a queued task is a dot at Code", () => {
  const context = { ...NOTHING_HELD, agentTasks: new Map([["agent-1", "1"]]) };

  expect(draw([task("1", "pending")], context).agents[0]?.ring).toBe("code");
});

test.each<[string, Partial<TaskState>, string]>([
  ["a lens's agent sits on the reviewed task's spoke at Lenses", {}, "lenses"],
  ["a merge pass's agent sits at Merge pass", { origin: "merge-pass" }, "merge"],
])("%s", (_, extra, ring) => {
  const context = { ...NOTHING_HELD, agentTasks: new Map([["bugs-rev", "2"]]) };
  const tasks = [task("1", "completed"), review("2", "1", "bugs-reviewer", "running", extra)];

  expect(draw(tasks, context).agents).toEqual([
    { agent: "bugs-rev", spoke: "1", ring, at: { angle: 0, radius: ring === "merge" ? 0.9 : 0.7 } },
  ]);
});

test("an agent whose task draws no spoke, or isn't the session's, draws no dot", () => {
  const context = {
    ...NOTHING_HELD,
    agentTasks: new Map([
      ["planner", "99"],
      ["stray", "3"],
    ]),
  };
  const tasks = [task("1", "running"), review("3", "42", "bugs-reviewer", "running")];

  expect(draw(tasks, context).agents).toEqual([]);
});

test("a fix filed from 7's finding draws an arc from 7's Merge pass to its own Code", () => {
  const tasks = [
    task("7", "completed"),
    review("9", "7", "security-reviewer", "completed", {
      findings: [{ id: "F1", lens: "security", title: "Clock steps back", task: "14" }],
    }),
    task("14", "running"),
  ];

  const orbital = draw(tasks);

  expect(orbital.arcs).toEqual([
    {
      fix: "14",
      from: "7",
      to: "14",
      start: { angle: 0, radius: 0.9 },
      end: { angle: 180, radius: 0.3 },
    },
  ]);
  expect(findSpoke(tasks, "14").note).toBe("fix");
});

test("a fix whose reviewed task the filter drops draws no arc", () => {
  const tasks = [
    task("7", "completed"),
    review("9", "7", "security-reviewer", "completed", {
      findings: [{ id: "F1", lens: "security", title: "Clock steps back", task: "14" }],
    }),
    task("14", "running"),
  ];

  expect(buildOrbital(selectFlowTasks(tasks, "work", NOTHING_HELD), NOTHING_HELD).arcs).toEqual([]);
});

test("18 tasks with 10 landed give 8 spokes plus one `10 landed`, at the top", () => {
  const tasks = [...listTasks(10, "completed"), ...listTasks(8, "running", 11)];

  const orbital = draw(tasks);

  expect(orbital.spokes).toHaveLength(9);
  expect(orbital.spokes[0]).toMatchObject({
    id: LANDED_SPOKE,
    label: "10 landed",
    angle: 0,
    ring: "merge",
    outcome: "landed",
  });
  expect(orbital.folded.map((each) => each.id)).toEqual(
    listTasks(10, "completed").map((t) => t.id),
  );
  expect(orbital.folded[0]?.title).toBe("Task 1");
  expect(orbital.count).toBe(18);
});

test("400 tasks with 350 landed among them fold exactly the landed ones, in task order", () => {
  const tasks = Array.from({ length: 400 }, (_, at) =>
    task(String(at + 1), at % 8 === 0 ? "running" : "completed"),
  );
  const landed = tasks.filter((each) => each.status === "completed").map((each) => each.id);

  const orbital = draw(tasks);

  expect(landed).toHaveLength(350);
  expect(orbital.folded.map((each) => each.id)).toEqual(landed);
  expect(orbital.spokes[0]?.label).toBe("350 landed");
  expect(orbital.items.slice(1)).toEqual(
    tasks.filter((each) => each.status === "running").map((each) => each.id),
  );
});

test("15 tasks give 15 spokes, none folded", () => {
  const orbital = draw([...listTasks(10, "completed"), ...listTasks(5, "running", 11)]);

  expect(orbital.spokes).toHaveLength(15);
  expect(orbital.folded).toEqual([]);
});

test("over 15 tasks with none landed, nothing folds", () => {
  expect(draw(listTasks(16, "running")).spokes).toHaveLength(16);
});

const NOW = Date.parse("2026-12-10T12:00:00Z");

/** `count` landed tasks from `from`, each ended `minutes` before `NOW`. */
function listEnded(count: number, minutes: number, from = 1): TaskState[] {
  const ended_at = new Date(NOW - minutes * 60_000).toISOString();
  return listTasks(count, "completed", from).map((each) => ({ ...each, ended_at }));
}

/** The Orbital drawing of `tasks` in Live at `NOW`, filtering nothing. */
function drawLive(tasks: readonly TaskState[]): Orbital {
  return buildOrbital(selectFlowTasks(tasks, "all", NOTHING_HELD), NOTHING_HELD, "live", NOW);
}

test("in Live, three tasks that landed before the window fold into `3 landed earlier`", () => {
  const tasks = [...listEnded(3, 40), ...listEnded(1, 10, 4), task("5", "running")];

  const orbital = drawLive(tasks);

  expect(orbital.spokes[0]).toMatchObject({ id: LANDED_SPOKE, label: "3 landed earlier" });
  expect(orbital.folded.map((each) => each.id)).toEqual(["1", "2", "3"]);
  expect(orbital.items).toEqual([LANDED_SPOKE, "4", "5"]);
});

test("in Session, tasks that landed before the window are spokes as before", () => {
  const tasks = [...listEnded(3, 40), task("4", "running")];

  const orbital = draw(tasks);

  expect(orbital.items).toEqual(["1", "2", "3", "4"]);
  expect(orbital.folded).toEqual([]);
});

test("in Live, nothing ended before the window folds nothing under the cap", () => {
  expect(drawLive([...listEnded(3, 10), task("4", "running")]).folded).toEqual([]);
});

test("in Live, past the cap after history folds, recent landed tasks fold in too", () => {
  const tasks = [...listEnded(2, 40), ...listEnded(10, 5, 3), ...listTasks(8, "running", 13)];

  const orbital = drawLive(tasks);

  expect(orbital.spokes).toHaveLength(9);
  expect(orbital.spokes[0]?.label).toBe("12 landed earlier");
  expect(orbital.folded).toHaveLength(12);
});

/** `item`, ended `minutes` before `NOW`. */
function endAgo(item: TaskState, minutes: number): TaskState {
  return { ...item, ended_at: new Date(NOW - minutes * 60_000).toISOString() };
}

test.each<[string, TaskState[]]>([
  ["failed its checks", [task("1", "error", { verify_started_at: "2026-12-10T11:00:00Z" })]],
  [
    "failed at Lenses",
    [task("1", "completed"), review("2", "1", "bugs-reviewer", "error", { reason: "crashed" })],
  ],
  [
    "failed its merge pass",
    [
      task("1", "completed"),
      review("2", "1", "bugs-reviewer", "completed"),
      review("3", "1", "merger", "error", { origin: "merge-pass", reason: "rebase failed" }),
    ],
  ],
])("in Live, a task that %s before the window keeps its failed spoke", (_, failed) => {
  const [first, ...reviews] = failed;
  const tasks = [endAgo(first as TaskState, 31), ...reviews, ...listEnded(2, 31, 5)];

  const orbital = drawLive(tasks);

  expect(orbital.spokes.find((spoke) => spoke.id === "1")).toMatchObject({ outcome: "failed" });
  expect(orbital.folded.map((each) => each.id)).toEqual(["5", "6"]);
  expect(orbital.spokes[0]).toMatchObject({ id: LANDED_SPOKE, label: "2 landed earlier" });
});

test("in Live, a task that landed 31 minutes ago folds into `1 landed earlier`", () => {
  const orbital = drawLive(listEnded(1, 31));

  expect(orbital.spokes).toEqual([
    expect.objectContaining({ id: LANDED_SPOKE, label: "1 landed earlier", outcome: "landed" }),
  ]);
});

test("in Live, a task held at Land long after it ended keeps its spoke", () => {
  const context = { ...NOTHING_HELD, waitingToMerge: ["1"] };
  const tasks = listEnded(1, 40);

  const orbital = buildOrbital(selectFlowTasks(tasks, "all", context), context, "live", NOW);

  expect(orbital.items).toEqual(["1"]);
});

/** The time `minutes` before `NOW`, as a task carries it. */
function writeAgo(minutes: number): string {
  return new Date(NOW - minutes * 60_000).toISOString();
}

/** Running task `id`, started `minutes` before `NOW`. */
function startAgo(id: string, minutes: number): TaskState {
  return task(id, "running", { started_at: writeAgo(minutes) });
}

/** The angles of `orbital`'s spokes, by id. */
function mapAngles(orbital: Orbital): ReadonlyMap<string, number> {
  return new Map(orbital.spokes.map((spoke) => [spoke.id, spoke.angle]));
}

test("in Live, a task started 3 minutes ago sits at a smaller angle than one started 20 ago", () => {
  const angles = mapAngles(drawLive([startAgo("1", 20), startAgo("2", 3)]));

  expect(angles.get("2")).toBeLessThan(angles.get("1") as number);
  expect(angles.get("1")).toBeCloseTo((20 / 30) * DIAL_END);
});

test("in Live, adding a task started now leaves the other spokes' angles unchanged", () => {
  const before = [startAgo("1", 20), startAgo("2", 3), task("3", "pending")];

  const was = mapAngles(drawLive(before));
  const is = mapAngles(drawLive([...before, startAgo("4", 0)]));

  expect(is.get("4")).toBe(0);
  expect([...was].map(([id]) => is.get(id))).toEqual([...was.values()]);
});

test("in Live, two tasks started the same second end up at least the least gap apart", () => {
  const angles = mapAngles(drawLive([startAgo("1", 10), startAgo("2", 10)]));

  expect(
    Math.abs((angles.get("1") as number) - (angles.get("2") as number)),
  ).toBeGreaterThanOrEqual(LEAST_GAP);
  expect(angles.get("2")).toBeLessThan(angles.get("1") as number);
});

test("in Live, unstarted tasks sit just before the top, the newest nearest it", () => {
  const angles = mapAngles(drawLive([task("1", "pending"), task("2", "draft"), startAgo("3", 5)]));

  expect(angles.get("2")).toBeGreaterThan(270);
  expect(angles.get("2")).toBeLessThan(360);
  expect(angles.get("1")).toBeGreaterThan(270);
  expect(angles.get("1")).toBeLessThan(angles.get("2") as number);
});

test("in Live, many unstarted tasks still sit within a quarter turn before the top", () => {
  const angles = drawLive(listTasks(15, "pending")).spokes.map((spoke) => spoke.angle);

  expect(Math.min(...angles)).toBeGreaterThan(270);
  expect(Math.max(...angles)).toBeLessThan(360);
});

test("in Live, a start older than the window sits at the dial's end", () => {
  expect(mapAngles(drawLive([startAgo("1", 45)])).get("1")).toBe(DIAL_END);
});

test("in Live, starts older than the window sit just before the landed spoke, a gap apart", () => {
  const orbital = drawLive([startAgo("1", 45), startAgo("2", 50), ...listEnded(1, 40, 3)]);
  const angles = mapAngles(orbital);

  expect(angles.get(LANDED_SPOKE)).toBe(DIAL_END);
  expect(angles.get("2")).toBe(DIAL_END - LEAST_GAP);
  expect(angles.get("1")).toBe(DIAL_END - 2 * LEAST_GAP);
  expect(orbital.items).toEqual(["1", "2", LANDED_SPOKE]);
});

test("in Live, too many old starts to fit share the dial evenly, the last at its end", () => {
  const tasks = Array.from({ length: 50 }, (_, at) => startAgo(String(at + 1), 45));

  const angles = drawLive(tasks).spokes.map((spoke) => spoke.angle);
  const gaps = angles.slice(1).map((angle, at) => angle - (angles[at] as number));

  expect(gaps[0]).toBeLessThan(LEAST_GAP);
  for (const gap of gaps) {
    expect(gap).toBeCloseTo(gaps[0] as number);
  }
  expect(angles.at(-1)).toBe(DIAL_END);
  expect(Math.min(...angles)).toBeGreaterThanOrEqual(0);
});

test("in Live, the landed spoke and old starts stop short of a wide unstarted fan", () => {
  const tasks = [...listTasks(15, "pending"), startAgo("16", 45), ...listEnded(1, 40, 17)];

  const orbital = drawLive(tasks);
  const angles = mapAngles(orbital);
  const firstUnstarted = Math.min(
    ...listTasks(15, "pending").map((each) => angles.get(each.id) as number),
  );

  expect(firstUnstarted).toBeLessThan(DIAL_END + LEAST_GAP);
  expect(angles.get(LANDED_SPOKE)).toBe(firstUnstarted - LEAST_GAP);
  expect(angles.get("16")).toBe(firstUnstarted - 2 * LEAST_GAP);
});

test("in Live, a start in the future sits at the top", () => {
  expect(mapAngles(drawLive([startAgo("1", -5)])).get("1")).toBe(0);
});

test("in Live, spokes and items run clockwise from the top by start", () => {
  const orbital = drawLive([startAgo("1", 25), task("2", "pending"), startAgo("3", 2)]);

  expect(orbital.items).toEqual(["3", "1", "2"]);
  expect(orbital.items).toEqual(orbital.spokes.map((spoke) => spoke.id));
});

test("in Live, a spoke started near another older one pushes the older clockwise", () => {
  const angles = mapAngles(drawLive([startAgo("1", 0.5), startAgo("2", 0)]));

  expect(angles.get("2")).toBe(0);
  expect(angles.get("1")).toBe(LEAST_GAP);
});

/** Landed task `id`, started 20 and ended `minutes` before `NOW`. */
function landAgo(id: string, minutes: number): TaskState {
  return task(id, "completed", { started_at: writeAgo(20), ended_at: writeAgo(minutes) });
}

test("in Live, a recently landed spoke fades and is shorter than at full strength", () => {
  const orbital = drawLive([landAgo("1", 15), startAgo("2", 5)]);
  const landed = orbital.spokes.find((spoke) => spoke.id === "1") as OrbitalSpoke;
  const session = draw([landAgo("1", 15)]).spokes[0] as OrbitalSpoke;

  expect(landed.fade).toBeLessThan(1);
  expect(landed.radius).toBeLessThan(session.radius);
  expect(landed.radius).toBeCloseTo(session.radius * landed.fade);
});

test("in Live, a spoke landed near the window's edge never shrinks below its least share", () => {
  const spoke = drawLive([landAgo("1", 29)]).spokes[0] as OrbitalSpoke;

  expect(spoke.radius).toBeCloseTo(0.9 * LANDED_LEAST_SHARE);
});

test("in Live, an open spoke and the landed spoke keep full strength and length", () => {
  const orbital = drawLive([startAgo("1", 5), ...listEnded(1, 40, 2)]);

  expect(orbital.spokes.map((spoke) => spoke.fade)).toEqual([1, 1]);
  expect(orbital.spokes.map((spoke) => spoke.radius)).toEqual([0.3, 0.9]);
});

test("in Live, a recently failed spoke fades but keeps its length", () => {
  const failed = task("1", "error", { started_at: writeAgo(20), ended_at: writeAgo(15) });

  const spoke = drawLive([failed]).spokes[0] as OrbitalSpoke;

  expect(spoke.fade).toBeLessThan(1);
  expect(spoke.radius).toBe(findSpoke([failed], "1").radius);
});

/** Landed task 1, ended 20 minutes before `NOW`, its merge pass having filed fix 2, running. */
const FIX_FROM_RECENT: TaskState[] = [
  landAgo("1", 20),
  review("90", "1", "security-reviewer", "completed", {
    findings: [{ id: "F1", lens: "security", title: "Clock steps back", task: "2" }],
  }),
  task("90-merge", "completed", {
    queued_as: "review",
    origin: "merge-pass",
    reviewed: ["1"],
    task: { prompt: "Merge" },
  }),
  startAgo("2", 5),
];

/** The Orbital drawing of `tasks` in Live at `NOW` with the agents `agentTasks` running. */
function drawLiveWith(
  tasks: readonly TaskState[],
  agentTasks: ReadonlyMap<string, string>,
): Orbital {
  const context = { ...NOTHING_HELD, agentTasks };
  return buildOrbital(selectFlowTasks(tasks, "all", context), context, "live", NOW);
}

test("in Live, a fix's arc from a recently landed task starts at that spoke's node", () => {
  const orbital = drawLive(FIX_FROM_RECENT);
  const landed = orbital.spokes.find((spoke) => spoke.id === "1") as OrbitalSpoke;
  const arc = orbital.arcs[0];

  expect(landed.radius).toBeLessThan(0.9 * 0.7);
  expect(arc).toMatchObject({ from: "1", to: "2" });
  expect(arc?.start.radius).toBe(landed.radius);
});

test("in Live, a fix's arc into a recently landed spoke ends within its reach", () => {
  const tasks = [
    startAgo("1", 25),
    review("90", "1", "security-reviewer", "completed", {
      findings: [{ id: "F1", lens: "security", title: "Clock steps back", task: "2" }],
    }),
    landAgo("2", 25),
  ];

  const orbital = drawLive(tasks);
  const landed = orbital.spokes.find((spoke) => spoke.id === "2") as OrbitalSpoke;

  expect(landed.radius).toBeLessThan(0.9);
  expect(orbital.arcs[0]?.end.radius).toBeLessThanOrEqual(landed.radius);
  expect(orbital.arcs[0]?.end.radius).toBeCloseTo((0.3 * landed.radius) / 0.9);
});

test("in Live, an agent on a recently landed spoke stands within its reach", () => {
  const orbital = drawLiveWith([landAgo("1", 20)], new Map([["agent-1", "1"]]));
  const landed = orbital.spokes[0] as OrbitalSpoke;

  expect(landed.radius).toBeLessThan(0.9);
  expect(orbital.agents[0]?.at.radius).toBe(landed.radius);
});

test("in Live, a recently landed spoke's passes lie along its reach in ring order, Merge pass at its node", () => {
  const landed = drawLive([landAgo("1", 25)]).spokes[0] as OrbitalSpoke;
  const passes = listPasses(landed);
  const radii = passes.map((pass) => pass.at.radius);

  expect(passes.map((pass) => pass.ring)).toEqual(["code", "verify", "lenses", "merge"]);
  expect(radii).toEqual(radii.toSorted((one, other) => one - other));
  expect(Math.max(...radii)).toBe(landed.radius);
  expect(radii.at(-1)).toBe(landed.radius);
  expect(passes.every((pass) => pass.at.angle === landed.angle)).toBe(true);
});

test("in Session, arcs, agents and passes sit at the rings' radii", () => {
  const context = { ...NOTHING_HELD, agentTasks: new Map([["agent-1", "1"]]) };
  const orbital = buildOrbital(selectFlowTasks(FIX_FROM_RECENT, "all", context), context);

  expect(orbital.arcs[0]).toMatchObject({ start: { radius: 0.9 }, end: { radius: 0.3 } });
  expect(orbital.agents[0]?.at.radius).toBe(0.9);
  expect(orbital.spokes.map((spoke) => listPasses(spoke).map((pass) => pass.at.radius))).toEqual([
    [0.3, 0.5, 0.7, 0.9],
    [0.3],
  ]);
});

test("in Live, full-length spokes' passes sit at the rings' radii, none before Code", () => {
  const orbital = drawLive([startAgo("1", 5), task("2", "pending"), ...listEnded(1, 40, 3)]);

  expect(orbital.spokes.map((spoke) => listPasses(spoke).map((pass) => pass.at.radius))).toEqual([
    [0.3],
    [0.3, 0.5, 0.7, 0.9],
    [],
  ]);
});

test("in Session, spokes keep even spacing and full strength, however recent", () => {
  const orbital = draw([landAgo("1", 15), startAgo("2", 5), task("3", "pending")]);

  expect(orbital.spokes.map((spoke) => spoke.angle)).toEqual([0, 120, 240]);
  expect(orbital.spokes.map((spoke) => spoke.fade)).toEqual([1, 1, 1]);
});

test("an arc from a folded task starts at the landed spoke", () => {
  const tasks = [
    ...listTasks(15, "completed"),
    review("90", "1", "security-reviewer", "completed", {
      findings: [{ id: "F1", lens: "security", title: "Clock steps back", task: "16" }],
    }),
    task("90-merge", "completed", {
      queued_as: "review",
      origin: "merge-pass",
      reviewed: ["1"],
      task: { prompt: "Merge" },
    }),
    task("16", "running"),
  ];

  expect(draw(tasks).arcs[0]).toMatchObject({ from: LANDED_SPOKE, to: "16" });
});

test("a landed fix filed from a landed task, both folded, draws no arc", () => {
  const tasks = [
    ...listTasks(15, "completed"),
    review("90", "1", "security-reviewer", "completed", {
      findings: [{ id: "F1", lens: "security", title: "Clock steps back", task: "16" }],
    }),
    task("90-merge", "completed", {
      queued_as: "review",
      origin: "merge-pass",
      reviewed: ["1"],
      task: { prompt: "Merge" },
    }),
    task("16", "completed"),
  ];

  expect(draw(tasks).arcs).toEqual([]);
});

test("a landed fix filed from an open task arcs into the landed spoke, keyed by the fix", () => {
  const tasks = [
    task("1", "running"),
    ...listTasks(14, "completed", 2),
    review("90", "1", "security-reviewer", "completed", {
      findings: [{ id: "F1", lens: "security", title: "Clock steps back", task: "16" }],
    }),
    task("16", "completed"),
  ];

  expect(draw(tasks).arcs).toEqual([
    expect.objectContaining({ fix: "16", from: "1", to: LANDED_SPOKE }),
  ]);
});

test("items run clockwise from the top, the spokes' ids", () => {
  const orbital = draw([task("3", "running"), task("1", "draft"), task("2", "verifying")]);

  expect(orbital.items).toEqual(orbital.spokes.map((spoke) => spoke.id));
  expect(orbital.items).toEqual(["3", "1", "2"]);
});

test("the core counts the tasks shown", () => {
  expect(wordCoreCount(3)).toBe("3 tasks");
});

test.each([
  { from: 300, to: 20, bend: 340 },
  { from: 20, to: 300, bend: 340 },
  { from: 90, to: 180, bend: 135 },
  { from: 350, to: 10, bend: 0 },
])(
  "an arc from $from° to $to° bends the shorter way round, at $bend° (0 up to 360)",
  ({ from, to, bend }) => {
    expect(findBend({ angle: from, radius: 0.9 }, { angle: to, radius: 0.3 }).angle).toBeCloseTo(
      bend,
    );
  },
);

test("an arc bends past the midpoint of its two rings by the bulge", () => {
  expect(findBend({ angle: 0, radius: 0.9 }, { angle: 180, radius: 0.3 }).radius).toBeCloseTo(
    0.6 + ARC_BULGE,
  );
});

test("three spokes with no arcs put the ring labels in the gap nearest the top, at 60°", () => {
  expect(findClearAngle([0, 120, 240], [])).toBeCloseTo(60);
});

test("an arc from 0° to 120° fills its gap, so the ring labels sit at 300°", () => {
  expect(findClearAngle([0, 120, 240], [{ start: 0, end: 120 }])).toBeCloseTo(300);
});

test("an arc from 0° to 240° runs backwards from 240°, so the ring labels sit at 60°", () => {
  expect(findClearAngle([0, 120, 240], [{ start: 0, end: 240 }])).toBeCloseTo(60);
});

test("nine spokes with arcs over 0° to 80° put the ring labels clear of both", () => {
  const spokes = Array.from({ length: 9 }, (_, at) => at * 40);
  const angle = findClearAngle(spokes, [
    { start: 0, end: 40 },
    { start: 0, end: 80 },
  ]);
  const distance = (spoke: number) => Math.abs(((angle - spoke + 540) % 360) - 180);

  expect(Math.min(...spokes.map(distance))).toBeGreaterThanOrEqual(SPOKE_MARGIN);
  expect(angle).toBeGreaterThan(80);
});

test("with no spokes the ring labels sit at the top", () => {
  expect(findClearAngle([], [])).toBe(0);
});

test("with no gap clear of the spokes and arcs the ring labels sit at the top", () => {
  const arcs = [
    { start: 0, end: 170 },
    { start: 170, end: 340 },
    { start: 340, end: 0 },
  ];

  expect(findClearAngle([0, 180], arcs)).toBe(0);
});

test("a wider gap wins over one nearer the top", () => {
  expect(findClearAngle([0, 60], [])).toBeCloseTo(210);
});

test("the drawing's ring labels sit clear of its spokes and arcs", () => {
  const orbital = draw([task("1", "running"), task("2", "running"), task("3", "running")]);

  expect(orbital.ringLabelAngle).toBeCloseTo(60);
});

test("the drawing's ring labels sit clear of a fix's arc, at 300° rather than 60°", () => {
  const orbital = draw([
    task("7", "completed"),
    review("20", "7", "bugs-reviewer", "completed", {
      findings: [{ id: "F1", lens: "bugs", title: "Off by one", task: "8" }],
    }),
    task("8", "running"),
    task("9", "running"),
  ]);

  expect(orbital.spokes.map((spoke) => spoke.angle)).toEqual([0, 120, 240]);
  expect(orbital.arcs.map(findArcSector)).toEqual([{ start: 0, end: 120 }]);
  expect(orbital.ringLabelAngle).toBeCloseTo(300);
});

/** `count` spokes evenly around, the first at the top. */
function listSpokes(count: number): number[] {
  return Array.from({ length: count }, (_, at) => (at * 360) / count);
}

/** How many degrees `angle` is from `spoke`, either way round. */
function measureApart(angle: number, spoke: number): number {
  return Math.abs(((angle - spoke + 540) % 360) - 180);
}

test("a ring label's width is its characters at the label font's per-character width", () => {
  expect(measureRingLabel("Code")).toBeCloseTo(35.2);
  expect(measureRingLabel("Merge pass")).toBeCloseTo(88);
});

test("a ring label reaches fewer degrees either side on a wider ring", () => {
  expect(measureRingLabelAngle("Code", 60)).toBeGreaterThan(measureRingLabelAngle("Code", 120));
});

test("with fifteen spokes at a 200px unit, every ring label drawn keeps its half-width clear of every spoke", () => {
  const spokes = listSpokes(15);
  const angle = findClearAngle(spokes, []);
  const fitting = fitRingLabels(angle, spokes, [], 200);

  for (const { ring, label, radius } of ORBITAL_RINGS) {
    const reach = measureRingLabelAngle(label, radius * 200);
    const clear = spokes.every((spoke) => measureApart(angle, spoke) >= reach);
    expect(fitting.includes(ring)).toBe(clear);
  }
  expect(fitting).toEqual([]);
});

test("with fifteen spokes at a 300px unit, only the Code ring's label is too wide for its gap", () => {
  const spokes = listSpokes(15);

  expect(fitRingLabels(findClearAngle(spokes, []), spokes, [], 300)).toEqual([
    "verify",
    "lenses",
    "merge",
  ]);
});

test("with spokes so dense no gap fits a label, no ring's label is drawn", () => {
  const spokes = listSpokes(40);

  expect(fitRingLabels(findClearAngle(spokes, []), spokes, [], 330)).toEqual([]);
});

test("with three spokes every ring's label fits in their widest gap", () => {
  const spokes = [0, 120, 240];

  expect(fitRingLabels(findClearAngle(spokes, []), spokes, [], 200)).toEqual(
    ORBITAL_RINGS.map(({ ring }) => ring),
  );
});

test("with no spokes or arcs every ring's label fits at the top", () => {
  expect(fitRingLabels(0, [], [], 80)).toHaveLength(ORBITAL_RINGS.length);
});

test("a ring label at an angle an arc spans doesn't fit", () => {
  expect(fitRingLabels(60, [], [{ start: 0, end: 120 }], 330)).toEqual([]);
});

test("a ring label beside an arc keeps its half-width clear of the arc's end", () => {
  const arcs = [{ start: 120, end: 0 }];

  expect(fitRingLabels(240, [], arcs, 200)).toHaveLength(ORBITAL_RINGS.length);
  expect(fitRingLabels(125, [], arcs, 200)).toEqual([]);
});

test("an arc's sector runs from its start's angle to its end's", () => {
  const orbital = draw([
    task("7", "completed"),
    review("20", "7", "bugs-reviewer", "completed", {
      findings: [{ id: "F1", lens: "bugs", title: "Off by one", task: "9" }],
    }),
    task("9", "running"),
  ]);
  const arc = orbital.arcs[0];
  if (arc === undefined) {
    throw new Error("no arc");
  }

  expect(findArcSector(arc)).toEqual({ start: arc.start.angle, end: arc.end.angle });
});

test.each<FlowFilter>(["all", "review"])(
  "Orbital under %s is the same with the session's review index passed in as with its own",
  (filter) => {
    const tasks = [
      task("7", "completed"),
      review("20", "7", "bugs-reviewer", "running", {
        findings: [{ id: "F1", lens: "bugs", title: "Off by one", task: "9" }],
      }),
      task("9", "running"),
    ];
    const index = buildReviewIndex(tasks);

    expect(buildOrbital(selectFlowTasks(tasks, filter, NOTHING_HELD, index), NOTHING_HELD)).toEqual(
      buildOrbital(selectFlowTasks(tasks, filter, NOTHING_HELD), NOTHING_HELD),
    );
  },
);

test.each([
  [0, "middle"],
  [180, "middle"],
  [90, "start"],
  [40, "start"],
  [270, "end"],
  [320, "end"],
] as const)("a label at %s° hangs from its %s", (angle, align) => {
  expect(anchorLabel(angle)).toBe(align);
});

/** The screens' nine spokes, as the Flow scene draws them: their angles, labels and notes. */
const SCREEN_SPOKES: LabelledSpoke[] = (
  [
    ["#7 Add a token bucket", null],
    ["#14 Guard the bucket against clock skew", "fix"],
    ["#15 Test refill at the boundary", "fix"],
    ["#8 Wire the limiter into login", null],
    ["#6 Extract client_ip helper", null],
    ["#5 Read the limiter's settings", null],
    ["#4 Add the limiter's settings", null],
    ["#9 Tests for burst and refill", null],
    ["#11 Document the limit in the API guide", null],
  ] as const
).map(([label, note], at) => ({ angle: at * 40, label, note }));

/** The screens' sizes of the drawing area. */
const SCREEN_SIZES: AreaSize[] = [
  { width: 816, height: 793 },
  { width: 1384, height: 844 },
  { width: 960, height: 540 },
];

/** Whether `a` and `b` overlap, more than touching. */
function isOverlapping(a: ViewBox, b: ViewBox): boolean {
  return a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
}

/** Whether `box` lies inside an area of `size`. */
function isWithin(box: ViewBox, size: AreaSize): boolean {
  return box.left >= 0 && box.top >= 0 && box.right <= size.width && box.bottom <= size.height;
}

test.each(SCREEN_SIZES)(
  "at $width×$height every label lies inside the area, clear of the legend",
  (size) => {
    const legend = findLegendBox(size.height);
    const boxes = measureLabelBoxes(SCREEN_SPOKES, layOrbitalArea(size, SCREEN_SPOKES, legend));

    expect(boxes.filter((box) => !isWithin(box, size))).toEqual([]);
    expect(boxes.filter((box) => isOverlapping(box, legend))).toEqual([]);
  },
);

test.each(SCREEN_SIZES)(
  "at $width×$height two pixels more of unit leave no clear centre",
  (size) => {
    const legend = findLegendBox(size.height);
    const scale = layOrbitalArea(size, SCREEN_SPOKES, legend);
    const larger = { ...scale, unit: scale.unit + 2 };
    const boxes = measureLabelBoxes(SCREEN_SPOKES, larger);

    expect(findClearCentre(size, SCREEN_SPOKES, legend, larger.unit)).toBeNull();
    expect(boxes.some((box) => !isWithin(box, size) || isOverlapping(box, legend))).toBe(true);
  },
);

/** Whether the drawing of `spokes` under `scale` fits an area of `size`, its labels clear of `legend`. */
function isFittingAt(
  size: AreaSize,
  spokes: readonly LabelledSpoke[],
  legend: ViewBox,
  scale: { cx: number; cy: number; unit: number },
): boolean {
  const reach = (OUTER_RADIUS + GUIDE_OVERRUN) * scale.unit;
  const guides = {
    left: scale.cx - reach,
    top: scale.cy - reach,
    right: scale.cx + reach,
    bottom: scale.cy + reach,
  };
  return (
    isWithin(guides, size) &&
    measureLabelBoxes(spokes, scale).every(
      (box) => isWithin(box, size) && !isOverlapping(box, legend),
    )
  );
}

/** The positions from 0 to `most`, every `step`. */
function listGrid(most: number, step: number): number[] {
  return Array.from({ length: Math.floor(most / step) + 1 }, (_, at) => at * step);
}

/** The centres on a 2px grid of an area of `size` that clear `spokes` at `unit`, labels clear of `legend`. */
function sweepCentres(
  size: AreaSize,
  spokes: readonly LabelledSpoke[],
  legend: ViewBox,
  unit: number,
): { cx: number; cy: number }[] {
  const rows = listGrid(size.height, 2);
  return listGrid(size.width, 2).flatMap((cx) =>
    rows
      .filter((cy) => isFittingAt(size, spokes, legend, { cx, cy, unit }))
      .map((cy) => ({ cx, cy })),
  );
}

/** An area whose largest unit for `EDGE_BOUND_SPOKES` needs a centre off its middle. */
const EDGE_BOUND_SIZE: AreaSize = { width: 760, height: 524 };

/** Spokes whose largest unit needs the centre where a label's box meets the legend's edge. */
const EDGE_BOUND_SPOKES: LabelledSpoke[] = [
  { angle: 20, label: "x".repeat(6), note: null },
  { angle: 200, label: "x".repeat(18), note: null },
  { angle: 250, label: "x".repeat(18), note: "fix" },
];

test.each(SCREEN_SIZES)(
  "at $width×$height no centre on a 2px grid clears two pixels more of unit",
  (size) => {
    const legend = findLegendBox(size.height);
    const unit = layOrbitalArea(size, SCREEN_SPOKES, legend).unit + 2;

    expect(sweepCentres(size, SCREEN_SPOKES, legend, unit)).toEqual([]);
  },
);

test("where a label must meet the legend's edge no centre on a 2px grid clears two pixels more of unit", () => {
  const legend = findLegendBox(EDGE_BOUND_SIZE.height);
  const unit = layOrbitalArea(EDGE_BOUND_SIZE, EDGE_BOUND_SPOKES, legend).unit + 2;

  expect(sweepCentres(EDGE_BOUND_SIZE, EDGE_BOUND_SPOKES, legend, unit)).toEqual([]);
});

test("a centre moved clear of the legend beats the best unit a middle centre allows", () => {
  const size = { width: 1000, height: 600 };
  const legend = findLegendBox(size.height);
  const spokes = [{ angle: 225, label: "x".repeat(22), note: null }];
  const middle = { cx: size.width / 2, cy: size.height / 2 };
  const middleBest = Math.max(
    ...listGrid(size.height, 0.5).filter((unit) =>
      isFittingAt(size, spokes, legend, { ...middle, unit }),
    ),
  );
  const middleLabels = measureLabelBoxes(spokes, { ...middle, unit: middleBest + 1 });
  const scale = layOrbitalArea(size, spokes, legend);

  expect(middleLabels.some((box) => isOverlapping(box, legend))).toBe(true);
  expect(isFittingAt(size, spokes, legend, scale)).toBe(true);
  expect(scale.cx === middle.cx && scale.cy === middle.cy).toBe(false);
  expect(scale.unit).toBeGreaterThan(middleBest + 2);
});

test("at 1384×844 the outer ring is larger than a flat side margin left it", () => {
  const size = { width: 1384, height: 844 };
  const scale = layOrbitalArea(size, SCREEN_SPOKES, findLegendBox(size.height));

  expect(OUTER_RADIUS * scale.unit).toBeGreaterThan(0.9 * (844 / 2 - 56));
});

/** Thirty open tasks' spokes, as many as fold none: long titles, every third a fix. */
const CROWDED_SPOKES: LabelledSpoke[] = Array.from({ length: 30 }, (_, at) => ({
  angle: at * 12,
  label: `#${at + 1} ${"Guard the bucket against clock skew".slice(0, 10 + (at % 25))}`,
  note: at % 3 === 0 ? "fix" : null,
}));

test.each(SCREEN_SIZES)(
  "at $width×$height thirty spokes fit, every label inside the area and clear of the legend",
  (size) => {
    const legend = findLegendBox(size.height);
    const scale = layOrbitalArea(size, CROWDED_SPOKES, legend);

    expect(scale.unit).toBeGreaterThan(MIN_RADIUS);
    expect(isFittingAt(size, CROWDED_SPOKES, legend, scale)).toBe(true);
  },
);

/** A top spoke whose label, "abcd", spans 14px either side of the drawing's centre. */
const TOP_SPOKES: LabelledSpoke[] = [{ angle: 0, label: "abcd", note: null }];

/** A 1000px square area, where a 100px unit's guides leave the centre room to move. */
const SQUARE: AreaSize = { width: 1000, height: 1000 };

/** A legend the full height of `SQUARE`, from `left` to `right`, shutting off its middle column. */
function findColumn(left: number, right: number): ViewBox {
  return { left, top: 0, right, bottom: SQUARE.height };
}

test("of two clear centres equally far from the middle, the first across and down is the one found", () => {
  const legend = findColumn(490, 510);

  expect(isFittingAt(SQUARE, TOP_SPOKES, legend, { cx: 524, cy: 500, unit: 100 })).toBe(true);
  expect(findClearCentre(SQUARE, TOP_SPOKES, legend, 100)).toEqual({ cx: 476, cy: 500, unit: 100 });
});

test("of a sideways and an upward centre equally far from the middle, the first across is the one found", () => {
  // The label spans 486–514 across and 382–394 down from the middle; this legend shuts it 24px
  // from the left and from above. Across and down both list the middle before their edges, so
  // across-outer meets the middle column's upward spot before the leftward one.
  const legend = { left: 490, top: 370, right: 515, bottom: 412 };

  expect(isFittingAt(SQUARE, TOP_SPOKES, legend, { cx: 476, cy: 500, unit: 100 })).toBe(true);
  expect(isFittingAt(SQUARE, TOP_SPOKES, legend, { cx: 500, cy: 476, unit: 100 })).toBe(true);
  expect(findClearCentre(SQUARE, TOP_SPOKES, legend, 100)).toEqual({ cx: 500, cy: 476, unit: 100 });
});

test("a legend nearer one side of a label moves the centre the shorter way off the middle", () => {
  const legend = findColumn(495, 510);

  expect(findClearCentre(SQUARE, TOP_SPOKES, legend, 100)).toEqual({ cx: 481, cy: 500, unit: 100 });
});

test("with the legend far from every label the middle is the centre found", () => {
  const size = { width: 1000, height: 800 };
  const legend = { left: -1000, top: -1000, right: -900, bottom: -900 };

  expect(findClearCentre(size, CROWDED_SPOKES, legend, 100)).toEqual({
    cx: 500,
    cy: 400,
    unit: 100,
  });
});

test.each([
  { width: 100, height: 1000 },
  { width: 1000, height: 100 },
])("no centre is found where the guides alone overflow a $width×$height area", (size) => {
  const legend = { left: -1000, top: -1000, right: -900, bottom: -900 };

  expect(findClearCentre(size, [], legend, 100)).toBeNull();
});

test("a label's box hangs from its point by its anchor, a note adding a line under it", () => {
  const scale = { cx: 0, cy: 0, unit: 100 };
  const reach = (OUTER_RADIUS + GUIDE_OVERRUN) * 100 + LABEL_GAP;
  const [top, right, left] = measureLabelBoxes(
    [
      { angle: 0, label: "abcd", note: null },
      { angle: 90, label: "abcd", note: "fix" },
      { angle: 270, label: "x".repeat(40), note: null },
    ],
    scale,
  );

  expect(top).toEqual({ left: -14, top: -reach - 8, right: 14, bottom: -reach + 4 });
  expect(right?.left).toBeCloseTo(reach);
  expect(right?.right).toBeCloseTo(reach + 28);
  expect(right?.bottom).toBeCloseTo(18);
  expect(left?.right).toBeCloseTo(-reach);
  expect(left?.left).toBeCloseTo(-reach - ORBITAL_LABEL_CHARS * 7);
});

test("a label's box counts its cut text in code points, so an emoji is one character wide", () => {
  const scale = { cx: 0, cy: 0, unit: 100 };
  const widths = measureLabelBoxes(
    [
      { angle: 90, label: "🚀🚀ab", note: null },
      { angle: 270, label: "🚀".repeat(30), note: null },
    ],
    scale,
  ).map((box) => box.right - box.left);

  expect(widths).toEqual([4 * 7, ORBITAL_LABEL_CHARS * 7]);
});

test("each label's box holds its baseline and its note's, whatever its anchor", () => {
  const scale = { cx: 500, cy: 400, unit: 120 };
  const spokes: LabelledSpoke[] = [
    { angle: 0, label: "abcd", note: "fix" },
    { angle: 90, label: "abcd", note: "fix" },
    { angle: 270, label: "x".repeat(40), note: "fix" },
    { angle: 45, label: "abcd", note: null },
  ];
  const boxes = measureLabelBoxes(spokes, scale);
  const holds = (box: ViewBox | undefined, x: number, y: number) =>
    box !== undefined && box.left <= x && x <= box.right && box.top <= y && y <= box.bottom;

  spokes.forEach((spoke, at) => {
    const place = placeSpokeLabel(spoke, scale);
    expect(holds(boxes[at], place.x, place.y)).toBe(true);
    expect(place.noteY === null || holds(boxes[at], place.x, place.noteY)).toBe(true);
  });
  expect(spokes.map((spoke) => placeSpokeLabel(spoke, scale).anchor)).toEqual([
    "middle",
    "start",
    "end",
    "start",
  ]);
});

test("a label's baseline sits 4px under its point, and its note's 18px", () => {
  const scale = { cx: 500, cy: 400, unit: 100 };
  const reach = (OUTER_RADIUS + GUIDE_OVERRUN) * 100 + LABEL_GAP;

  expect(placeSpokeLabel({ angle: 0, label: "abcd", note: "fix" }, scale)).toEqual({
    x: 500,
    y: 400 - reach + 4,
    noteY: 400 - reach + 18,
    anchor: "middle",
  });
  expect(placeSpokeLabel({ angle: 0, label: "abcd", note: null }, scale).noteY).toBeNull();
});

test("with no spokes the rings fill the area's shorter side, centred", () => {
  const size = { width: 600, height: 400 };
  const scale = layOrbitalArea(size, [], findLegendBox(size.height));

  expect(scale.cx).toBe(300);
  expect(scale.cy).toBe(200);
  expect((OUTER_RADIUS + GUIDE_OVERRUN) * scale.unit).toBeGreaterThan(199);
  expect((OUTER_RADIUS + GUIDE_OVERRUN) * scale.unit).toBeLessThanOrEqual(200);
});

test("the centre moves off the middle when that lets the drawing grow", () => {
  const size = { width: 1000, height: 600 };
  const spokes = [{ angle: 0, label: "x".repeat(22), note: null }];
  const scale = layOrbitalArea(size, spokes, findLegendBox(size.height));

  expect(scale.cy).toBeGreaterThan(300);
});

test("an area too small for the least unit centres the drawing at it", () => {
  const size = { width: 200, height: 200 };

  expect(layOrbitalArea(size, SCREEN_SPOKES, findLegendBox(200))).toEqual({
    cx: 100,
    cy: 100,
    unit: MIN_RADIUS,
  });
});

test("the legend's box runs from its head's top to the inset, beside the left edge", () => {
  expect(findLegendBox(500)).toEqual({
    left: LEGEND_INSET,
    top: placeLegend(500) - 12,
    right: LEGEND_INSET + 290,
    bottom: 500 - LEGEND_INSET,
  });
  expect(placeLegend(500)).toBe(500 - 24 - 6 * 18);
});
