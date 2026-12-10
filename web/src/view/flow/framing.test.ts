/** Framing Flow's 3D scenes: the camera fitting a scene's bounds, clear of its cards. */

import type { TaskState } from "../../protocol";
import { type FlowContext, selectFlowTasks } from "./filters";
import {
  addNowToOutline,
  type Bounds3,
  type CardArea,
  decideFollow,
  decideRefit,
  FRAME_MARGIN,
  type Framed,
  type FrameView,
  type Framing,
  findAcrossPhase,
  findAxes,
  findCentre,
  fitScene,
  type Hold,
  isMuchChanged,
  listBindingPoints,
  listCorners,
  measureBounds,
  measureMargin,
  type Refit,
  readCardArea,
  readViewAngle,
  sampleCircle,
  selectFitAngle,
  type Tab3d,
  type Vector,
  VIEW_ANGLES,
  type ViewAngle,
} from "./framing";
import { LABEL_INSET, ORRERY_LABEL_CHARS, WIDEST_ORRERY_LABEL } from "./labels";
import { buildOrbital } from "./orbital";
import { layoutOrbital3d, traceOrrery } from "./orbital3d";
import type { Point3 } from "./space3d";
import { buildTrace } from "./trace";
import { layoutTrace3d, type Trace3dNow, traceSkyline } from "./trace3d";
import type { FlowWindow } from "./window";

const NOTHING_HELD: FlowContext = {
  waitingToMerge: [],
  mergeHolds: [],
  heldAgents: [],
  agentTasks: new Map(),
};

/** 10:00 on the day the tasks run. */
const T0 = Date.parse("2026-12-09T10:00:00Z");

/** A landed task `id` that ran from `start` to `end` minutes after `T0`, spending `tokens`. */
function makeLanded(id: string, start: number, end: number, tokens: number): TaskState {
  return {
    id,
    status: "completed",
    task: { prompt: `Task ${id}` },
    commit: `${id}abcdef`,
    started_at: new Date(T0 + start * 60_000).toISOString(),
    ended_at: new Date(T0 + end * 60_000).toISOString(),
    usage: { input_tokens: tokens },
  };
}

/** A box `width` along time, `height` up and `depth` towards the viewer, centred on the origin. */
function makeBox(width: number, height: number, depth: number): Bounds3 {
  return {
    min: [-width / 2, -height / 2, -depth / 2],
    max: [width / 2, height / 2, depth / 2],
  };
}

/** A view of `aspect`, viewing the skyline's way, 8% clear each side, with `cards` over it. */
function makeView(aspect: number, cards: readonly CardArea[] = []): FrameView {
  return {
    aspect,
    fov: 40,
    angle: VIEW_ANGLES.trace,
    margin: { x: FRAME_MARGIN, y: FRAME_MARGIN },
    cards,
  };
}

/** A vector's length. */
function measureLength(vector: readonly number[]): number {
  return Math.hypot(...vector);
}

/** `first` less `second`. */
function computeDifference(first: Point3, second: Point3): Point3 {
  return [first[0] - second[0], first[1] - second[1], first[2] - second[2]];
}

/** The cross product of `first` and `second`. */
function computeCross(first: Point3, second: Point3): Point3 {
  return [
    first[1] * second[2] - first[2] * second[1],
    first[2] * second[0] - first[0] * second[2],
    first[0] * second[1] - first[1] * second[0],
  ];
}

/** `vector` at unit length. */
function normalise(vector: Point3): Point3 {
  const length = measureLength(vector);
  return [vector[0] / length, vector[1] / length, vector[2] / length];
}

/** The dot product of `first` and `second`. */
function computeDot(first: Point3, second: Point3): number {
  return first[0] * second[0] + first[1] * second[1] + first[2] * second[2];
}

/** The camera's axes as `framing` places it: towards it from the target, `back`, its `right` and its `up`. */
function findCameraAxes(framing: Framing) {
  const forward = normalise(computeDifference(framing.target, framing.position));
  const right = normalise(computeCross(forward, [0, 1, 0]));
  return { back: computeDifference([0, 0, 0], forward), right, up: computeCross(right, forward) };
}

/**
 * Where each of `points` lands on the view `framing` gives, from -1 to 1 across and up, under
 * `view`, as a camera looking at the target with the scene's up would see it.
 */
