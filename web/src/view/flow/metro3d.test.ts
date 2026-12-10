/** Metro's tunnel: where each line's work and review run, its marker, label, ticks and order. */

import type { TaskState } from "../../protocol";
import { type FlowContext, selectFlowTasks } from "./filters";
import { findAxes, measureBounds, type Vector, VIEW_ANGLES } from "./framing";
import {
  buildMetro,
  MAX_METRO_LINES,
  METRO_STATIONS,
  type Metro,
  type MetroLine,
  type MetroStation,
} from "./metro";
import {
  layoutMetro3d,
  type Metro3d,
  type Metro3dPath,
  type Metro3dPathKind,
  STEP,
  TICK_RADIUS,
  TUNNEL_INNER_RADIUS,
  TUNNEL_LANE_GAP,
  TUNNEL_OUTER_RADIUS,
} from "./metro3d";
import type { Point3 } from "./space3d";

/** The column of `station`. */
function findColumn(station: MetroStation): number {
  return METRO_STATIONS.findIndex((each) => each.station === station);
}

/** The line `id` at `row`, standing at `station` as `reach` says, with `extra` fields. */
function makeLine(
  id: string,
  row: number,
  station: MetroStation,
  reach: MetroLine["reach"],
  extra: Partial<MetroLine> = {},
): MetroLine {
  return {
    id,
    title: `Task ${id}`,
    row,
    hue: 2,
    station,
    reach,
    column: findColumn(station),
    reached: findColumn(station),
    reason: null,
    lenses: null,
    mergeNote: null,
    start: 0,
    branch: null,
    fade: 1,
    ...extra,
  };
}

/** The map of `lines`, in order. */
function makeMetro(...lines: MetroLine[]): Metro {
  return {
    columns: METRO_STATIONS.length,
    rows: lines.length,
    lines,
    items: lines.map((each) => each.id),
    chips: { checks: { text: "checks free", column: 2 }, reviews: { text: "", column: 4 } },
    earlier: null,
    stub: null,
    folded: [],
  };
}

/** The path of `kind` of the line `id` in `tunnel`. */
function findPath(tunnel: Metro3d, id: string, kind: Metro3dPathKind): Metro3dPath | undefined {
  return tunnel.paths.find((path) => path.id === id && path.kind === kind);
}

/** The points of the path of `kind` of the line `id` in `tunnel`. */
function listPoints(tunnel: Metro3d, id: string, kind: Metro3dPathKind): readonly Point3[] {
  return findPath(tunnel, id, kind)?.points ?? [];
}

/** How far `point` is from the trunk. */
function measureRadius(point: Point3): number {
  return Math.hypot(point[1], point[2]);
}

/** Whether `point` is on the trunk. */
function isOnTrunk(point: Point3): boolean {
  return measureRadius(point) < 1e-9;
}

const REVIEWED = { lenses: { text: "F B", column: 4 } };

test.each<[string, MetroLine, boolean]>([
  ["a landed line rejoins the trunk", makeLine("7", 0, "done", "passed"), true],
  ["a landed line still under review rejoins the trunk", makeLine("7", 0, "lenses", "here"), true],
  ["an open line at Code doesn't rejoin", makeLine("7", 0, "code", "here"), false],
  ["a line held at Land doesn't rejoin", makeLine("7", 0, "land", "held"), false],
  ["a draft line doesn't rejoin", makeLine("7", 0, "draft", "here"), false],
])("%s, leaving it at its start", (_, each, rejoins) => {
  const work = listPoints(layoutMetro3d(makeMetro(each)), "7", "work");

  expect(work[0]).toEqual([0, 0, 0]);
  expect(isOnTrunk(work.at(-1) as Point3)).toBe(rejoins);
  expect(work.slice(1, rejoins ? -1 : undefined).every((point) => !isOnTrunk(point))).toBe(true);
});

test("a landed line rejoins the trunk at Land", () => {
  const work = listPoints(
    layoutMetro3d(makeMetro(makeLine("7", 0, "done", "passed"))),
    "7",
    "work",
  );

  expect(work.at(-1)).toEqual([findColumn("land") * STEP, 0, 0]);
});

test.each<[string, MetroLine, string]>([
  ["at Code", makeLine("8", 0, "code", "failed"), "code"],
  ["at Checks", makeLine("8", 0, "checks", "failed"), "checks"],
  ["at Merge pass", makeLine("8", 0, "merge", "failed", REVIEWED), "merge"],
])("a line failed %s ends in a red marker there", (_, each, station) => {
  const tunnel = layoutMetro3d(makeMetro(each));
  const [marker] = tunnel.markers;

  expect(marker).toMatchObject({ id: "8", kind: "failed", token: "--error" });
  expect(marker?.at[0]).toBe(findColumn(station as MetroStation) * STEP);
  expect(tunnel.labels[0]?.tone).toBe("error");
});

