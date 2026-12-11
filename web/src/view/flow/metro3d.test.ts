/** Metro's tunnel: where each line's work and review run, its marker, label, ticks and order. */

import type { TaskState } from "../../protocol";
import type { TaskStatus } from "../tasks";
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
  MIN_SPAN,
  NOW_SLIVER,
  TICK_LABEL_RISE,
  TICK_RADIUS,
  TUNNEL_INNER_RADIUS,
  TUNNEL_LANE_GAP,
  TUNNEL_LENGTH,
  TUNNEL_OUTER_RADIUS,
} from "./metro3d";
import { LANDED_SPOKE } from "./orbital";
import type { Point3 } from "./space3d";
import { type FlowWindow, LIVE_WINDOW, METRO_AXIS_STEP } from "./window";

/** Where a line's last stop up to now sits: `NOW_SLIVER` short of it. */
const UP_TO_NOW = TUNNEL_LENGTH - NOW_SLIVER;

/** The time the tunnel is laid out at, and a minute, in milliseconds. */
const NOW = Date.parse("2026-12-10T12:00:00Z");
const MINUTE = 60_000;

/** The time `minutes` before `NOW`. */
function findTimeAgo(minutes: number): number {
  return NOW - minutes * MINUTE;
}

/** Where along the trunk the time `minutes` before `NOW` lands on Live's axis. */
function placeAgo(minutes: number): number {
  return ((LIVE_WINDOW - minutes * MINUTE) / LIVE_WINDOW) * TUNNEL_LENGTH;
}

/** The column of `station`. */
function findColumn(station: MetroStation): number {
  return METRO_STATIONS.findIndex((each) => each.station === station);
}

/** The line `id` at `row`, standing at `station` as `reach` says, untimed, with `extra` fields. */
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
    started: null,
    ended: null,
    ...extra,
  };
}

/** The map of `lines`, in order, in `window` at `NOW`. */
function makeWindowMetro(window: FlowWindow, ...lines: MetroLine[]): Metro {
  return {
    columns: METRO_STATIONS.length,
    rows: lines.length,
    lines,
    items: lines.map((each) => each.id),
    chips: { checks: { text: "checks free", column: 2 }, reviews: { text: "", column: 4 } },
    leftOut: null,
    history: null,
    window,
    axisEnd: NOW,
  };
}

