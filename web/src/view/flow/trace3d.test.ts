/** Trace's skyline: each span's block, the marked path, labels, ticks, now, held and shares. */

import type { TaskState } from "../../protocol";
import { type FlowContext, selectFlowTasks } from "./filters";
import { measureBounds, VIEW_ANGLES } from "./framing";
import { LANDED_SPOKE } from "./orbital";
import { buildTrace, type Trace } from "./trace";
import {
  LANE_DEPTH,
  LANE_GAP,
  layoutTrace3d,
  MAX_HEIGHT,
  MIN_HEIGHT,
  SKYLINE_LENGTH,
  type Trace3d,
  type Trace3dBlock,
  WIRE_LIFT,
} from "./trace3d";

const NOTHING_HELD: FlowContext = {
  waitingToMerge: [],
  mergeHolds: [],
  heldAgents: [],
  agentTasks: new Map(),
};

/** 10:00 on the day the tasks run, and `minutes` after it, as the protocol writes times. */
const T0 = Date.parse("2026-12-09T10:00:00Z");
function writeTime(minutes: number): string {
  return new Date(T0 + minutes * 60_000).toISOString();
}

const NOW = T0 + 60 * 60_000;

/** A merge hold by the stress set. */
const HOLD = { set: "stress", reason: "stress failed", commit: "abc" };

/** A landed task `id` that ran from `start` to `end` minutes, spending `tokens`. */
function makeLanded(id: string, start: number, end: number, tokens: number): TaskState {
  return {
    id,
    status: "completed",
    task: { prompt: `Task ${id}` },
    commit: `${id}abcdef`,
    started_at: writeTime(start),
    ended_at: writeTime(end),
    usage: { input_tokens: tokens },
  };
}

/** A lens review of `reviewed`, task `id`, from `start` to `end` minutes, spending `tokens`. */
function makeReview(
  id: string,
  reviewed: string,
  start: number,
  end: number,
  tokens: number,
): TaskState {
  return {
    id,
    status: "completed",
    queued_as: "review",
    reviewed: [reviewed],
    task: { prompt: "Review", role: "bugs-reviewer" },
    started_at: writeTime(start),
    ended_at: writeTime(end),
    usage: { input_tokens: tokens },
  };
}

/** The Trace of `tasks` under `context` at `NOW`. */
function trace(tasks: readonly TaskState[], context: FlowContext = NOTHING_HELD): Trace {
  return buildTrace(selectFlowTasks(tasks, "all", context), context, NOW, "session", "UTC");
}

/** The skyline of `tasks` under `context`. */
function layoutSkyline(tasks: readonly TaskState[], context: FlowContext = NOTHING_HELD): Trace3d {
  return layoutTrace3d(trace(tasks, context));
}

/** The size of the block of the row `key` in `scene`. */
function findSize(scene: Trace3d, key: string): readonly number[] {
  return scene.blocks.find((block) => block.key === key)?.size ?? [];
}

test.each<[string, TaskState, TaskState, number, number]>([
  [
    "a span twice as long is twice as long",
    makeLanded("7", 0, 10, 100),
    makeLanded("8", 10, 30, 100),
    0,
    2,
  ],
  [
    "a span with four times the tokens is twice as tall",
    makeLanded("7", 0, 10, 100_000),
    makeLanded("8", 10, 20, 400_000),
    1,
    2,
  ],
])("%s in scene units", (_, first, second, axis, ratio) => {
  const scene = layoutSkyline([first, second]);

  const firstSize = findSize(scene, `task-${first.id}`)[axis] as number;
  const secondSize = findSize(scene, `task-${second.id}`)[axis] as number;

  expect(secondSize / firstSize).toBeCloseTo(ratio);
});

test("a span of no tokens still shows, at the floor height", () => {
  const scene = layoutSkyline([makeLanded("7", 0, 10, 0), makeLanded("8", 10, 20, 500)]);

  expect(findSize(scene, "task-7")[1]).toBe(MIN_HEIGHT);
});

test("the tallest block stands at most a sixth of the time axis", () => {
  const scene = layoutSkyline([makeLanded("7", 0, 1, 9_000_000), makeLanded("8", 1, 60, 10)]);
  const tallest = Math.max(...scene.blocks.map((block) => block.size[1]));

  expect(tallest).toBeLessThanOrEqual(SKYLINE_LENGTH / 6);
});