test.each<[string, MetroLine, object, string]>([
  ["held at Land", makeLine("8", 0, "land", "held"), { kind: "held", token: "--warn" }, "warning"],
  [
    "running at Code",
    makeLine("8", 0, "code", "here"),
    { kind: "head", token: "--running" },
    "plain",
  ],
  ["at Lenses", makeLine("8", 0, "lenses", "here", REVIEWED), { kind: "head" }, "plain"],
  ["at Merge pass", makeLine("8", 0, "merge", "here", REVIEWED), { kind: "node" }, "plain"],
  [
    "waiting at Draft",
    makeLine("8", 0, "draft", "here"),
    { kind: "node", token: "--role-2" },
    "plain",
  ],
])("a line %s is marked so", (_, each, marker, tone) => {
  const tunnel = layoutMetro3d(makeMetro(each));

  expect(tunnel.markers[0]).toMatchObject(marker);
  expect(tunnel.labels[0]?.tone).toBe(tone);
});

test("a landed line with no review ends at its lane's last point, drawing no review", () => {
  const tunnel = layoutMetro3d(makeMetro(makeLine("7", 0, "done", "passed")));
  const work = listPoints(tunnel, "7", "work");

  expect(findPath(tunnel, "7", "review")).toBeUndefined();
  expect(tunnel.markers[0]?.at).toEqual(work.at(-2));
});

test("work paths sit on the inner ring's radius, review activity on the outer", () => {
  const tunnel = layoutMetro3d(
    makeMetro(makeLine("7", 0, "done", "passed", REVIEWED), makeLine("8", 1, "checks", "here")),
  );
  const off = (points: readonly Point3[]) => points.filter((point) => !isOnTrunk(point));

  for (const id of ["7", "8"]) {
    for (const point of off(listPoints(tunnel, id, "work"))) {
      expect(measureRadius(point)).toBeCloseTo(TUNNEL_INNER_RADIUS);
    }
  }
  const review = listPoints(tunnel, "7", "review");
  expect(review).toHaveLength(4);
  expect(isOnTrunk(review[0] as Point3)).toBe(true);
  for (const point of off(review)) {
    expect(measureRadius(point)).toBeCloseTo(TUNNEL_OUTER_RADIUS);
  }
  expect(findPath(tunnel, "7", "review")?.token).toBe("--role-4");
});

/**
 * How far `point` lies across the trunk as the camera first sees the tunnel: projected with the
 * metro view's axes onto the normal of the trunk's direction on the view, up positive.
 */
function measureAcross(point: Point3): number {
  const { right, up } = findAxes(VIEW_ANGLES.metro);
  const onView = (axis: Vector) => axis[0] * point[0] + axis[1] * point[1] + axis[2] * point[2];
  const along = Math.hypot(right[0], up[0]);
  return (right[0] * onView(up) - up[0] * onView(right)) / along;
}

/** `count` lines at Code, a row each. */
function makeLines(count: number): MetroLine[] {
  return Array.from({ length: count }, (_, row) => makeLine(`${row + 1}`, row, "code", "here"));
}

/** The offsets across the trunk of `count` lanes' work, in the order Metro lists them. */
function measureLaneOffsets(count: number): number[] {
  const tunnel = layoutMetro3d(makeMetro(...makeLines(count)));
  return tunnel.items.map((id) => measureAcross(listPoints(tunnel, id, "work")[1] as Point3));
}

/** The gaps between neighbouring `offsets`, from the top down. */
function measureGaps(offsets: readonly number[]): number[] {
  const sorted = [...offsets].sort((first, second) => second - first);
  return sorted.slice(1).map((offset, at) => (sorted[at] as number) - offset);
}

test.each([9, 30])(
  "%i lanes lie evenly spaced across the trunk as the camera first sees them, the first on top",
  (count) => {
    const offsets = measureLaneOffsets(count);
    const sorted = [...offsets].sort((first, second) => second - first);
    const span = (sorted[0] as number) - (sorted.at(-1) as number);

    expect(offsets).toEqual(sorted);
    for (const gap of measureGaps(offsets)) {
      expect(gap).toBeCloseTo(span / (count - 1));
    }
  },
);

test("Metro's most lanes sit at least a readable gap apart across the trunk", () => {
  const gaps = measureGaps(measureLaneOffsets(MAX_METRO_LINES));

  expect(Math.min(...gaps)).toBeGreaterThanOrEqual(TUNNEL_LANE_GAP);
});

test.each([9, 30])("%i lines' labels sit outward on their lanes' side of the trunk", (count) => {
  const tunnel = layoutMetro3d(makeMetro(...makeLines(count)));

  for (const [at, label] of tunnel.labels.entries()) {
    const head = tunnel.markers[at]?.at as Point3;
    const lane = measureAcross(head);
    const push = measureAcross([
      label.at[0] - head[0],
      label.at[1] - head[1],
      label.at[2] - head[2],
    ]);
    expect(Math.sign(push)).toBe(lane < -1e-9 ? -1 : 1);
  }
});

const FIX_FROM_MERGE = makeLine("14", 1, "code", "here", {
  branch: { from: "7", row: 0, column: findColumn("merge"), label: "fix F1", lane: 0 },
});