function mapPoints(
  points: readonly Point3[],
  framing: Framing,
  view: FrameView,
): readonly Point3[] {
  const { back, right, up } = findCameraAxes(framing);
  const spread = Math.tan((view.fov * Math.PI) / 360);
  return points.map((point) => {
    const offset = computeDifference(point, framing.position);
    const depth = -computeDot(offset, back);
    return [
      computeDot(offset, right) / (depth * spread * view.aspect),
      computeDot(offset, up) / (depth * spread),
      depth,
    ];
  });
}

/** Where each corner of `bounds` lands on the view `framing` gives, as `mapPoints` says. */
function mapCorners(bounds: Bounds3, framing: Framing, view: FrameView): readonly Point3[] {
  return mapPoints(listCorners(bounds), framing, view);
}

/** The furthest any corner of `bounds` lands from the view's middle, across, `x`, and up, `y`. */
function measureSpan(bounds: Bounds3, framing: Framing, view: FrameView) {
  const points = mapCorners(bounds, framing, view);
  return {
    x: Math.max(...points.map((point) => Math.abs(point[0]))),
    y: Math.max(...points.map((point) => Math.abs(point[1]))),
  };
}

/** How far a view of `framing` stands from its target. */
function measureDistance(framing: Framing): number {
  return measureLength(computeDifference(framing.position, framing.target));
}

/** The furthest from the middle, from -1 to 1, a corner may land inside the margin. */
const INSIDE = 1 - 2 * FRAME_MARGIN;

test.each<[string, number, number]>([
  ["the tunnel's view, turned 35° and raised 15°", -35, 18.1],
  ["a view straight from the side", 0, 0],
])(
  "a ring round the time axis lies across it, from %s, phased by its angle",
  (_, azimuth, phase) => {
    const degrees =
      (findAcrossPhase({ azimuth, elevation: azimuth === 0 ? 0 : 15 }) * 180) / Math.PI;

    expect(degrees).toBeCloseTo(phase, 1);
  },
);

test("a scene twice as wide moves the camera back so its width still fits within the margin", () => {
  const view = makeView(16 / 9);
  const narrow = fitScene(listCorners(makeBox(20, 2, 4)), view);
  const wide = fitScene(listCorners(makeBox(40, 2, 4)), view);

  expect(measureDistance(wide)).toBeGreaterThan(measureDistance(narrow));
  for (const [bounds, framing] of [
    [makeBox(20, 2, 4), narrow],
    [makeBox(40, 2, 4), wide],
  ] as const) {
    const span = measureSpan(bounds, framing, view);
    expect(span.x).toBeLessThanOrEqual(INSIDE + 1e-9);
    expect(span.x).toBeGreaterThan(INSIDE - 1e-6);
  }
});

test("a scene in a taller view fits by its height, its width left room", () => {
  const view = makeView(0.6);
  const bounds = makeBox(4, 12, 4);
  const span = measureSpan(bounds, fitScene(listCorners(bounds), view), view);

  expect(span.y).toBeCloseTo(INSIDE, 6);
  expect(span.x).toBeLessThan(INSIDE);
});

test("with no cards the projected scene sits in the view's middle, viewed from its angle", () => {
  const bounds: Bounds3 = { min: [0, 0, 0], max: [32, 4, 12] };
  const view = makeView(1.5);
  const framing = fitScene(listCorners(bounds), view);
  const back = normalise(computeDifference(framing.position, framing.target));
  const points = mapCorners(bounds, framing, view);
  const middle = (at: 0 | 1) =>
    Math.max(...points.map((point) => point[at])) + Math.min(...points.map((point) => point[at]));

  expect(middle(0)).toBeCloseTo(0, 9);
  expect(middle(1)).toBeCloseTo(0, 9);
  expect(back[1]).toBeCloseTo(Math.sin((35 * Math.PI) / 180), 9);
  expect(back[0]).toBeLessThan(0);
});

test("content whose projected width binds spans 70% to 90% of the view's width", () => {
  const view = makeView(16 / 9);
  const bounds: Bounds3 = { min: [0, 0, 0], max: [32, 3, 10] };
  const points = mapCorners(bounds, fitScene(listCorners(bounds), view), view);
  const span = (at: 0 | 1) =>
    (Math.max(...points.map((point) => point[at])) -
      Math.min(...points.map((point) => point[at]))) /
    2;

  expect(span(0)).toBeGreaterThanOrEqual(0.7);
  expect(span(0)).toBeLessThanOrEqual(0.9);
  expect(span(1)).toBeLessThan(span(0));
});

