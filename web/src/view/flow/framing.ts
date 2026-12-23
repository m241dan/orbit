import { WIDEST_ORRERY_LABEL } from "./labels";
import type { Point3 } from "./space3d";
import type { FlowWindow } from "./window";

export interface Bounds3 {
  readonly min: Point3;
  readonly max: Point3;
}

/**
 * In degrees: `azimuth` turned from the viewer's side towards the time axis's end, `elevation`
 * above the ground.
 */
export interface ViewAngle {
  readonly azimuth: number;
  readonly elevation: number;
}

export type Tab3d = "orbital" | "metro" | "trace";

export const VIEW_ANGLES: Readonly<Record<Tab3d, ViewAngle>> = {
  metro: { azimuth: -35, elevation: 15 },
  trace: { azimuth: -25, elevation: 35 },
  orbital: { azimuth: 0, elevation: 50 },
};

export const FRAME_MARGIN = 0.06;

const LABEL_REACHES: Readonly<Record<Tab3d, Margin>> = {
  metro: { x: 0, y: 0 },
  trace: { x: 0, y: 0 },
  orbital: { x: WIDEST_ORRERY_LABEL, y: 24 },
};

const LEAST_WINDOW = 0.1;

const REFIT_SHARE = 0.1;

const AXES = [0, 1, 2] as const;

export type Corner = "top-left" | "top-right" | "bottom-left" | "bottom-right";

/** `width` and `height` are shares of the view's, from `corner`. */
export interface CardArea {
  readonly corner: Corner;
  readonly width: number;
  readonly height: number;
}

/** In pixels. */
export interface AreaSize {
  readonly width: number;
  readonly height: number;
}

/** In pixels from the view's top left corner. */
export interface ViewBox {
  readonly left: number;
  readonly top: number;
  readonly right: number;
  readonly bottom: number;
}

/** Shares of the view's width and height. */
export interface Margin {
  readonly x: number;
  readonly y: number;
}

/** `aspect` is width over height, `fov` the vertical field of view in degrees. */
export interface FrameView {
  readonly aspect: number;
  readonly fov: number;
  readonly angle: ViewAngle;
  readonly margin: Margin;
  readonly cards: readonly CardArea[];
}

export interface Framing {
  readonly position: Point3;
  readonly target: Point3;
}

export function measureBounds(points: readonly Point3[]): Bounds3 {
  if (points.length === 0) {
    return { min: [0, 0, 0], max: [0, 0, 0] };
  }
  const least = (axis: (typeof AXES)[number]) => findLeast(points, (point) => point[axis]);
  const most = (axis: (typeof AXES)[number]) => findMost(points, (point) => point[axis]);
  return {
    min: [least(0), least(1), least(2)],
    max: [most(0), most(1), most(2)],
  };
}

function findMost<T>(items: readonly T[], measure: (item: T) => number): number {
  return items.reduce((most, item) => Math.max(most, measure(item)), -Infinity);
}

function findLeast<T>(items: readonly T[], measure: (item: T) => number): number {
  return items.reduce((least, item) => Math.min(least, measure(item)), Infinity);
}

export function findCentre({ min, max }: Bounds3): Point3 {
  return [(min[0] + max[0]) / 2, (min[1] + max[1]) / 2, (min[2] + max[2]) / 2];
}

export function measureMargin(tab: Tab3d, size: AreaSize): Margin {
  const reach = LABEL_REACHES[tab];
  return {
    x: FRAME_MARGIN + reach.x / Math.max(1, size.width),
    y: FRAME_MARGIN + reach.y / Math.max(1, size.height),
  };
}

export function readCardArea(box: ViewBox, { width, height }: AreaSize): CardArea | null {
  if (box.right <= box.left || box.bottom <= box.top) {
    return null;
  }
  const left = box.left + box.right < width;
  const top = box.top + box.bottom < height;
  return {
    corner: `${top ? "top" : "bottom"}-${left ? "left" : "right"}`,
    width: measureCover(box.left, box.right, width),
    height: measureCover(box.top, box.bottom, height),
  };
}

function measureCover(start: number, end: number, length: number): number {
  return Math.min(1, (start + end < length ? end : length - start) / length);
}

export function isMuchChanged(from: Bounds3, to: Bounds3): boolean {
  const size = Math.max(
    ...AXES.map((axis) => Math.max(from.max[axis] - from.min[axis], to.max[axis] - to.min[axis])),
  );
  const moved = Math.max(
    ...AXES.flatMap((axis) => [
      Math.abs(to.min[axis] - from.min[axis]),
      Math.abs(to.max[axis] - from.max[axis]),
    ]),
  );
  return moved > REFIT_SHARE * Math.max(size, Number.EPSILON);
}