test("a fix filed from 7's merge pass starts on 7's path, amber, its journey from there", () => {
  const tunnel = layoutMetro3d(
    makeMetro(makeLine("7", 0, "done", "passed", REVIEWED), FIX_FROM_MERGE),
  );
  const fix = findPath(tunnel, "14", "fix");

  expect(fix?.token).toBe("--warn");
  expect(listPoints(tunnel, "7", "review")).toContainEqual(fix?.points[0]);
  expect(fix?.points.at(-1)?.[0]).toBe((findColumn("merge") + findColumn("code")) * STEP);
});

test("a fix of failed checks starts on its fixed line's Checks, on the inner ring", () => {
  const fix = makeLine("9", 1, "draft", "here", {
    branch: { from: "8", row: 0, column: findColumn("checks"), label: "fix of checks", lane: 0 },
  });
  const tunnel = layoutMetro3d(makeMetro(makeLine("8", 0, "checks", "failed"), fix));

  expect(listPoints(tunnel, "8", "work")).toContainEqual(listPoints(tunnel, "9", "fix")[0]);
});

test("a fix of a fix starts where its own fixed line's journey had reached", () => {
  const second = makeLine("15", 2, "draft", "here", {
    branch: { from: "14", row: 1, column: findColumn("checks"), label: "fix of checks", lane: 0 },
  });
  const tunnel = layoutMetro3d(
    makeMetro(makeLine("7", 0, "done", "passed", REVIEWED), FIX_FROM_MERGE, second),
  );

  expect(listPoints(tunnel, "15", "fix")[0]?.[0]).toBe(
    (findColumn("merge") + findColumn("checks")) * STEP,
  );
  expect(tunnel.trunk.to[0]).toBe(7.5 * STEP);
});

test("a fix whose fixed line isn't drawn starts on the trunk; a loop of fixes ends", () => {
  const orphan = makeLine("9", 0, "code", "here", {
    branch: { from: "1", row: 5, column: 2, label: "fix of checks", lane: 0 },
  });
  const loopA = makeLine("2", 1, "code", "here", {
    branch: { from: "3", row: 2, column: 2, label: "fix of checks", lane: 0 },
  });
  const loopB = makeLine("3", 2, "code", "here", {
    branch: { from: "2", row: 1, column: 2, label: "fix of checks", lane: 0 },
  });
  const tunnel = layoutMetro3d(makeMetro(orphan, loopA, loopB));

  expect(listPoints(tunnel, "9", "fix")[0]).toEqual([0, 0, 0]);
  expect(listPoints(tunnel, "2", "fix")[0]?.[0]).toBe(4 * STEP);
});

test("a line's label names it, cut when long, its full title kept, above its head", () => {
  const long = makeLine("7", 0, "code", "here", { title: "token bucket rate limiter for the API" });
  const tunnel = layoutMetro3d(makeMetro(long));
  const [label] = tunnel.labels;

  expect(label?.text).toBe("#7 token bucket rate limiter f…");
  expect(label?.title).toBe("#7 token bucket rate limiter for the API");
  expect(label?.at[1]).toBeGreaterThan(tunnel.markers[0]?.at[1] as number);
});

test("a held or failed line's work takes its warning or error colour, else its hue", () => {
  const tunnel = layoutMetro3d(
    makeMetro(
      makeLine("1", 0, "land", "held"),
      makeLine("2", 1, "code", "failed"),
      makeLine("3", 2, "code", "here", { hue: 5 }),
    ),
  );

  expect(tunnel.paths.map((path) => path.token)).toEqual(["--warn", "--error", "--role-5"]);
});

test("the trunk runs along the time axis through Done, a tick per station, its rings the outline", () => {
  const tunnel = layoutMetro3d(makeMetro());

  expect(tunnel.trunk).toEqual({ from: [-0.5 * STEP, 0, 0], to: [6.5 * STEP, 0, 0] });
  expect(tunnel.ticks.map((tick) => tick.label)).toEqual(METRO_STATIONS.map((each) => each.label));
  expect(tunnel.ticks[2]?.at).toEqual([2 * STEP, 0, 0]);
  const bounds = measureBounds(tunnel.outline);
  expect(bounds.min[0]).toBe(-0.5 * STEP);
  expect(bounds.max[0]).toBe(6.5 * STEP);
  for (const [, y, z] of tunnel.outline) {
    expect(Math.hypot(y, z)).toBeCloseTo(TICK_RADIUS, 9);
  }
  for (const label of tunnel.labels) {
    expect(label.at[1]).toBeLessThan(bounds.max[1]);
  }
});

const NOTHING_HELD: FlowContext = {
  waitingToMerge: [],
  mergeHolds: [],
  heldAgents: [],
  agentTasks: new Map(),
};

test("the item order equals Metro's", () => {
  const tasks: TaskState[] = [
    { id: "7", status: "completed", task: { prompt: "token bucket" } },
    { id: "8", status: "running", task: { prompt: "wire limiter" } },
    { id: "9", status: "error", task: { prompt: "burst tests" }, fixes: "8" },
  ];
  const built = buildMetro(selectFlowTasks(tasks, "all", NOTHING_HELD), NOTHING_HELD);

  expect(layoutMetro3d(built).items).toEqual(built.items);
});