test("a tall now plane doesn't change the skyline's fit", () => {
  const skyline = layoutTrace3d(
    buildTrace(
      selectFlowTasks(
        [makeLanded("7", 0, 10, 100), makeLanded("8", 10, 20, 400)],
        "all",
        NOTHING_HELD,
      ),
      NOTHING_HELD,
      T0 + 30 * 60_000,
      "session",
      "UTC",
    ),
  );
  const now = skyline.now as Trace3dNow;
  const tall = traceSkyline({ ...skyline, now: { ...now, height: now.height * 10 } });
  const view = makeView(1.5);

  expect(fitScene(tall, view)).toEqual(fitScene(traceSkyline(skyline), view));
});

test("a label offset doesn't change the orrery's fit", () => {
  const orrery = layoutOrbital3d(
    buildOrbital(selectFlowTasks([makeLanded("7", 0, 10, 100)], "all", NOTHING_HELD), NOTHING_HELD),
    new Map(),
  );
  const raised = traceOrrery({
    ...orrery,
    core: { ...orrery.core, at: [0, 20, 0] },
    labels: orrery.labels.map((label) => ({ ...label, at: [40, 20, 40] as const })),
  });
  const view = makeView(1.5);

  expect(fitScene(raised, view)).toEqual(fitScene(traceOrrery(orrery), view));
});

test.each<[string, CardArea["corner"], "x" | "y", number]>([
  ["top right, tall: the scene moves left", "top-right", "x", -1],
  ["top left, tall: the scene moves right", "top-left", "x", 1],
  ["bottom left, wide: the scene moves up", "bottom-left", "y", 1],
  ["top right, wide: the scene moves down", "top-right", "y", -1],
])("a card %s, the target the centre shifted to the card's side", (_, corner, axis, sign) => {
  const tall = axis === "x";
  const card: CardArea = { corner, width: tall ? 0.3 : 0.9, height: tall ? 0.9 : 0.3 };
  const view = makeView(1.5, [card]);
  const bounds = makeBox(10, 2, 6);
  const framing = fitScene(listCorners(bounds), view);
  const points = mapCorners(bounds, framing, view);
  const middle = (at: 0 | 1) =>
    (Math.max(...points.map((point) => point[at])) +
      Math.min(...points.map((point) => point[at]))) /
    2;
  const centre = mapCorners({ min: [0, 0, 0], max: [0, 0, 0] }, framing, view)[0] as Point3;

  expect(framing.target).not.toEqual(findCentre(bounds));
  expect(Math.sign(centre[axis === "x" ? 0 : 1])).toBe(sign);
  expect(Math.sign(middle(axis === "x" ? 0 : 1))).toBe(sign);
});

test("a card beside the scene leaves its share of the view clear of every corner", () => {
  const card: CardArea = { corner: "top-right", width: 0.3, height: 0.9 };
  const view = makeView(1.5, [card]);
  const bounds = makeBox(10, 2, 6);
  const points = mapCorners(bounds, fitScene(listCorners(bounds), view), view);

  const rightmost = Math.max(...points.map((point) => point[0]));
  expect(rightmost).toBeLessThanOrEqual(1 - 2 * card.width - 2 * FRAME_MARGIN + 1e-9);
});

test("cards on both sides are cleared by the widest on each", () => {
  const cards: CardArea[] = [
    { corner: "bottom-left", width: 0.2, height: 0.95 },
    { corner: "top-right", width: 0.3, height: 0.95 },
  ];
  const view = makeView(1.5, cards);
  const bounds = makeBox(10, 2, 6);
  const points = mapCorners(bounds, fitScene(listCorners(bounds), view), view);

  expect(Math.min(...points.map((point) => point[0]))).toBeGreaterThan(-1 + 2 * 0.2);
  expect(Math.max(...points.map((point) => point[0]))).toBeLessThan(1 - 2 * 0.3);
});

test("a small card in a corner the projected scene doesn't reach leaves the fit as with no cards", () => {
  const card: CardArea = { corner: "top-right", width: 0.2, height: 0.1 };
  const outline = listCorners(makeBox(10, 1, 6));

  expect(fitScene(outline, makeView(1.5, [card]))).toEqual(fitScene(outline, makeView(1.5)));
});