test("from the camera's elevation the tallest block hides at most about one lane", () => {
  const rise = (VIEW_ANGLES.trace.elevation * Math.PI) / 180;

  expect(MAX_HEIGHT / Math.tan(rise)).toBeLessThanOrEqual(1.1 * LANE_GAP);
});

test("blocks are placed along the time axis by their start, rows back in depth", () => {
  const scene = layoutSkyline([makeLanded("7", 0, 30, 10), makeLanded("8", 30, 60, 10)]);

  const [seven, eight] = scene.blocks;
  expect(seven?.centre[0]).toBeCloseTo(SKYLINE_LENGTH / 4);
  expect(eight?.centre[0]).toBeCloseTo((SKYLINE_LENGTH * 3) / 4);
  expect(eight?.centre[2]).toBeGreaterThan(seven?.centre[2] as number);
  expect(scene.blocks.map((block) => block.token)).toEqual(["--role-2", "--role-2"]);
});

test("a review's block, and its lens's under it, take review's colour", () => {
  const scene = layoutSkyline([makeLanded("7", 0, 10, 10), makeReview("9", "7", 12, 20, 10)]);

  expect(scene.blocks.map((block) => [block.key, block.token])).toEqual([
    ["task-7", "--role-2"],
    ["review-7", "--role-4"],
    ["review-7-0", "--role-4"],
  ]);
});

test("the marked path runs across its spans' roofs in time order", () => {
  const waiting = { ...NOTHING_HELD, waitingToMerge: ["8", "7"] };
  const scene = layoutSkyline(
    [makeLanded("7", 0, 10, 100), makeLanded("6", 5, 15, 100), makeLanded("8", 20, 30, 400)],
    waiting,
  );

  const seven = scene.blocks.find((block) => block.key === "task-7");
  const eight = scene.blocks.find((block) => block.key === "task-8");
  expect(scene.path.map((point) => Math.round(point[0] * 1000) / 1000)).toEqual([
    0, 5.333, 10.667, 16,
  ]);
  expect(scene.path[0]?.[1]).toBeCloseTo((seven?.size[1] as number) + WIRE_LIFT);
  expect(scene.path[2]?.[1]).toBeCloseTo((eight?.size[1] as number) + WIRE_LIFT);
  expect(scene.path[2]?.[2]).toBe(eight?.centre[2]);
});

/** The landed task `id` of `makeLanded`, verified from `start` to `end` minutes. */
function makeVerified(id: string, start: number, end: number): TaskState {
  return {
    ...makeLanded(id, 0, 10, 100),
    verify_started_at: writeTime(start),
    verify_ended_at: writeTime(end),
  };
}

test("the path runs over a marked group's head only, not its verify block under it", () => {
  const waiting = { ...NOTHING_HELD, waitingToMerge: ["7"] };
  const scene = layoutSkyline([makeVerified("7", 6, 9)], waiting);

  const head = scene.blocks.find((block) => block.key === "task-7");
  expect(scene.blocks.find((block) => block.key === "task-7-0")?.mark).toBe("path");
  expect(scene.path).toHaveLength(2);
  expect(scene.path.map((point) => point[2])).toEqual([head?.centre[2], head?.centre[2]]);
});

test("a verify block under its task is shallower than its task's head block", () => {
  const scene = layoutSkyline([makeVerified("7", 6, 9)]);

  expect(findSize(scene, "task-7-0")[2]).toBeLessThan(findSize(scene, "task-7")[2] as number);
});

test("a span of no time still shows, with some length", () => {
  const scene = layoutSkyline([makeLanded("7", 5, 5, 100), makeLanded("8", 0, 20, 100)]);

  expect(findSize(scene, "task-7")[0]).toBeGreaterThan(0);
});

test.each<[string, TaskState[], readonly string[]]>([
  [
    "600k code and 400k review tokens read code 60% and lens reviews 40%",
    [makeLanded("7", 0, 10, 600_000), makeReview("9", "7", 12, 20, 400_000)],
    ["code 60%", "lens reviews 40%"],
  ],
  [
    "thirds round to sum to 100",
    [makeLanded("7", 0, 10, 100), makeLanded("8", 10, 20, 100), makeReview("9", "7", 12, 20, 100)],
    ["code 67%", "lens reviews 33%"],
  ],
  ["no tokens give no shares", [makeLanded("7", 0, 10, 0)], []],
])("%s", (_, tasks, shares) => {
  const scene = layoutSkyline(tasks);

  expect(scene.shares.map((share) => `${share.label} ${share.percent}%`)).toEqual(shares);
});