export type Hold = "fitted" | "moved";

export interface Framed {
  readonly tab: Tab3d;
  readonly window: FlowWindow;
  readonly bounds: Bounds3;
  readonly now: Point3 | null;
}

export type Refit = "refit" | "follow" | "keep";

const FOLLOWING: ReadonlySet<Tab3d> = new Set(["metro", "trace"]);

export function isFollowing(tab: Tab3d, window: FlowWindow): boolean {
  return window === "live" && FOLLOWING.has(tab);
}

export function decideRefit(framed: Framed | null, hold: Hold, shown: Framed): Refit {
  if (framed === null || framed.tab !== shown.tab || isWindowSwitched(framed, shown)) {
    return "refit";
  }
  if (hold === "fitted" && isMuchChanged(framed.bounds, shown.bounds)) {
    return "refit";
  }
  return decideFollow(hold, shown.window, shown.tab, measureShift(framed.now, shown.now));
}

function isWindowSwitched(framed: Framed, shown: Framed): boolean {
  return framed.window !== shown.window && FOLLOWING.has(shown.tab);
}

function measureShift(from: Point3 | null, to: Point3 | null): number {
  return from === null || to === null
    ? 0
    : Math.hypot(to[0] - from[0], to[1] - from[1], to[2] - from[2]);
}

export function decideFollow(hold: Hold, window: FlowWindow, tab: Tab3d, nowShift: number): Refit {
  return hold === "fitted" && isFollowing(tab, window) && nowShift > 0 ? "follow" : "keep";
}

export function readViewAngle(offset: Vector): ViewAngle {
  const [x, y, z] = offset;
  return {
    azimuth: (Math.atan2(x, z) * 180) / Math.PI,
    elevation: (Math.atan2(y, Math.hypot(x, z)) * 180) / Math.PI,
  };
}

export function selectFitAngle(
  refit: Exclude<Refit, "keep">,
  tab: Tab3d,
  offset: Vector,
): ViewAngle {
  return refit === "follow" ? readViewAngle(offset) : VIEW_ANGLES[tab];
}

export function addNowToOutline(
  outline: readonly Point3[],
  shown: Pick<Framed, "tab" | "window" | "now">,
): readonly Point3[] {
  return shown.now !== null && isFollowing(shown.tab, shown.window)
    ? [...outline, shown.now]
    : outline;
}

export type Vector = readonly [number, number, number];

export interface Axes {
  readonly back: Vector;
  readonly right: Vector;
  readonly up: Vector;
}

function computeDot(first: Vector, second: Vector): number {
  return first[0] * second[0] + first[1] * second[1] + first[2] * second[2];
}

function move(point: Vector, direction: Vector, by: number): Point3 {
  return [point[0] + direction[0] * by, point[1] + direction[1] * by, point[2] + direction[2] * by];
}

export function findAxes(angle: ViewAngle): Axes {
  const turn = (angle.azimuth * Math.PI) / 180;
  const rise = (angle.elevation * Math.PI) / 180;
  const back: Vector = [
    Math.sin(turn) * Math.cos(rise),
    Math.sin(rise),
    Math.cos(turn) * Math.cos(rise),
  ];
  const right: Vector = [Math.cos(turn), 0, -Math.sin(turn)];
  const up: Vector = [
    -Math.sin(turn) * Math.sin(rise),
    Math.cos(rise),
    -Math.cos(turn) * Math.sin(rise),
  ];
  return { back, right, up };
}

function measureAcross(angle: ViewAngle, direction: Vector): number {
  const { right, up } = findAxes(angle);
  const along = Math.hypot(right[0], up[0]);
  return (right[0] * computeDot(up, direction) - up[0] * computeDot(right, direction)) / along;
}

/**
 * A point on a ring at angle `a`, turned from the scene's up towards its depth, lies across the
 * time axis on the view by its radius times a constant times `cos(a + φ)`.
 */
export function findAcrossPhase(angle: ViewAngle): number {
  return Math.atan2(-measureAcross(angle, [0, 0, 1]), measureAcross(angle, [0, 1, 0]));
}

export function listCorners(bounds: Bounds3): readonly Point3[] {
  const { min, max } = bounds;
  return [0, 1, 2, 3, 4, 5, 6, 7].map(
    (at) =>
      [at & 1 ? max[0] : min[0], at & 2 ? max[1] : min[1], at & 4 ? max[2] : min[2]] as Point3,
  );
}

const CIRCLE_POINTS = 24;

/**
 * `normal` is the scene's axis the circle is square to: `0` across the time axis, `1` on the
 * ground.
 */