test("a card covering part of the band keeps clear only as much as the scene needs", () => {
  const card: CardArea = { corner: "top-right", width: 0.3, height: 0.4 };
  const view = makeView(1.5, [card]);
  const bounds = makeBox(10, 2, 6);
  const framing = fitScene(listCorners(bounds), view);
  const tall = fitScene(listCorners(bounds), makeView(1.5, [{ ...card, height: 0.95 }]));
  const covered = mapCorners(bounds, framing, view).filter(
    (point) =>
      point[0] >= 1 - 2 * (card.width + FRAME_MARGIN) &&
      point[1] >= 1 - 2 * (card.height + FRAME_MARGIN),
  );

  expect(measureDistance(framing)).toBeLessThan(measureDistance(tall));
  expect(covered).toEqual([]);
});

/** The corners of 625 blocks, 25 rows to a step along time, of heights varying by row and step. */
function makeCity(): readonly Point3[] {
  return Array.from({ length: 625 }, (_, at) => {
    const [step, row] = [Math.floor(at / 25), at % 25];
    const height = 1 + ((step * 7 + row * 3) % 11);
    return listCorners({
      min: [step * 2, 0, row * 1.5],
      max: [step * 2 + 1.6, height, row * 1.5 + 1],
    });
  }).flat();
}

/** Whether `first` and `second` stand and look at the same points, to well under a pixel. */
function checkSameFraming(first: Framing, second: Framing): void {
  for (const at of [0, 1, 2] as const) {
    expect(first.position[at]).toBeCloseTo(second.position[at], 9);
    expect(first.target[at]).toBeCloseTo(second.target[at], 9);
  }
}

test("a city of thousands of points fits as just its binding points do", () => {
  const city = makeCity();
  const view = makeView(16 / 9);
  const binding = listBindingPoints(city, view.angle);

  expect(binding.length).toBeLessThan(city.length / 20);
  checkSameFraming(fitScene(binding, view), fitScene(city, view));
});

test("a city's binding points reach as far as the whole city along every slant of the camera's axes", () => {
  const city = makeCity();
  const view = makeView(16 / 9);
  const { back, right, up } = findCameraAxes(fitScene(city, view));
  const binding = listBindingPoints(city, view.angle);
  const reach = (points: readonly Point3[], side: Point3, slant: number) => {
    const measures = points.map(
      (point) => computeDot(point, side) + slant * computeDot(point, back),
    );
    return [Math.max(...measures), Math.min(...measures)];
  };

  for (const side of [right, up]) {
    for (const slant of [-2, -1, -0.5, -0.25, 0, 0.25, 0.5, 1, 2]) {
      expect(reach(binding, side, slant)).toEqual(reach(city, side, slant));
    }
  }
});

/**
 * A wide low slab with a tall post at its left end, and points inside their hull, between each two
 * of their corners pulled a little towards the middle: the inner points bind no fit, and the ones
 * between the post's top and the slab's far end fill the corner the hull cuts across.
 */
function makeSlabAndPost(): readonly Point3[] {
  const corners = [
    ...listCorners({ min: [-6, 0, -1], max: [6, 1, 1] }),
    ...listCorners({ min: [-6, 0, -1], max: [-4.5, 6, 1] }),
  ];
  const inner = corners.flatMap((first, at) =>
    corners
      .slice(at + 1)
      .flatMap((second) =>
        [0.2, 0.4, 0.6, 0.8].map((share) =>
          findBetween(findBetween(first, second, share), [0, 1, 0], 0.01),
        ),
      ),
  );
  return [...corners, ...inner];
}

/** The point `share` of the way from `from` to `to`. */
function findBetween(from: Point3, to: Point3, share: number): Point3 {
  return [
    from[0] + (to[0] - from[0]) * share,
    from[1] + (to[1] - from[1]) * share,
    from[2] + (to[2] - from[2]) * share,
  ];
}

test("a card covering part of the band keeps every point of the outline out from under it, not just its hull's", () => {
  const card: CardArea = { corner: "top-right", width: 0.3, height: 0.4 };
  const view = makeView(1.5, [card]);
  const outline = makeSlabAndPost();
  const covered = mapPoints(outline, fitScene(outline, view), view).filter(
    (point) =>
      point[0] >= 1 - 2 * (card.width + FRAME_MARGIN) &&
      point[1] >= 1 - 2 * (card.height + FRAME_MARGIN),
  );

  expect(covered).toEqual([]);
});

