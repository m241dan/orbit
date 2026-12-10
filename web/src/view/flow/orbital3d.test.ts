/** Orbital in 3D: the orrery's spokes, rings, towers, arcs, dots, labels, cards and item order. */

import type { TaskState } from "../../protocol";
import { buildReviewIndex } from "../lensStrip";
import type { TaskStatus } from "../tasks";
import { type FlowContext, selectFlowTasks } from "./filters";
import { measureBounds } from "./framing";
import { buildOrbital, ORBITAL_RINGS, type Orbital, SPOKE_MARGIN } from "./orbital";
import {
  ARC_LIFT,
  layoutOrbital3d,
  listLegendKinds,
  listOrbitalStrips,
  ORRERY_SCALE,
  type Orbital3d,
  STATE_TOKENS,
} from "./orbital3d";
import type { Point3 } from "./space3d";

const NOTHING_HELD: FlowContext = {
  waitingToMerge: [],
  mergeHolds: [],
  heldAgents: [],
  agentTasks: new Map(),
};

/** Task `id` at `status`, with `extra` fields. */
function task(id: string, status: TaskStatus, extra: Partial<TaskState> = {}): TaskState {
  return { id, status, task: { prompt: `Task ${id}` }, ...extra };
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

/** The merge pass `id` of the task `reviewed`, at `status`, with `extra` fields. */
function mergePass(
  id: string,
  reviewed: string,
  status: TaskStatus,
  extra: Partial<TaskState> = {},
): TaskState {
  return task(id, status, {
    queued_as: "review",
    origin: "merge-pass",
    reviewed: [reviewed],
    task: { prompt: "Merge" },
    ...extra,
  });
}

/** Orbital's model of `tasks` under `context`, filtering nothing. */
function draw(tasks: readonly TaskState[], context: FlowContext = NOTHING_HELD): Orbital {
  return buildOrbital(selectFlowTasks(tasks, "all", context), context);
}

/** The orrery of `tasks` under `context`. */
function lay(tasks: readonly TaskState[], context: FlowContext = NOTHING_HELD): Orbital3d {
  const orbital = draw(tasks, context);
  return layoutOrbital3d(orbital, listOrbitalStrips(orbital, buildReviewIndex(tasks)));
}

/** How far `point` lies from the up axis through the core, along the ground. */
function measureRadius(point: Point3): number {
  return Math.hypot(point[0], point[2]);
}

/** The angle of `point` around the core, in degrees clockwise from the top, 0 up to 360. */
function measureAngle(point: Point3): number {
  return ((Math.atan2(point[0], -point[2]) * 180) / Math.PI + 360) % 360;
}

/** Six lenses, each of its look's status and findings, reviewing `reviewed`. */
function listLenses(reviewed: string): TaskState[] {
  return [
    review("20", reviewed, "fit-reviewer", "completed"),
    review("21", reviewed, "bugs-reviewer", "completed", {
      findings: [{ id: "F1", lens: "bugs", title: "Off by one" }],
    }),
    review("22", reviewed, "tests-reviewer", "running"),
    review("23", reviewed, "logic-reviewer", "pending"),
    review("24", reviewed, "security-reviewer", "error"),
    review("25", reviewed, "performance-reviewer", "completed"),
  ];
}

test("three spokes sit at the 2D angles, on the ground", () => {
  const tasks = [task("1", "running"), task("2", "verifying"), task("3", "running")];

  const orrery = lay(tasks);

  expect(orrery.spokes.map((spoke) => spoke.angle)).toEqual(
    draw(tasks).spokes.map((spoke) => spoke.angle),
  );
  for (const [at, angle] of [0, 120, 240].entries()) {
    const spoke = orrery.spokes[at];
    expect(spoke?.from).toEqual([0, 0, 0]);
    expect(measureAngle(spoke?.to as Point3)).toBeCloseTo(angle);
    expect(spoke?.to[1]).toBe(0);
  }
});

/** A fixed now for Live: noon on 10 December 2026. */
const NOW = Date.UTC(2026, 11, 10, 12);

/** The time `minutes` before `NOW`, as a task carries it. */
function writeAgo(minutes: number): string {
  return new Date(NOW - minutes * 60_000).toISOString();
}

test("in Live, spokes in 3D sit at the model's angles and carry its fades and lengths", () => {
  const tasks = [
    task("1", "running", { started_at: writeAgo(20) }),
    task("2", "completed", { started_at: writeAgo(25), ended_at: writeAgo(15) }),
    task("3", "pending"),
  ];
  const orbital = buildOrbital(
    selectFlowTasks(tasks, "all", NOTHING_HELD),
    NOTHING_HELD,
    "live",
    NOW,
  );

  const orrery = layoutOrbital3d(orbital, listOrbitalStrips(orbital, buildReviewIndex(tasks)));

  expect(orrery.spokes.map((spoke) => spoke.angle)).toEqual(
    orbital.spokes.map((spoke) => spoke.angle),
  );
  expect(orrery.spokes.map((spoke) => measureAngle(spoke.to))).toEqual(
    orbital.spokes.map((spoke) => expect.closeTo(spoke.angle)),
  );
  expect(orrery.spokes.map((spoke) => spoke.fade)).toEqual(
    orbital.spokes.map((spoke) => spoke.fade),
  );
  expect(orrery.spokes.map((spoke) => measureRadius(spoke.to))).toEqual(
    orbital.spokes.map((spoke) => expect.closeTo(spoke.radius * ORRERY_SCALE)),
  );
});

test("a task at Verify reaches the Verify ring's radius", () => {
  const orrery = lay([task("1", "verifying")]);
  const verify = orrery.rings.find((ring) => ring.ring === "verify");

  expect(measureRadius(orrery.spokes[0]?.to as Point3)).toBeCloseTo(verify?.radius as number);
  expect(verify?.radius).toBeCloseTo(0.5 * ORRERY_SCALE);
});

test("the rings lie flat at the 2D radii, labelled, and the core reads Plan and its count", () => {
  const orrery = lay([task("1", "running"), task("2", "running")]);

  expect(orrery.rings.map(({ label, radius }) => [label, radius / ORRERY_SCALE])).toEqual([
    ["Code", 0.3],
    ["Verify", 0.5],
    ["Lenses", 0.7],
    ["Merge pass", 0.9],
  ]);
  expect(orrery.rings.every((ring) => ring.at[1] === 0)).toBe(true);
  expect(orrery.core.label).toBe("Plan · 2 tasks");
});

test("the core is at most half the Code ring's size, every ring's label outside it", () => {
  const orrery = lay([task("1", "running"), task("2", "pending")]);
  const code = orrery.rings.find((ring) => ring.ring === "code");

  expect(orrery.core.radius).toBeLessThanOrEqual((code?.radius ?? 0) / 2);
  for (const ring of orrery.rings) {
    expect(Math.hypot(ring.at[0], ring.at[2])).toBeGreaterThan(ring.radius);
    expect(Math.hypot(ring.at[0], ring.at[2])).toBeGreaterThan(orrery.core.radius);
  }
});

test("the outline traces the outer ring, leaving out the labels over it", () => {
  const orrery = lay([task("1", "running"), task("2", "completed")]);
  const outer = Math.max(...orrery.rings.map((ring) => ring.radius));
  const bounds = measureBounds(orrery.outline);

  expect(bounds.min[0]).toBeCloseTo(-outer, 9);
  expect(bounds.max[2]).toBeCloseTo(outer, 9);
  expect(bounds.max[1]).toBe(0);
  expect(orrery.core.at[1]).toBeGreaterThan(bounds.max[1]);
});

test("the outline holds the top of a tower", () => {
  const orrery = lay([task("7", "completed"), ...listLenses("7")]);
  const bounds = measureBounds(orrery.outline);
  const blocks = orrery.towers.flatMap((tower) => tower.blocks);

  expect(blocks).toHaveLength(6);
  expect(bounds.max[1]).toBeGreaterThan(Math.max(...blocks.map((block) => block.centre[1])));
});

test("each spoke's label sits beyond its spoke's end, outward from the core", () => {
  const orrery = lay([task("1", "running"), task("2", "completed"), task("3", "pending")]);

  for (const spoke of orrery.spokes) {
    const label = orrery.labels.find((each) => each.id === spoke.id);
    const end = Math.hypot(spoke.to[0], spoke.to[2]);
    const at = label?.at ?? [0, 0, 0];

    expect(Math.hypot(at[0], at[2])).toBeGreaterThan(end);
    expect(at[0] * spoke.to[0] + at[2] * spoke.to[2]).toBeGreaterThan(0);
    expect(Math.abs(at[0] * spoke.to[2] - at[2] * spoke.to[0])).toBeLessThan(1e-9);
  }
  expect(orrery.core.at).toEqual([0, expect.any(Number), 0]);
});

test.each<[string, TaskState[], FlowContext, string, string]>([
  ["a queued task waits", [task("1", "pending")], NOTHING_HELD, "waiting", "--fg-faint"],
  ["a running task runs", [task("1", "running")], NOTHING_HELD, "running", "--running"],
  ["a landed task landed", [task("1", "completed")], NOTHING_HELD, "landed", "--ok"],
  ["an error task failed", [task("1", "error")], NOTHING_HELD, "failed", "--error"],
  [
    "a task with a blocking finding is held",
    [
      task("1", "completed"),
      review("2", "1", "security-reviewer", "completed", {
        findings: [{ id: "F1", lens: "security", title: "Leak", blocking: true, outcome: "filed" }],
      }),
    ],
    NOTHING_HELD,
    "held",
    "--warn",
  ],
])("%s, its spoke coloured so", (_, tasks, context, state, token) => {
  expect(lay(tasks, context).spokes[0]).toMatchObject({ state, token });
});

test("a failed spoke's label reads as an error, a held one as a warning, others plain", () => {
  const orrery = lay([
    task("1", "error"),
    task("2", "completed"),
    review("3", "2", "bugs-reviewer", "completed", {
      findings: [{ id: "F1", lens: "bugs", title: "Leak", blocking: true, outcome: "filed" }],
    }),
    task("4", "running"),
  ]);

  expect(orrery.labels.map(({ id, tone }) => [id, tone])).toEqual([
    ["1", "error"],
    ["2", "warning"],
    ["4", "plain"],
  ]);
});

test("a reviewed task with six lenses and a merge pass gets seven blocks F B T L S P M", () => {
  const tasks = [task("7", "completed"), ...listLenses("7"), mergePass("26", "7", "running")];

  const orrery = lay(tasks);
  const [tower] = orrery.towers;

  expect(orrery.towers).toHaveLength(1);
  expect(tower?.id).toBe("7");
  expect(tower?.blocks.map(({ letter, look }) => [letter, look])).toEqual([
    ["F", "ok"],
    ["B", "find"],
    ["T", "run"],
    ["L", "wait"],
    ["S", "fail"],
    ["P", "ok"],
    ["M", "run"],
  ]);
  expect(tower?.blocks.map((block) => block.token)).toEqual([
    "--ok",
    "--warn",
    "--running",
    "--border-strong",
    "--error",
    "--ok",
    "--running",
  ]);
  const heights = tower?.blocks.map((block) => block.centre[1]) as number[];
  expect(heights).toEqual([...heights].sort((first, second) => first - second));
  expect(heights[0]).toBeGreaterThan(0);
  const end = orrery.spokes[0]?.to as Point3;
  expect(tower?.blocks.every((block) => block.centre[0] === end[0])).toBe(true);
  expect(tower?.blocks.every((block) => block.centre[2] === end[2])).toBe(true);
});

test("a tower's label sits above its top block", () => {
  const orrery = lay([task("7", "completed"), ...listLenses("7")]);
  const top = orrery.towers[0]?.blocks.at(-1)?.centre[1] as number;

  expect(orrery.labels[0]?.at[1]).toBeGreaterThan(top);
});

test("a task with no review gets no tower", () => {
  expect(lay([task("7", "completed"), task("8", "running")]).towers).toEqual([]);
});

test("a fix arc starts at the reviewed spoke's Merge pass, ends at the fix's Code, lifting", () => {
  const tasks = [
    task("7", "completed"),
    mergePass("26", "7", "completed", {
      findings: [{ id: "F1", lens: "bugs", title: "Off by one", task: "14" }],
    }),
    task("14", "running"),
  ];

  const orrery = lay(tasks);
  const [arc] = orrery.arcs;
  const points = arc?.points as readonly Point3[];

  expect(arc?.fix).toBe("14");
  expect(measureRadius(points[0] as Point3)).toBeCloseTo(0.9 * ORRERY_SCALE);
  expect(measureAngle(points[0] as Point3)).toBeCloseTo(0);
  expect(measureRadius(points.at(-1) as Point3)).toBeCloseTo(0.3 * ORRERY_SCALE);
  expect(measureAngle(points.at(-1) as Point3)).toBeCloseTo(180);
  expect(points[0]?.[1]).toBe(0);
  expect(points.at(-1)?.[1]).toBe(0);
  expect(Math.max(...points.map((point) => point[1]))).toBe(ARC_LIFT);
});

test("an agent's dot sits on its spoke at its ring", () => {
  const context = { ...NOTHING_HELD, agentTasks: new Map([["agent-1", "2"]]) };

  const orrery = lay([task("1", "running"), task("2", "verifying")], context);

  expect(orrery.dots).toHaveLength(1);
  expect(orrery.dots[0]).toMatchObject({ agent: "agent-1", spoke: "2" });
  expect(orrery.dots[0]?.at).toEqual(orrery.spokes[1]?.to);
});

test("18 tasks with 10 landed give 9 tubes, one labelled 10 landed", () => {
  const tasks = Array.from({ length: 18 }, (_, at) =>
    task(String(at + 1), at < 10 ? "completed" : "running"),
  );

  const orrery = lay(tasks);

  expect(orrery.spokes).toHaveLength(9);
  expect(orrery.labels.filter((label) => label.text === "10 landed")).toHaveLength(1);
  expect(orrery.spokes[0]).toMatchObject({ id: "landed", state: "landed" });
  expect(orrery.cards.has("landed")).toBe(false);
  expect(orrery.cards.size).toBe(8);
});

test("item order equals buildOrbital's, each item anchored at its spoke's end", () => {
  const tasks = [task("3", "running"), task("1", "completed"), task("2", "pending")];

  const orrery = lay(tasks);

  expect(orrery.items).toEqual(draw(tasks).items);
  expect([...orrery.anchors.keys()]).toEqual(draw(tasks).items);
  expect(orrery.anchors.get("1")).toEqual(orrery.spokes[1]?.to);
});

test("a selected task's card carries its label, its state and its strip", () => {
  const tasks = [task("7", "completed"), ...listLenses("7"), task("8", "running")];

  const orrery = lay(tasks);

  expect(orrery.cards.get("7")).toMatchObject({ label: "#7 Task 7", state: "running" });
  expect(orrery.cards.get("7")?.strip?.squares.map((square) => square.letter)).toEqual([
    "F",
    "B",
    "T",
    "L",
    "S",
    "P",
  ]);
  expect(orrery.cards.get("8")).toEqual({ label: "#8 Task 8", state: "running", strip: null });
});

test("a long label is cut with an ellipsis, its whole title kept", () => {
  const long = "A very long title that goes on and on";
  const orrery = lay([task("1", "running", { task: { prompt: long } })]);

  expect(orrery.labels[0]?.text.endsWith("…")).toBe(true);
  expect(orrery.labels[0]?.title).toBe(`#1 ${long}`);
});

test("a label holding emoji counts each as one character, so it fits uncut", () => {
  const prompt = "Ship 🚀🚀🚀 rockets fast";
  const orrery = lay([task("1", "running", { task: { prompt } })]);

  expect(orrery.labels[0]?.text).toBe(`#1 ${prompt}`);
});

test("the legend lists running, landed, failed and held, each in its spokes' colour", () => {
  const kinds = listLegendKinds();

  expect(kinds.map((kind) => kind.label)).toEqual([
    "running, pulsing",
    "landed",
    "failed a gate",
    "held by a finding",
  ]);
  expect(kinds.map((kind) => kind.state)).toEqual(["running", "landed", "failed", "held"]);
  for (const kind of kinds) {
    expect(kind.token).toBe(STATE_TOKENS[kind.state]);
  }
});

/** Nine tasks, their spokes 40° apart, with fixes 2 and 3 filed from task 1's merge pass. */
function listNineWithFixes(): TaskState[] {
  return [
    task("1", "completed"),
    mergePass("10", "1", "completed", {
      findings: [
        { id: "F1", lens: "bugs", title: "Off by one", task: "2" },
        { id: "F2", lens: "bugs", title: "Off by two", task: "3" },
      ],
    }),
    ...["2", "3", "4", "5", "6", "7", "8", "9"].map((id) => task(id, "pending")),
  ];
}

/** How many degrees `angle` is from `other`, either way round. */
function measureTurn(angle: number, other: number): number {
  const turn = (((angle - other) % 360) + 360) % 360;
  return Math.min(turn, 360 - turn);
}

test("ring labels sit clear of every spoke and outside the fixes' arcs", () => {
  const orrery = lay(listNineWithFixes());

  expect(orrery.spokes.map((spoke) => spoke.angle)).toEqual([
    0, 40, 80, 120, 160, 200, 240, 280, 320,
  ]);
  expect(orrery.arcs).toHaveLength(2);
  for (const ring of orrery.rings) {
    const angle = measureAngle(ring.at);
    for (const spoke of orrery.spokes) {
      expect(measureTurn(angle, spoke.angle)).toBeGreaterThanOrEqual(SPOKE_MARGIN);
    }
    expect(angle >= 0 && angle <= 80).toBe(false);
  }
});

test("every task label sits at least past the Lenses ring", () => {
  const orrery = lay(listNineWithFixes());
  const lenses = ORBITAL_RINGS.find((ring) => ring.ring === "lenses")?.radius ?? 1;

  expect(orrery.labels).toHaveLength(9);
  for (const label of orrery.labels) {
    expect(measureRadius(label.at)).toBeGreaterThanOrEqual(lenses * ORRERY_SCALE);
  }
});

test("a task label hangs from the side its spoke's angle faces", () => {
  const orrery = lay(listNineWithFixes());
  const aligns = new Map(orrery.labels.map((label) => [label.id, label.align]));

  expect(aligns.get("1")).toBe("middle");
  expect(aligns.get("3")).toBe("start");
  expect(aligns.get("8")).toBe("end");
});