test("each task group is labelled #7 over its roof, review groups not", () => {
  const scene = layoutSkyline([makeLanded("7", 0, 10, 10), makeReview("9", "7", 12, 20, 10)]);

  expect(scene.labels.map((label) => [label.id, label.text, label.title])).toEqual([
    ["7", "#7", "#7 Task 7"],
  ]);
  expect(scene.labels[0]?.at[1]).toBeGreaterThan(findSize(scene, "task-7")[1] as number);
});

/** The landed, verified task `id` with `lenses` lens reviews: ten rows with seven. */
function makeBusy(id: string, lenses: number): TaskState[] {
  return [
    makeVerified(id, 10, 12),
    ...Array.from({ length: lenses }, (_, n) => makeReview(`${id}r${n}`, id, 12, 20, 10)),
  ];
}

/** The tasks of a group of ten rows, #7, then of one row, #8, then #14. */
const LANED = [...makeBusy("7", 7), makeLanded("8", 20, 30, 10), makeLanded("14", 30, 40, 10)];

/** The block of `scene`'s row `key`. */
function findBlock(scene: Trace3d, key: string): Trace3dBlock {
  return scene.blocks.find((block) => block.key === key) as Trace3dBlock;
}

/** The front and back of `block` in depth. */
function measureDepth(block: Trace3dBlock): [number, number] {
  return [block.centre[2] - block.size[2] / 2, block.centre[2] + block.size[2] / 2];
}

test("consecutive task heads sit a lane apart whether a group has ten rows or one", () => {
  const scene = layoutSkyline(LANED);
  const [seven, eight, fourteen] = ["7", "8", "14"].map(
    (id) => findBlock(scene, `task-${id}`).centre[2],
  );

  expect(scene.blocks).toHaveLength(12);
  expect((eight as number) - (seven as number)).toBeCloseTo(LANE_GAP);
  expect((fourteen as number) - (eight as number)).toBeCloseTo(LANE_GAP);
});

test("every block of a task's lane lies within it, from its head's front a lane deep", () => {
  const scene = layoutSkyline(LANED);
  const [front] = measureDepth(findBlock(scene, "task-7"));
  const others = scene.blocks.filter(
    (block) => block.key.startsWith("task-7-") || block.key.startsWith("review-7"),
  );

  expect(others).toHaveLength(9);
  for (const block of others) {
    const [from, to] = measureDepth(block);
    expect(from).toBeGreaterThanOrEqual(front);
    expect(to).toBeLessThanOrEqual(front + LANE_DEPTH);
  }
});

test("a task's slivers run in order behind its head block, apart, and end within its lane", () => {
  const scene = layoutSkyline(LANED);
  const [front, headBack] = measureDepth(findBlock(scene, "task-7"));
  const depths = scene.blocks
    .filter((block) => block.key.startsWith("task-7-") || block.key.startsWith("review-7"))
    .sort((one, other) => one.centre[2] - other.centre[2])
    .map(measureDepth);

  expect(depths).toHaveLength(9);
  expect(depths[0]?.[0]).toBeGreaterThanOrEqual(headBack);
  for (const [index, [, back]] of depths.slice(0, -1).entries()) {
    expect(back).toBeLessThan((depths[index + 1]?.[0] as number) - 1e-9);
  }
  expect(depths.at(-1)?.[1]).toBeLessThanOrEqual(front + LANE_DEPTH);
});

test("a lane of two rows gives its one sliver the capped depth, behind its head, within the lane", () => {
  const scene = layoutSkyline([makeVerified("7", 6, 9)]);
  const [front, headBack] = measureDepth(findBlock(scene, "task-7"));
  const sliver = findBlock(scene, "task-7-0");
  const [from, to] = measureDepth(sliver);

  expect(sliver.size[2]).toBeCloseTo(0.5);
  expect(from).toBeGreaterThanOrEqual(headBack);
  expect(to).toBeLessThanOrEqual(front + LANE_DEPTH);
});

test("consecutive row labels sit at least a lane apart", () => {
  const scene = layoutSkyline(LANED);
  const depths = scene.rows.map((row) => row.at[2]);

  expect(depths).toHaveLength(3);
  for (const [index, depth] of depths.slice(1).entries()) {
    expect(depth - (depths[index] as number)).toBeGreaterThanOrEqual(LANE_GAP - 1e-9);
  }
});