test("a card forcing a partial reserve frames the scene where the band's least clear share does", () => {
  const card: CardArea = { corner: "top-right", width: 0.3, height: 0.4 };
  const framing = fitScene(listCorners(makeBox(10, 2, 6)), makeView(1.5, [card]));

  checkSameFraming(framing, {
    position: [-5.488059430506629, 10.226650349676945, 12.18849751553881],
    target: [0.33291416970127835, 0.582273938214434, -0.29462065421048966],
  });
});

test("the bounds of points hold them all; of none, a point at the origin", () => {
  expect(
    measureBounds([
      [1, 5, -2],
      [-3, 0, 4],
    ]),
  ).toEqual({ min: [-3, 0, -2], max: [1, 5, 4] });
  expect(measureBounds([])).toEqual({ min: [0, 0, 0], max: [0, 0, 0] });
});

test.each<[string, Tab3d, number, number]>([
  ["the tunnel keeps only the frame's", "metro", 0, 0],
  ["the skyline keeps only the frame's", "trace", 0, 0],
  [
    "the orrery keeps room for its labels past its rings, besides",
    "orbital",
    WIDEST_ORRERY_LABEL / 1000,
    0.024,
  ],
])("the margin: %s", (_, tab, across, up) => {
  const margin = measureMargin(tab, { width: 1000, height: 1000 });

  expect(margin.x).toBeCloseTo(FRAME_MARGIN + across, 9);
  expect(margin.y).toBeCloseTo(FRAME_MARGIN + up, 9);
});

test("a side of no pixels counts as one, so the margin stays finite", () => {
  const margin = measureMargin("orbital", { width: 0, height: 1000 });

  expect(margin.x).toBeCloseTo(FRAME_MARGIN + WIDEST_ORRERY_LABEL, 9);
  expect(margin.y).toBeCloseTo(FRAME_MARGIN + 0.024, 9);
});

test("the orrery's reach across is a whole cut label's width, wider than half of one", () => {
  const width = ORRERY_LABEL_CHARS * 0.62 * 11 + LABEL_INSET;

  expect(WIDEST_ORRERY_LABEL).toBeCloseTo(width, 9);
  expect(measureMargin("orbital", { width: 1000, height: 1000 }).x - FRAME_MARGIN).toBeCloseTo(
    width / 1000,
    9,
  );
  expect(width).toBeGreaterThan(72);
});

test("a fitted ring leaves a whole cut label's width clear past its left and right extremes", () => {
  const [width, height] = [816, 793];
  const view: FrameView = {
    aspect: width / height,
    fov: 40,
    angle: VIEW_ANGLES.orbital,
    margin: measureMargin("orbital", { width, height }),
    cards: [],
  };
  const ring = sampleCircle([0, 0, 0], 9, 1);
  const across = mapPoints(ring, fitScene(ring, view), view).map(
    (point) => ((point[0] + 1) / 2) * width,
  );

  expect(Math.min(...across)).toBeGreaterThanOrEqual(WIDEST_ORRERY_LABEL);
  expect(width - Math.max(...across)).toBeGreaterThanOrEqual(WIDEST_ORRERY_LABEL);
});

test.each<[string, Parameters<typeof readCardArea>[0], CardArea | null]>([
  [
    "top left",
    { left: 20, top: 16, right: 320, bottom: 266 },
    { corner: "top-left", width: 0.4, height: 0.3325 },
  ],
  [
    "bottom right",
    { left: 550, top: 560, right: 780, bottom: 784 },
    { corner: "bottom-right", width: 0.3125, height: 0.3 },
  ],
  ["nowhere, covering nothing,", { left: 0, top: 0, right: 0, bottom: 0 }, null],
])("a card's box at the %s reads as its corner and its cover", (_, box, area) => {
  expect(readCardArea(box, { width: 800, height: 800 })).toEqual(area);
});

test.each<[string, Bounds3, boolean]>([
  ["unchanged", makeBox(10, 2, 4), false],
  ["a twentieth wider", makeBox(10.5, 2, 4), false],
  ["two fifths wider", makeBox(14, 2, 4), true],
  ["moved a fifth along", { min: [-3, -1, -2], max: [7, 1, 2] }, true],
])("bounds %s are much changed: %s", (_, to, changed) => {
  expect(isMuchChanged(makeBox(10, 2, 4), to)).toBe(changed);
});