/** The map of `lines`, in order, in Live at `NOW`. */
function makeMetro(...lines: MetroLine[]): Metro {
  return makeWindowMetro("live", ...lines);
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

/** A line landed `minutes` before `NOW`, having started 20 minutes before it. */
const LANDED = { started: findTimeAgo(20), ended: findTimeAgo(5) };

test.each<[string, MetroLine, boolean]>([
  ["a landed line rejoins the trunk", makeLine("7", 0, "done", "passed", LANDED), true],
  [
    "a landed line still under review rejoins the trunk",
    makeLine("7", 0, "lenses", "here", LANDED),
    true,
  ],
  ["an open line at Code doesn't rejoin", makeLine("7", 0, "code", "here"), false],
  ["a line held at Land doesn't rejoin", makeLine("7", 0, "land", "held", LANDED), false],
  ["a draft line doesn't rejoin", makeLine("7", 0, "draft", "here"), false],
])("%s, leaving it at its start", (_, each, rejoins) => {
  const work = listPoints(layoutMetro3d(makeMetro(each)), "7", "work");

  expect(isOnTrunk(work[0] as Point3)).toBe(true);
  expect(isOnTrunk(work.at(-1) as Point3)).toBe(rejoins);
  expect(work.slice(1, rejoins ? -1 : undefined).every((point) => !isOnTrunk(point))).toBe(true);
});

test("a line started 20 minutes and landed 5 before now leaves the trunk then and rejoins it then", () => {
  const work = listPoints(
    layoutMetro3d(makeMetro(makeLine("7", 0, "done", "passed", LANDED))),
    "7",
    "work",
  );

  expect(work[0]?.[0]).toBeCloseTo(placeAgo(20));
  expect(work.at(-1)?.[0]).toBeCloseTo(placeAgo(5));
});

test("a running line runs up to the now plane, and an untimed one is a stub at it", () => {
  const tunnel = layoutMetro3d(
    makeMetro(
      makeLine("7", 0, "code", "here", { started: findTimeAgo(10) }),
      makeLine("8", 1, "draft", "here"),
    ),
  );
  const draft = listPoints(tunnel, "8", "work");

  expect(listPoints(tunnel, "7", "work").at(-1)?.[0]).toBe(UP_TO_NOW);
  expect(tunnel.markers.map((marker) => marker.at[0])).toEqual([UP_TO_NOW, UP_TO_NOW]);
  expect(draft[0]?.[0]).toBeCloseTo(TUNNEL_LENGTH - MIN_SPAN);
  expect(draft.every((point) => point[0] >= TUNNEL_LENGTH - MIN_SPAN - 1e-9)).toBe(true);
});

test.each<[string, MetroLine, number]>([
  [
    "a line started 10 s before now",
    makeLine("7", 0, "code", "here", { started: NOW - 10_000 }),
    TUNNEL_LENGTH,
  ],
  [
    "a line landed 5 s after it started",
    makeLine("7", 0, "done", "passed", { started: findTimeAgo(5) - 5_000, ended: findTimeAgo(5) }),
    placeAgo(5),
  ],
])("%s still runs MIN_SPAN long, its stations spread along it", (_, each, to) => {
  const tunnel = layoutMetro3d(makeMetro(each));
  const xs = tunnel.stations
    .filter((station) => station.id === "7")
    .map((station) => station.at[0]);

  expect(listPoints(tunnel, "7", "work")[0]?.[0]).toBeCloseTo(to - MIN_SPAN);
  expect(xs.length).toBeGreaterThan(1);
  expect(xs.every((x, at) => at === 0 || x > (xs[at - 1] as number))).toBe(true);
});

test("a timed line held at Land runs on to the now plane, its marker there", () => {
  const tunnel = layoutMetro3d(makeMetro(makeLine("7", 0, "land", "held", LANDED)));

  expect(listPoints(tunnel, "7", "work").at(-1)?.[0]).toBe(UP_TO_NOW);
  expect(tunnel.markers.map((marker) => marker.at[0])).toEqual([UP_TO_NOW]);
});

test("a line's station markers lie within its span in station order, the review's after", () => {
  const tunnel = layoutMetro3d(
    makeMetro(makeLine("7", 0, "merge", "here", { ...LANDED, ...REVIEWED })),
  );
  const stations = tunnel.stations.filter((each) => each.id === "7");
  const xs = stations.map((each) => each.at[0]);

  expect(stations.map((each) => each.station)).toEqual(
    METRO_STATIONS.slice(0, findColumn("merge") + 1).map((each) => each.station),
  );
  expect(xs).toEqual([...xs].sort((first, second) => first - second));
  for (const x of xs.slice(0, findColumn("land") + 1)) {
    expect(x).toBeGreaterThan(placeAgo(20));
    expect(x).toBeLessThanOrEqual(placeAgo(5) + 1e-9);
  }
  expect(xs.at(-1)).toBe(UP_TO_NOW);
  expect(stations.at(-1)?.token).toBe("--role-4");
});

test("in Live a line started before the window starts at the axis's left end", () => {
  const tunnel = layoutMetro3d(
    makeMetro(makeLine("7", 0, "code", "here", { started: findTimeAgo(45) })),
  );

  expect(listPoints(tunnel, "7", "work")[0]).toEqual([0, 0, 0]);
});

test("in Session the axis starts at the earliest start and ends at now, the now plane's x", () => {
  const tunnel = layoutMetro3d(
    makeWindowMetro(
      "session",
      makeLine("7", 0, "done", "passed", { started: findTimeAgo(120), ended: findTimeAgo(60) }),
      makeLine("8", 1, "code", "here", { started: findTimeAgo(30) }),
    ),
  );

  expect(listPoints(tunnel, "7", "work")[0]?.[0]).toBe(0);
  expect(listPoints(tunnel, "7", "work").at(-1)?.[0]).toBeCloseTo(TUNNEL_LENGTH / 2);
  expect(listPoints(tunnel, "8", "work")[0]?.[0]).toBeCloseTo((3 * TUNNEL_LENGTH) / 4);
  expect(tunnel.now.at).toEqual([TUNNEL_LENGTH, 0, 0]);
  expect(tunnel.now.size).toBe(2 * TICK_RADIUS);
});

test("the now label sits on the now plane's x, above the label of a tick at now", () => {
  const tunnel = layoutMetro3d(makeMetro(), "UTC");

  expect(tunnel.now.label[0]).toBe(tunnel.now.at[0]);
  expect(tunnel.now.label[1]).toBeGreaterThan(TICK_RADIUS + TICK_LABEL_RISE);
  expect(tunnel.now.label[2]).toBe(tunnel.now.at[2]);
});

test("in Session with no line started the axis spans Live's window", () => {
  const tunnel = layoutMetro3d(
    makeWindowMetro("session", makeLine("7", 0, "draft", "here")),
    "UTC",
  );

  expect(tunnel.ticks.map((tick) => tick.label)).toEqual(["11:30", "11:40", "11:50", "12:00"]);
});

test("the axis runs on to a time past now when the control plane's clock runs ahead", () => {
  const ahead = makeLine("7", 0, "done", "passed", {
    started: findTimeAgo(30),
    ended: NOW + 30 * MINUTE,
  });
  const tunnel = layoutMetro3d(makeMetro(ahead));

  expect(listPoints(tunnel, "7", "work").at(-1)?.[0]).toBe(UP_TO_NOW);
  expect(listPoints(tunnel, "7", "work")[0]?.[0]).toBe(0);
});

test("a failed line ends at its end, in a red marker there", () => {
  const tunnel = layoutMetro3d(
    makeMetro(
      makeLine("8", 0, "checks", "failed", { started: findTimeAgo(20), ended: findTimeAgo(10) }),
    ),
  );
  const [marker] = tunnel.markers;

  expect(marker).toMatchObject({ id: "8", kind: "failed", token: "--error" });
  expect(marker?.at[0]).toBeCloseTo(placeAgo(10));
  expect(tunnel.labels[0]?.tone).toBe("error");
});

test("a finished review runs a short way past its landing, up to now; an open one on to now", () => {
  const tunnel = layoutMetro3d(
    makeMetro(
      makeLine("7", 0, "done", "passed", {
        started: findTimeAgo(30),
        ended: findTimeAgo(20),
        ...REVIEWED,
      }),
      makeLine("8", 1, "merge", "failed", {
        started: findTimeAgo(30),
        ended: findTimeAgo(1),
        ...REVIEWED,
      }),
      makeLine("9", 2, "lenses", "here", { ...LANDED, ...REVIEWED }),
    ),
  );
  const end = (id: string) => listPoints(tunnel, id, "review").at(-1)?.[0] as number;

  expect(end("7")).toBeCloseTo(placeAgo(20) + 2);
  expect(end("8")).toBe(UP_TO_NOW);
  expect(end("9")).toBe(UP_TO_NOW);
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
  ["failed at Code", makeLine("8", 0, "code", "failed"), { kind: "failed" }, "error"],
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
  const tunnel = layoutMetro3d(makeMetro(makeLine("7", 0, "done", "passed", LANDED)));
  const work = listPoints(tunnel, "7", "work");

  expect(findPath(tunnel, "7", "review")).toBeUndefined();
  expect(tunnel.markers[0]?.at).toEqual(work.at(-2));
});

test("work paths sit on the inner ring's radius, review activity on the outer", () => {
  const tunnel = layoutMetro3d(
    makeMetro(
      makeLine("7", 0, "done", "passed", { ...LANDED, ...REVIEWED }),
      makeLine("8", 1, "checks", "here"),
    ),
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

const FIX_FROM_MERGE = makeLine("14", 1, "checks", "here", {
  start: findColumn("code"),
  started: findTimeAgo(3),
  branch: { from: "7", row: 0, column: findColumn("merge"), label: "fix F1", lane: 0 },
});

test("a fix filed from 7's merge pass starts on 7's Merge pass marker, amber, running to now", () => {
  const tunnel = layoutMetro3d(
    makeMetro(makeLine("7", 0, "done", "passed", { ...LANDED, ...REVIEWED }), FIX_FROM_MERGE),
  );
  const fix = findPath(tunnel, "14", "fix");
  const merge = tunnel.stations.find((each) => each.id === "7" && each.station === "merge");

  expect(fix?.token).toBe("--warn");
  expect(fix?.points[0]).toEqual(merge?.at);
  expect(fix?.points.at(-1)?.[0]).toBe(UP_TO_NOW);
  expect(tunnel.stations.filter((each) => each.id === "14").map((each) => each.station)).toEqual([
    "code",
    "checks",
  ]);
});

test("a fix of failed checks starts on its fixed line's Checks, on the inner ring", () => {
  const fix = makeLine("9", 1, "draft", "here", {
    branch: { from: "8", row: 0, column: findColumn("checks"), label: "fix of checks", lane: 0 },
  });
  const tunnel = layoutMetro3d(makeMetro(makeLine("8", 0, "checks", "failed"), fix));

  expect(listPoints(tunnel, "8", "work")).toContainEqual(listPoints(tunnel, "9", "fix")[0]);
});

test("a fix of a fix starts on its own fixed line's Checks", () => {
  const second = makeLine("15", 2, "draft", "here", {
    branch: { from: "14", row: 1, column: findColumn("checks"), label: "fix of checks", lane: 0 },
  });
  const tunnel = layoutMetro3d(
    makeMetro(makeLine("7", 0, "done", "passed", REVIEWED), FIX_FROM_MERGE, second),
  );

  expect(listPoints(tunnel, "14", "fix")).toContainEqual(listPoints(tunnel, "15", "fix")[0]);
});

/** In Session over 4 hours, 7 landed an hour before now, reviewed, and its fix from Merge pass. */
function layOutFixAfterLanding(
  started: number,
  ended: number,
  from = "7",
): { readonly tunnel: Metro3d; readonly dots: readonly number[] } {
  const fix = makeLine("9", 1, "done", "passed", {
    start: findColumn("code"),
    started: findTimeAgo(started),
    ended: findTimeAgo(ended),
    branch: { from, row: 0, column: findColumn("merge"), label: "fix F1", lane: 0 },
  });
  const source = makeLine("7", 0, "done", "passed", {
    started: findTimeAgo(240),
    ended: findTimeAgo(60),
    ...REVIEWED,
  });
  const tunnel = layoutMetro3d(makeWindowMetro("session", source, fix));
  const dots = tunnel.stations.filter((each) => each.id === "9").map((each) => each.at[0]);
  return { tunnel, dots };
}

test("a fix started just after its fixed line landed never runs back before its branch point", () => {
  const { tunnel, dots } = layOutFixAfterLanding(56, 40);
  const xs = listPoints(tunnel, "9", "fix").map((point) => point[0]);
  const merge = tunnel.stations.find((each) => each.id === "7" && each.station === "merge");

  expect(xs[0]).toBe(merge?.at[0]);
  expect(xs.slice(1).every((x, at) => x >= (xs[at] as number))).toBe(true);
  expect(dots.slice(1).every((x, at) => x > (dots[at] as number))).toBe(true);
});

test("a fix started well after its fixed line's Merge pass keeps its real-time start", () => {
  const branched = layOutFixAfterLanding(30, 10);
  const unbranched = layOutFixAfterLanding(30, 10, "1");

  expect(branched.dots).toEqual(unbranched.dots);
});

/** The x of every point of the path of `kind` of the line `id` in `tunnel`, and of its stations. */
function listXs(
  tunnel: Metro3d,
  id: string,
  kind: Metro3dPathKind,
): { readonly xs: readonly number[]; readonly dots: readonly number[] } {
  return {
    xs: listPoints(tunnel, id, kind).map((point) => point[0]),
    dots: tunnel.stations.filter((each) => each.id === id).map((each) => each.at[0]),
  };
}

/** Whether `xs` never decrease, and `dots` strictly increase, all up to now. */
function isHeldToNow(xs: readonly number[], dots: readonly number[]): boolean {
  return (
    xs.slice(1).every((x, at) => x >= (xs[at] as number)) &&
    dots.slice(1).every((x, at) => x > (dots[at] as number)) &&
    [...xs, ...dots].every((x) => x <= TUNNEL_LENGTH)
  );
}

test("a fix from a merge pass less than MIN_SPAN before now squeezes between it and now", () => {
  const source = makeLine("7", 0, "done", "passed", {
    started: findTimeAgo(20),
    ended: findTimeAgo(1),
    ...REVIEWED,
  });
  const fix = makeLine("9", 1, "checks", "here", {
    start: findColumn("code"),
    started: findTimeAgo(10 / 60),
    branch: { from: "7", row: 0, column: findColumn("merge"), label: "fix F1", lane: 0 },
  });
  const tunnel = layoutMetro3d(makeMetro(source, fix));
  const merge = tunnel.stations.find((each) => each.id === "7" && each.station === "merge");
  const { xs, dots } = listXs(tunnel, "9", "fix");

  expect(merge?.at[0]).toBeGreaterThan(TUNNEL_LENGTH - MIN_SPAN);
  expect(xs[0]).toBe(merge?.at[0]);
  expect(dots).toHaveLength(2);
  expect(isHeldToNow(xs, dots)).toBe(true);
});

test.each<[string, MetroLine, MetroStation]>([
  [
    "a line failed at Checks 20 s ago",
    makeLine("8", 0, "checks", "failed", { started: findTimeAgo(10), ended: findTimeAgo(1 / 3) }),
    "checks",
  ],
  ["a line running Checks now", makeLine("8", 0, "checks", "here"), "draft"],
])("a fix of %s never runs past now nor back before its branch point", (_, source, station) => {
  const fix = makeLine("9", 1, station, "here", {
    start: findColumn(station === "draft" ? "draft" : "code"),
    started: findTimeAgo(10 / 60),
    branch: { from: "8", row: 0, column: findColumn("checks"), label: "fix of checks", lane: 0 },
  });
  const tunnel = layoutMetro3d(makeMetro(source, fix));
  const checks = tunnel.stations.find((each) => each.id === "8" && each.station === "checks");
  const { xs, dots } = listXs(tunnel, "9", "fix");

  expect(checks?.at[0]).toBeGreaterThan(TUNNEL_LENGTH - MIN_SPAN);
  expect(xs[0]).toBe(checks?.at[0]);
  expect(isHeldToNow(xs, dots)).toBe(true);
});

test("a reviewed line landed less than MIN_SPAN before now keeps its review and fix up to now", () => {
  const source = makeLine("7", 0, "merge", "here", {
    started: findTimeAgo(20),
    ended: NOW - (MIN_SPAN / 2 / TUNNEL_LENGTH) * LIVE_WINDOW,
    ...REVIEWED,
  });
  const fix = makeLine("9", 1, "code", "here", {
    start: findColumn("code"),
    started: findTimeAgo(1 / 60),
    branch: { from: "7", row: 0, column: findColumn("merge"), label: "fix F1", lane: 0 },
  });
  const tunnel = layoutMetro3d(makeMetro(source, fix));
  const review = listXs(tunnel, "7", "review");
  const merge = tunnel.stations.find((each) => each.id === "7" && each.station === "merge");
  const { xs, dots } = listXs(tunnel, "9", "fix");

  expect(isHeldToNow(review.xs, review.dots)).toBe(true);
  expect(xs[0]).toBe(merge?.at[0]);
  expect(isHeldToNow(xs, dots)).toBe(true);
  expect(dots.every((x) => x > (merge?.at[0] as number))).toBe(true);
});

test("a fix of checks running now that has reached Checks keeps its dots apart, up to now", () => {
  const fix = makeLine("9", 1, "checks", "here", {
    start: findColumn("code"),
    started: findTimeAgo(1 / 60),
    branch: { from: "8", row: 0, column: findColumn("checks"), label: "fix of checks", lane: 0 },
  });
  const tunnel = layoutMetro3d(makeMetro(makeLine("8", 0, "checks", "here"), fix));
  const checks = tunnel.stations.find((each) => each.id === "8" && each.station === "checks");
  const { xs, dots } = listXs(tunnel, "9", "fix");

  expect(dots).toHaveLength(2);
  expect(isHeldToNow(xs, dots)).toBe(true);
  expect(dots.every((x) => x > (checks?.at[0] as number))).toBe(true);
});

test("a line landed at now keeps its open review's dots apart, up to now", () => {
  const source = makeLine("7", 0, "merge", "here", {
    started: findTimeAgo(20),
    ended: NOW,
    ...REVIEWED,
  });
  const { xs, dots } = listXs(layoutMetro3d(makeMetro(source)), "7", "review");

  expect(xs).toHaveLength(3);
  expect(isHeldToNow(xs, dots)).toBe(true);
});

test("fixes branching from each other in a loop are still both laid out", () => {
  const first = makeLine("9", 0, "code", "here", {
    started: findTimeAgo(10),
    branch: { from: "10", row: 1, column: findColumn("code"), label: "fix of checks", lane: 0 },
  });
  const second = makeLine("10", 1, "code", "here", {
    started: findTimeAgo(10),
    branch: { from: "9", row: 0, column: findColumn("code"), label: "fix of checks", lane: 0 },
  });
  const tunnel = layoutMetro3d(makeMetro(first, second));

  expect(findPath(tunnel, "9", "fix")).toBeDefined();
  expect(findPath(tunnel, "10", "fix")).toBeDefined();
});

test("a fix whose fixed line isn't drawn, or hasn't reached where it was filed, starts on the trunk", () => {
  const orphan = makeLine("9", 0, "code", "here", {
    started: findTimeAgo(10),
    branch: { from: "1", row: 5, column: 2, label: "fix of checks", lane: 0 },
  });
  const early = makeLine("2", 1, "code", "here", {
    branch: { from: "3", row: 2, column: 2, label: "fix of checks", lane: 0 },
  });
  const tunnel = layoutMetro3d(makeMetro(orphan, early, makeLine("3", 2, "code", "here")));

  expect(listPoints(tunnel, "9", "fix")[0]?.[0]).toBeCloseTo(placeAgo(10));
  expect(isOnTrunk(listPoints(tunnel, "9", "fix")[0] as Point3)).toBe(true);
  expect(isOnTrunk(listPoints(tunnel, "2", "fix")[0] as Point3)).toBe(true);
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

test("the trunk runs along the time axis to now, a tick per round time, its rings the outline", () => {
  const tunnel = layoutMetro3d(makeMetro(), "UTC");

  expect(tunnel.trunk).toEqual({ from: [0, 0, 0], to: [TUNNEL_LENGTH, 0, 0] });
  expect(tunnel.ticks.map((tick) => tick.label)).toEqual(["11:30", "11:40", "11:50", "12:00"]);
  expect(tunnel.ticks[1]?.at[0]).toBeCloseTo(placeAgo(20));
  expect(tunnel.now.at).toEqual(tunnel.trunk.to);
  const bounds = measureBounds(tunnel.outline);
  expect(bounds.min[0]).toBe(0);
  expect(bounds.max[0]).toBe(TUNNEL_LENGTH);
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

/** What `tunnel` lays out for every line but `id`: their paths, stations, markers and labels. */
function listOthers(tunnel: Metro3d, id: string): readonly unknown[] {
  return [tunnel.paths, tunnel.stations, tunnel.markers, tunnel.labels].map((parts) =>
    parts.filter((part) => part.id !== id),
  );
}

test("within one axis step, a line changing leaves every other line laid out as it was", () => {
  const timed = (id: string, status: TaskStatus, minutes: number): TaskState => ({
    id,
    status,
    task: { prompt: `Task ${id}` },
    started_at: new Date(findTimeAgo(minutes)).toISOString(),
  });
  const before = [timed("7", "completed", 20), timed("8", "running", 10), timed("9", "running", 5)];
  const after = before.map((task) =>
    task.id === "8" ? { ...task, status: "verifying" as const } : task,
  );
  const layOut = (tasks: TaskState[], now: number) =>
    layoutMetro3d(
      buildMetro(selectFlowTasks(tasks, "all", NOTHING_HELD), NOTHING_HELD, "live", now),
    );
  const first = layOut(before, NOW + 1_000);
  const second = layOut(after, NOW + METRO_AXIS_STEP - 1_000);

  expect(listOthers(second, "8")).toEqual(listOthers(first, "8"));
  expect(second.ticks).toEqual(first.ticks);
  expect(findPath(second, "8", "work")).not.toEqual(findPath(first, "8", "work"));
});

/** The task `id`, landed, having run from `start` to `end` minutes before `NOW`. */
function makeLandedAgo(id: string, start: number, end: number): TaskState {
  return {
    id,
    status: "completed",
    task: { prompt: `Task ${id}` },
    started_at: new Date(findTimeAgo(start)).toISOString(),
    ended_at: new Date(findTimeAgo(end)).toISOString(),
  };
}

/** Metro's tunnel of `tasks` in Live at `NOW`, nothing held. */
function layOutLive(tasks: TaskState[]): Metro3d {
  return layoutMetro3d(
    buildMetro(selectFlowTasks(tasks, "all", NOTHING_HELD), NOTHING_HELD, "live", NOW),
  );
}

test("in Live, the tasks landed before the window are one summary at the foot, the landed item last", () => {
  const tunnel = layOutLive([
    makeLandedAgo("7", 90, 80),
    makeLandedAgo("8", 70, 60),
    makeLandedAgo("9", 20, 10),
  ]);
  const summary = tunnel.summary;

  expect(summary).toMatchObject({ id: LANDED_SPOKE, count: 2, text: "2 landed earlier" });
  expect(tunnel.items.at(-1)).toBe(LANDED_SPOKE);
  expect(tunnel.markers.map((marker) => marker.id)).toEqual(["9"]);
  expect(summary?.at[0]).toBe(0);
  expect(summary?.at[1]).toBeLessThan(-TUNNEL_OUTER_RADIUS);
  expect(summary?.label[1]).toBeLessThan(summary?.at[1] ?? 0);
  expect(Math.hypot(...(summary?.label ?? [0, 0, 0]))).toBeLessThan(TICK_RADIUS);
});

test("with no history, Live's tunnel draws no summary", () => {
  expect(layOutLive([makeLandedAgo("9", 20, 10)]).summary).toBeNull();
  expect(layoutMetro3d(makeMetro(makeLine("7", 0, "code", "here"))).summary).toBeNull();
});