test("each task group's row is labelled #7 at the left edge, before the axis, review rows not", () => {
  const scene = layoutSkyline([makeLanded("7", 0, 10, 10), makeReview("9", "7", 12, 20, 10)]);

  expect(scene.rows.map((row) => [row.id, row.text])).toEqual([["7", "#7"]]);
  expect(scene.rows[0]?.at[0]).toBeLessThan(0);
  expect(scene.rows[0]?.at[2]).toBe(scene.blocks[0]?.centre[2]);
});

test("the outline holds every block and the axis's labels, leaving out the roofs' labels and the now plane", () => {
  const scene = layoutSkyline([makeLanded("7", 0, 10, 100), makeLanded("8", 10, 20, 400)]);
  const bounds = measureBounds(scene.outline);

  expect(scene.outline).toEqual(
    expect.arrayContaining([
      ...scene.ticks.map((tick) => tick.at),
      ...scene.rows.map((row) => row.at),
    ]),
  );
  expect(scene.outline).toHaveLength(
    8 * scene.blocks.length + scene.ticks.length + scene.rows.length,
  );
  expect(bounds.max[1]).toBe(Math.max(...scene.blocks.map((block) => block.size[1])));
  expect(bounds.max[1]).toBeLessThan(scene.now?.height ?? 0);
  expect(bounds.max[1]).toBeLessThan(Math.max(...scene.labels.map((label) => label.at[1])));
});

test("labels and held markers follow a group's kind, not its key", () => {
  const model = trace([makeLanded("7", 0, 10, 10), makeReview("9", "7", 12, 20, 10)], {
    ...NOTHING_HELD,
    waitingToMerge: ["7"],
    mergeHolds: [HOLD],
  });
  const renamed = {
    ...model,
    groups: model.groups.map((group, index) => ({ ...group, key: `group-${index}` })),
  };

  const scene = layoutTrace3d(renamed);

  expect(scene.labels.map((label) => label.id)).toEqual(["7"]);
  expect(scene.held?.id).toBe("7");
});

test("ticks sit at the 2D axis's times and now stands at its end", () => {
  const model = trace([makeLanded("7", 0, 10, 10)]);
  const scene = layoutTrace3d(model);

  expect(scene.ticks.map((tick) => tick.label)).toEqual(model.axis?.ticks.map((t) => t.label));
  expect(scene.ticks[0]?.at[0]).toBe(0);
  expect(scene.now?.at[0]).toBe(SKYLINE_LENGTH);
});

test.each<[string, TaskState[], string, string]>([
  [
    "a task with a verify child and a review group anchors at its head block",
    [makeVerified("7", 6, 9), makeReview("9", "7", 12, 20, 10)],
    "7",
    "task-7",
  ],
  [
    "a second task anchors at its own head block",
    [makeLanded("7", 0, 10, 10), makeLanded("8", 10, 20, 10)],
    "8",
    "task-8",
  ],
])("%s's centre", (_, tasks, id, key) => {
  const scene = layoutSkyline(tasks);

  expect(scene.anchors.get(id)).toEqual(scene.blocks.find((block) => block.key === key)?.centre);
});

test.each<[string, TaskState[]]>([
  ["one row", [makeLanded("7", 0, 10, 10)]],
  ["three rows", [makeLanded("7", 0, 10, 10), makeReview("9", "7", 12, 20, 10)]],
])("each tick's ends span from before the first row to past the last, with %s", (_, tasks) => {
  const scene = layoutSkyline(tasks);
  const first = Math.min(...scene.blocks.map((block) => measureDepth(block)[0]));
  const last = Math.max(...scene.blocks.map((block) => measureDepth(block)[1]));

  expect(scene.ticks.length).toBeGreaterThan(0);
  for (const tick of scene.ticks) {
    const [from, to] = tick.ends;
    expect([from[0], to[0]]).toEqual([tick.at[0], tick.at[0]]);
    expect(from[2]).toBeLessThan(first);
    expect(to[2]).toBeGreaterThan(last);
    expect(to[2] - from[2]).toBeLessThan(last - first + 2 * LANE_GAP);
  }
  expect(scene.now?.width).toBeGreaterThan(last - first);
});