test("bounds of a single point change much once they move at all", () => {
  const point: Bounds3 = { min: [1, 1, 1], max: [1, 1, 1] };

  expect(isMuchChanged(point, point)).toBe(false);
  expect(isMuchChanged(point, { min: [1, 1, 1], max: [2, 1, 1] })).toBe(true);
});

/** What a `tab` scene in `window` within `bounds`, its now plane at `now`, shows the camera. */
function frame(
  tab: Tab3d,
  bounds: Bounds3,
  window: FlowWindow = "session",
  now: Point3 | null = null,
): Framed {
  return { tab, window, bounds, now };
}

test.each<[string, Framed | null, Hold, Framed, Refit]>([
  ["nothing framed yet", null, "fitted", frame("trace", makeBox(10, 2, 4)), "refit"],
  [
    "the tab changed, the camera fitted",
    frame("metro", makeBox(10, 2, 4)),
    "fitted",
    frame("trace", makeBox(10, 2, 4)),
    "refit",
  ],
  [
    "the tab changed, the camera moved",
    frame("metro", makeBox(10, 2, 4)),
    "moved",
    frame("trace", makeBox(10, 2, 4)),
    "refit",
  ],
  [
    "the same tab, fitted, the bounds much changed",
    frame("trace", makeBox(10, 2, 4)),
    "fitted",
    frame("trace", makeBox(14, 2, 4)),
    "refit",
  ],
  [
    "the same tab, fitted, the bounds barely changed",
    frame("trace", makeBox(10, 2, 4)),
    "fitted",
    frame("trace", makeBox(10.5, 2, 4)),
    "keep",
  ],
  [
    "the same tab, moved, the bounds much changed",
    frame("trace", makeBox(10, 2, 4)),
    "moved",
    frame("trace", makeBox(14, 2, 4)),
    "keep",
  ],
  [
    "the framed tab shown again after a move",
    frame("trace", makeBox(10, 2, 4)),
    "moved",
    frame("trace", makeBox(10, 2, 4)),
    "keep",
  ],
  [
    "Live Metro, fitted, its now plane moved",
    frame("metro", makeBox(10, 2, 4), "live", [10, 0, 0]),
    "fitted",
    frame("metro", makeBox(10, 2, 4), "live", [10.2, 0, 0]),
    "follow",
  ],
  [
    "Live Trace, fitted, its now plane moved",
    frame("trace", makeBox(10, 2, 4), "live", [10, 0, 0]),
    "fitted",
    frame("trace", makeBox(10, 2, 4), "live", [10, 0, 0.5]),
    "follow",
  ],
  [
    "Live Metro, fitted, its now plane moved and the bounds much changed",
    frame("metro", makeBox(10, 2, 4), "live", [10, 0, 0]),
    "fitted",
    frame("metro", makeBox(14, 2, 4), "live", [14, 0, 0]),
    "refit",
  ],
  [
    "Live Trace, nothing framed yet",
    null,
    "fitted",
    frame("trace", makeBox(10, 2, 4), "live", [10, 0, 0]),
    "refit",
  ],
  [
    "the tab changed to Live Trace, its now plane moved",
    frame("metro", makeBox(10, 2, 4), "live", [10, 0, 0]),
    "fitted",
    frame("trace", makeBox(10, 2, 4), "live", [10.2, 0, 0]),
    "refit",
  ],
  [
    "the window switched to Live on Metro, fitted, its now plane moved",
    frame("metro", makeBox(10, 2, 4), "session", [10, 0, 0]),
    "fitted",
    frame("metro", makeBox(10, 2, 4), "live", [10.2, 0, 0]),
    "refit",
  ],
  [
    "Live Metro, fitted, its now plane where it was",
    frame("metro", makeBox(10, 2, 4), "live", [10, 0, 0]),
    "fitted",
    frame("metro", makeBox(10, 2, 4), "live", [10, 0, 0]),
    "keep",
  ],
  [
    "Live Metro, moved, its now plane moved",
    frame("metro", makeBox(10, 2, 4), "live", [10, 0, 0]),
    "moved",
    frame("metro", makeBox(10, 2, 4), "live", [10.2, 0, 0]),
    "keep",
  ],
  [
    "Session Metro, fitted, its now plane moved and the bounds barely",
    frame("metro", makeBox(10, 2, 4), "session", [10, 0, 0]),
    "fitted",
    frame("metro", makeBox(10.5, 2, 4), "session", [10.5, 0, 0]),
    "keep",
  ],
  [
    "Live Orbital, fitted, the bounds barely changed",
    frame("orbital", makeBox(10, 2, 4), "live"),
    "fitted",
    frame("orbital", makeBox(10.5, 2, 4), "live"),
    "keep",
  ],
  [
    "the window switched on Metro after a move",
    frame("metro", makeBox(10, 2, 4), "session", [10, 0, 0]),
    "moved",
    frame("metro", makeBox(10, 2, 4), "live", [10, 0, 0]),
    "refit",
  ],
  [
    "the window switched on Orbital after a move",
    frame("orbital", makeBox(10, 2, 4), "session"),
    "moved",
    frame("orbital", makeBox(10, 2, 4), "live"),
    "keep",
  ],
  [
    "Live Metro, fitted, its now plane gone",
    frame("metro", makeBox(10, 2, 4), "live", [10, 0, 0]),
    "fitted",
    frame("metro", makeBox(10, 2, 4), "live"),
    "keep",
  ],
])("with %s, the camera does: %s", (_, framed, hold, shown, refit) => {
  expect(decideRefit(framed, hold, shown)).toBe(refit);
});