export function sampleCircle(centre: Point3, radius: number, normal: 0 | 1): readonly Point3[] {
  return Array.from({ length: CIRCLE_POINTS }, (_, at) => {
    const turn = (2 * Math.PI * at) / CIRCLE_POINTS;
    const [first, second] = [Math.cos(turn) * radius, Math.sin(turn) * radius];
    return normal === 0
      ? ([centre[0], centre[1] + first, centre[2] + second] as Point3)
      : ([centre[0] + first, centre[1], centre[2] + second] as Point3);
  });
}

/**
 * `x` and `y` in shares of the view's half width and height from its middle, right and up; `width`
 * and `height` in shares of the view's.
 */
interface Window {
  readonly x: number;
  readonly y: number;
  readonly width: number;
  readonly height: number;
}

function reserveSides(cards: readonly CardArea[]) {
  const most = (picked: readonly number[]) => Math.max(0, ...picked);
  const on = (part: string, size: "width" | "height") =>
    most(cards.filter((card) => card.corner.includes(part)).map((card) => card[size]));
  return {
    left: on("left", "width"),
    right: on("right", "width"),
    top: on("top", "height"),
    bottom: on("bottom", "height"),
  };
}

type Side = "beside" | "below";

function makeWindow(cards: readonly CardArea[], side: Side, share: number): Window {
  const { left, right, top, bottom } = reserveSides(cards);
  return side === "beside"
    ? {
        x: (left - right) * share,
        y: 0,
        width: Math.max(LEAST_WINDOW, 1 - (left + right) * share),
        height: 1,
      }
    : {
        x: 0,
        y: (bottom - top) * share,
        width: 1,
        height: Math.max(LEAST_WINDOW, 1 - (top + bottom) * share),
      };
}

function measureSpread(view: FrameView): { readonly x: number; readonly y: number } {
  const y = Math.tan((view.fov * Math.PI) / 360);
  return { x: y * view.aspect, y };
}

interface Placed {
  readonly back: number;
  readonly right: number;
  readonly up: number;
}

function placePoints(points: readonly Point3[], centre: Point3, axes: Axes): readonly Placed[] {
  return points.map((point) => {
    const offset: Vector = [point[0] - centre[0], point[1] - centre[1], point[2] - centre[2]];
    return {
      back: computeDot(offset, axes.back),
      right: computeDot(offset, axes.right),
      up: computeDot(offset, axes.up),
    };
  });
}

/** Edges as tangents of the angle from the camera's axis. */
interface Slice {
  readonly low: number;
  readonly high: number;
}

function measureSlice(spread: number, middle: number, size: number, margin: number): Slice {
  const half = Math.max(LEAST_WINDOW, size - 2 * margin);
  return { low: spread * (middle - half), high: spread * (middle + half) };
}

function measureSideDistance(
  placed: readonly Placed[],
  side: "right" | "up",
  slice: Slice,
): number {
  const high = findMost(placed, (each) => each[side] + slice.high * each.back);
  const low = findLeast(placed, (each) => each[side] + slice.low * each.back);
  return (high - low) / (slice.high - slice.low);
}

const SLIDE_HALVINGS = 48;

function findCentredSlide(
  placed: readonly Placed[],
  side: "right" | "up",
  slice: Slice,
  distance: number,
  range: { readonly least: number; readonly most: number; readonly halvings: number },
): number {
  const slide = (range.least + range.most) / 2;
  if (range.halvings === 0) {
    return slide;
  }
  const seen = (each: Placed) => (each[side] - slide) / (distance - each.back);
  const lean = findMost(placed, seen) + findLeast(placed, seen) - slice.low - slice.high;
  const halvings = range.halvings - 1;
  return findCentredSlide(
    placed,
    side,
    slice,
    distance,
    lean > 0 ? { least: slide, most: range.most, halvings } : { ...range, most: slide, halvings },
  );
}

function measureSlide(
  placed: readonly Placed[],
  side: "right" | "up",
  slice: Slice,
  distance: number,
): number {
  const least = findMost(placed, (each) => each[side] - slice.high * (distance - each.back));
  const most = findLeast(placed, (each) => each[side] - slice.low * (distance - each.back));
  return findCentredSlide(placed, side, slice, distance, { least, most, halvings: SLIDE_HALVINGS });
}

interface Fit {
  readonly distance: number;
  readonly right: number;
  readonly up: number;
}

function fitWindow(placed: readonly Placed[], window: Window, view: FrameView): Fit {
  const spread = measureSpread(view);
  const across = measureSlice(spread.x, window.x, window.width, view.margin.x);
  const upward = measureSlice(spread.y, window.y, window.height, view.margin.y);
  const distance = Math.max(
    measureSideDistance(placed, "right", across),
    measureSideDistance(placed, "up", upward),
  );
  return {
    distance,
    right: measureSlide(placed, "right", across, distance),
    up: measureSlide(placed, "up", upward, distance),
  };
}