test("merges held mark the path's task group, and nothing marks it while none are held", () => {
  const tasks = [makeLanded("7", 0, 10, 10), makeLanded("8", 10, 20, 10)];
  const waiting = { ...NOTHING_HELD, waitingToMerge: ["8"] };
  const held = { ...waiting, mergeHolds: [HOLD] };
  const scene = layoutSkyline(tasks, held);

  expect(scene.held?.id).toBe("8");
  expect(scene.held?.at[1]).toBeGreaterThan(findSize(scene, "task-8")[1] as number);
  expect(layoutSkyline(tasks, waiting).held).toBeNull();
});

test.each<[string, TaskState, TaskState, string]>([
  ["#14 ends after #8", makeLanded("8", 0, 20, 10), makeLanded("14", 10, 30, 10), "14"],
  ["#8 ends after #14", makeLanded("8", 0, 40, 10), makeLanded("14", 10, 30, 10), "8"],
])("with both on the path one held marker shows, when %s, over it", (_, eight, fourteen, id) => {
  const held = { ...NOTHING_HELD, waitingToMerge: ["8", "14"], mergeHolds: [HOLD] };
  const scene = layoutSkyline([eight, fourteen], held);
  const block = findBlock(scene, `task-${id}`);

  expect(scene.held?.id).toBe(id);
  expect(scene.held?.at[0]).toBe(block.centre[0]);
  expect(scene.held?.at[2]).toBe(block.centre[2]);
});

test("while merges are held with nothing on the path, no held marker shows", () => {
  const held = { ...NOTHING_HELD, mergeHolds: [HOLD] };

  expect(layoutSkyline([makeLanded("7", 0, 10, 10)], held).held).toBeNull();
});

test("no timed tasks give no blocks, path, labels, rows, ticks, now or shares", () => {
  const scene = layoutSkyline([{ id: "7", status: "completed", task: { prompt: "Old" } }]);

  expect(scene).toMatchObject({
    blocks: [],
    path: [],
    labels: [],
    rows: [],
    ticks: [],
    now: null,
    held: null,
    shares: [],
    summary: null,
  });
  expect(scene.anchors.size).toBe(0);
});

test("the item order is buildTrace's", () => {
  const model = trace([
    makeLanded("7", 0, 10, 10),
    makeReview("9", "7", 12, 20, 10),
    makeLanded("8", 10, 20, 10),
  ]);

  expect(layoutTrace3d(model).items).toEqual(model.items);
});

/** The Live Trace of `tasks` at `NOW`, nothing held. */
function traceLive(tasks: readonly TaskState[]): Trace {
  return buildTrace(selectFlowTasks(tasks, "all", NOTHING_HELD), NOTHING_HELD, NOW, "live", "UTC");
}

test("in Live, the tasks landed before the window are one summary, the landed item, first in front", () => {
  const model = traceLive([
    makeLanded("7", 0, 10, 10),
    makeLanded("8", 5, 15, 10),
    makeLanded("9", 40, 50, 10),
  ]);
  const scene = layoutTrace3d(model);
  const head = scene.blocks.find((block) => block.task === "9") as Trace3dBlock;

  expect(scene.summary).toMatchObject({ id: LANDED_SPOKE, count: 2, text: "2 landed earlier" });
  expect(scene.items[0]).toBe(LANDED_SPOKE);
  expect(scene.summary?.at[2]).toBeLessThan(head.centre[2] - head.size[2] / 2);
  expect(scene.summary?.label[2]).toBe(scene.summary?.at[2]);
  expect(scene.anchors.get(LANDED_SPOKE)).toEqual(scene.summary?.at);
  expect(scene.outline).toEqual(expect.arrayContaining([scene.summary?.at, scene.summary?.label]));
  expect(scene.ticks[0]?.ends[0][2]).toBeLessThan(scene.summary?.at[2] ?? 0);
});

test("with no history, Live's skyline draws no summary", () => {
  const scene = layoutTrace3d(traceLive([makeLanded("9", 40, 50, 10)]));

  expect(scene.summary).toBeNull();
  expect(scene.anchors.has(LANDED_SPOKE)).toBe(false);
});

test("in Live with only history, the skyline draws its summary and nothing else", () => {
  const scene = layoutTrace3d(traceLive([makeLanded("7", 0, 10, 10)]));

  expect(scene.blocks).toEqual([]);
  expect(scene.summary).toMatchObject({ id: LANDED_SPOKE, count: 1 });
  expect(scene.anchors.get(LANDED_SPOKE)).toEqual(scene.summary?.at);
  expect(scene.outline).toEqual(expect.arrayContaining([scene.summary?.at, scene.summary?.label]));
  expect(scene.items).toEqual([LANDED_SPOKE]);
});