test.each<[string, Hold, FlowWindow, Tab3d, number, Refit]>([
  ["fitted, Live, Metro, now moved", "fitted", "live", "metro", 0.2, "follow"],
  ["fitted, Live, Trace, now moved", "fitted", "live", "trace", 0.2, "follow"],
  ["fitted, Live, Metro, now still", "fitted", "live", "metro", 0, "keep"],
  ["moved, Live, Metro, now moved", "moved", "live", "metro", 0.2, "keep"],
  ["fitted, Session, Metro, now moved", "fitted", "session", "metro", 0.2, "keep"],
  ["fitted, Live, Orbital, now moved", "fitted", "live", "orbital", 0.2, "keep"],
])("following now %s, the camera does: %s", (_, hold, window, tab, nowShift, refit) => {
  expect(decideFollow(hold, window, tab, nowShift)).toBe(refit);
});

test.each<[string, Tab3d, FlowWindow, Point3 | null, number]>([
  ["Live Metro adds its now plane", "metro", "live", [32, 0, 0], 3],
  ["Live Trace adds its now plane", "trace", "live", [32, 0, 0], 3],
  ["Session Metro leaves it out", "metro", "session", [32, 0, 0], 2],
  ["Live Orbital has none to add", "orbital", "live", [32, 0, 0], 2],
  ["Live Trace without a now plane adds nothing", "trace", "live", null, 2],
])("the fitted outline: %s", (_, tab, window, now, count) => {
  const outline: readonly Point3[] = [
    [0, 0, 0],
    [2, 1, 1],
  ];

  const fitted = addNowToOutline(outline, { tab, window, now });

  expect(fitted).toHaveLength(count);
  expect(fitted.slice(0, 2)).toEqual(outline);
});

test.each<[string, Vector, ViewAngle]>([
  ["in front", [0, 0, 5], { azimuth: 0, elevation: 0 }],
  ["to the right", [3, 0, 0], { azimuth: 90, elevation: 0 }],
  ["above and behind", [0, 2, -2], { azimuth: 180, elevation: 45 }],
])("a camera standing %s of its target views from its angle", (_, offset, angle) => {
  const read = readViewAngle(offset);

  expect(read.azimuth).toBeCloseTo(angle.azimuth);
  expect(read.elevation).toBeCloseTo(angle.elevation);
});

test("the angle a camera is read to view from gives back the direction it stands in", () => {
  const { back } = findAxes(readViewAngle([2, 1.5, -4]));
  const length = Math.hypot(2, 1.5, -4);

  expect(back.map((each) => each * length)).toEqual([
    expect.closeTo(2),
    expect.closeTo(1.5),
    expect.closeTo(-4),
  ]);
});

test("a follow fits from the camera's own angle, any other refit from the tab's", () => {
  const offset: Vector = [3, 0, 0];

  expect(selectFitAngle("follow", "metro", offset)).toEqual(readViewAngle(offset));
  expect(selectFitAngle("refit", "metro", offset)).toEqual(VIEW_ANGLES.metro);
  expect(selectFitAngle("refit", "trace", offset)).toEqual(VIEW_ANGLES.trace);
});