function isCovered(card: CardArea, x: number, y: number, margin: Margin): boolean {
  const across = card.corner.endsWith("left")
    ? x <= -1 + 2 * (card.width + margin.x)
    : x >= 1 - 2 * (card.width + margin.x);
  const upward = card.corner.startsWith("top")
    ? y >= 1 - 2 * (card.height + margin.y)
    : y <= -1 + 2 * (card.height + margin.y);
  return across && upward;
}

function isClear(placed: readonly Placed[], fit: Fit, view: FrameView): boolean {
  const spread = measureSpread(view);
  return placed.every((each) => {
    const depth = fit.distance - each.back;
    const x = (each.right - fit.right) / (depth * spread.x);
    const y = (each.up - fit.up) / (depth * spread.y);
    return !view.cards.some((card) => isCovered(card, x, y, view.margin));
  });
}

const RESERVE_HALVINGS = 10;

function fitClear(
  placed: readonly Placed[],
  binding: readonly Placed[],
  view: FrameView,
  side: Side,
): Fit {
  const fitShare = (share: number) => fitWindow(binding, makeWindow(view.cards, side, share), view);
  const isShareClear = (share: number) => isClear(placed, fitShare(share), view);
  const whole = fitShare(0);
  return isClear(placed, whole, view)
    ? whole
    : fitShare(findClearShare(isShareClear, { least: 0, most: 1, halvings: RESERVE_HALVINGS }));
}

function findClearShare(
  isShareClear: (share: number) => boolean,
  range: { readonly least: number; readonly most: number; readonly halvings: number },
): number {
  if (range.halvings === 0) {
    return range.most;
  }
  const share = (range.least + range.most) / 2;
  const halvings = range.halvings - 1;
  return findClearShare(
    isShareClear,
    isShareClear(share)
      ? { least: range.least, most: share, halvings }
      : { least: share, most: range.most, halvings },
  );
}

function computeTurn(origin: Placed, pivot: Placed, point: Placed, side: "right" | "up"): number {
  return (
    (pivot[side] - origin[side]) * (point.back - origin.back) -
    (pivot.back - origin.back) * (point[side] - origin[side])
  );
}

function traceChain(sorted: readonly Placed[], side: "right" | "up"): readonly Placed[] {
  const chain: Placed[] = [];
  for (const point of sorted) {
    while (
      chain.length > 1 &&
      computeTurn(
        chain[chain.length - 2] as Placed,
        chain[chain.length - 1] as Placed,
        point,
        side,
      ) <= 0
    ) {
      chain.pop();
    }
    chain.push(point);
  }
  return chain;
}

function listHull(placed: readonly Placed[], side: "right" | "up"): readonly Placed[] {
  const sorted = [...placed].sort((first, second) =>
    first[side] === second[side] ? first.back - second.back : first[side] - second[side],
  );
  return [...traceChain(sorted, side), ...traceChain([...sorted].reverse(), side)];
}

function selectBinding(placed: readonly Placed[]): readonly Placed[] {
  return [...new Set([...listHull(placed, "right"), ...listHull(placed, "up")])];
}

/** Fitting these alone frames `outline` as fitting the whole does, clear of no cards. */
export function listBindingPoints(outline: readonly Point3[], angle: ViewAngle): readonly Point3[] {
  const placed = placePoints(outline, [0, 0, 0], findAxes(angle));
  const binding = new Set(selectBinding(placed));
  const edges = new Set(
    AXES.flatMap((axis) => [
      findIndexOfLeast(outline, (point) => point[axis]),
      findIndexOfLeast(outline, (point) => -point[axis]),
    ]),
  );
  return outline.filter((_, at) => binding.has(placed[at] as Placed) || edges.has(at));
}

function findIndexOfLeast<T>(items: readonly T[], measure: (item: T) => number): number {
  return items.reduce(
    (best, item, at) => (best < 0 || measure(item) < measure(items[best] as T) ? at : best),
    -1,
  );
}

export function fitScene(outline: readonly Point3[], view: FrameView): Framing {
  const axes = findAxes(view.angle);
  const centre = findCentre(measureBounds(outline));
  const placed = placePoints(outline, centre, axes);
  const binding = selectBinding(placed);
  const best = (["beside", "below"] as const)
    .map((side) => fitClear(placed, binding, view, side))
    .reduce((first, second) => (second.distance < first.distance ? second : first));
  const target = move(move(centre, axes.right, best.right), axes.up, best.up);
  return { position: move(target, axes.back, best.distance), target };
}
