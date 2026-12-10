/**
 * Framing Flow's 3D scenes: where the camera stands and what it looks at so that a scene's content,
 * its outline's points projected, fits the view with a margin, from each tab's viewing angle,
 * clear of the cards over the scene.
 */

import { WIDEST_ORRERY_LABEL } from "./labels";
import type { Point3 } from "./space3d";
import type { FlowWindow } from "./window";

/** A box in the scene, its least corner `min` and its greatest `max`. */
export interface Bounds3 {
  readonly min: Point3;
  readonly max: Point3;
}

/**
 * Where the camera views a scene from, in degrees: turned `azimuth` from the viewer's side
 * towards the time axis's end, and raised `elevation` above the ground.
 */
export interface ViewAngle {
  readonly azimuth: number;
  readonly elevation: number;
}

/** The tabs drawn in 3D. */
export type Tab3d = "orbital" | "metro" | "trace";

/**
 * The angle each tab's scene is viewed from at first, as its target shows it: the tunnel from a
 * little above and to the side of its start, the skyline from above at 35°, the orrery at 50°.
 */
export const VIEW_ANGLES: Readonly<Record<Tab3d, ViewAngle>> = {
  metro: { azimuth: -35, elevation: 15 },
  trace: { azimuth: -25, elevation: 35 },
  orbital: { azimuth: 0, elevation: 50 },
};

/**
 * The share of the view's width and height left clear on each side of a fitted scene: what the
 * scene draws past its content, labels and the like, reaches into it.
 */
export const FRAME_MARGIN = 0.06;

/**
 * How far, in pixels, a label at the edge of each tab's scene reaches past its content, across and
 * up: the orrery's name their tasks past its spokes' ends, its outer ones past the outer ring,
 * hung from the side their angle faces, so a side label reaches its whole cut width across; the
 * tunnel's sit inside its rings and the skyline's axis labels are pinned inside its outline.
 */
const LABEL_REACHES: Readonly<Record<Tab3d, Margin>> = {
  metro: { x: 0, y: 0 },
  trace: { x: 0, y: 0 },
  orbital: { x: WIDEST_ORRERY_LABEL, y: 24 },
};

/** The least share of the view a scene is fitted into, however much the cards cover. */
const LEAST_WINDOW = 0.1;

/** How much bounds change, as a share of their size, before the camera fits them again. */
const REFIT_SHARE = 0.1;

/** The scene's three axes, by their index in a point. */
const AXES = [0, 1, 2] as const;

/** A corner of the view a card sits in. */
export type Corner = "top-left" | "top-right" | "bottom-left" | "bottom-right";

/** A card over the scene: its `corner`, and how much of the view's `width` and `height` it covers from there. */
export interface CardArea {
  readonly corner: Corner;
  readonly width: number;
  readonly height: number;
}

/** An area's size in pixels. */
export interface AreaSize {
  readonly width: number;
  readonly height: number;
}

/** A box on the view in pixels from its top left corner: its edges. */
export interface ViewBox {
  readonly left: number;
  readonly top: number;
  readonly right: number;
  readonly bottom: number;
}

/** The share of the view's width, `x`, and height, `y`, kept clear on each side. */
export interface Margin {
  readonly x: number;
  readonly y: number;
}

/**
 * What a scene is framed for: the view's `aspect`, width over height, the camera's vertical field
 * of view `fov` in degrees, the `angle` it views from, the `margin` kept clear, and the `cards`
 * over the scene.
 */
export interface FrameView {
  readonly aspect: number;
  readonly fov: number;
  readonly angle: ViewAngle;
  readonly margin: Margin;
  readonly cards: readonly CardArea[];
}

/** Where the camera stands, `position`, and the point it looks at, `target`. */
export interface Framing {
  readonly position: Point3;
  readonly target: Point3;
}

/** The smallest box holding every one of `points`; a point at the origin for none. */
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

/** The greatest `measure` of any of `items`; minus infinity for none. */
function findMost<T>(items: readonly T[], measure: (item: T) => number): number {
  return items.reduce((most, item) => Math.max(most, measure(item)), -Infinity);
}

/** The least `measure` of any of `items`; infinity for none. */
function findLeast<T>(items: readonly T[], measure: (item: T) => number): number {
  return items.reduce((least, item) => Math.min(least, measure(item)), Infinity);
}

/** The centre of `bounds`. */
export function findCentre({ min, max }: Bounds3): Point3 {
  return [(min[0] + max[0]) / 2, (min[1] + max[1]) / 2, (min[2] + max[2]) / 2];
}

/**
 * The margin a view of `tab`'s scene of `size` keeps: `FRAME_MARGIN` each side, and room for the
 * labels reaching past its content.
 */
export function measureMargin(tab: Tab3d, size: AreaSize): Margin {
  const reach = LABEL_REACHES[tab];
  return {
    x: FRAME_MARGIN + reach.x / Math.max(1, size.width),
    y: FRAME_MARGIN + reach.y / Math.max(1, size.height),
  };
}

/**
 * The card `box` covers on a view of `size`, in the corner nearest its centre, counted from the
 * view's edges; nothing for a box covering nothing.
 */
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

/**
 * The share of a side of `length` pixels a box from `start` to `end` covers, counted from the
 * edge nearer its centre.
 */
function measureCover(start: number, end: number, length: number): number {
  return Math.min(1, (start + end < length ? end : length - start) / length);
}

/** Whether `to` differs from `from` by more than a tenth of their size, at any edge. */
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

/**
 * Whether the camera is where the stage last fitted it, `fitted`, or the user has moved it since,
 * by the pointer, the wheel or flying to an item, `moved`.
 */
export type Hold = "fitted" | "moved";

/**
 * What the camera was last fitted to, or what a scene shows for it to fit: the scene's `tab`, the
 * `window` it was built in, its `bounds`, and where its `now` plane stands, if it has one.
 */
export interface Framed {
  readonly tab: Tab3d;
  readonly window: FlowWindow;
  readonly bounds: Bounds3;
  readonly now: Point3 | null;
}

/**
 * What the camera does as a scene shows: fits it again from its tab's angle, `refit`, fits it
 * again from the angle it views from now, so a turning camera keeps its turn as it follows now,
 * `follow`, or stays where it is, `keep`.
 */
export type Refit = "refit" | "follow" | "keep";

/** The tabs whose camera follows now in Live: Metro's tunnel and Trace's skyline. */
const FOLLOWING: ReadonlySet<Tab3d> = new Set(["metro", "trace"]);

/** Whether the camera follows now on `tab` in `window`: in Live, on Metro or Trace. */
export function isFollowing(tab: Tab3d, window: FlowWindow): boolean {
  return window === "live" && FOLLOWING.has(tab);
}

/**
 * Whether a scene `shown` is fitted again: when nothing was fitted yet, the tab changed, or the
 * window changed on a tab that follows now; else, while the camera, by `hold`, stayed where
 * fitted, when its bounds much changed from those `framed` or, by `decideFollow`, its now plane
 * moved.
 */
export function decideRefit(framed: Framed | null, hold: Hold, shown: Framed): Refit {
  if (framed === null || framed.tab !== shown.tab || isWindowSwitched(framed, shown)) {
    return "refit";
  }
  if (hold === "fitted" && isMuchChanged(framed.bounds, shown.bounds)) {
    return "refit";
  }
  return decideFollow(hold, shown.window, shown.tab, measureShift(framed.now, shown.now));
}

/** Whether `shown` is in another window than `framed`, on a tab that follows now in Live. */
function isWindowSwitched(framed: Framed, shown: Framed): boolean {
  return framed.window !== shown.window && FOLLOWING.has(shown.tab);
}

/** How far the now plane moved from `from` to `to`; nothing while either is missing. */
function measureShift(from: Point3 | null, to: Point3 | null): number {
  return from === null || to === null
    ? 0
    : Math.hypot(to[0] - from[0], to[1] - from[1], to[2] - from[2]);
}

/**
 * Whether a scene of `tab` in `window`, its now plane moved `nowShift` since the camera was
 * fitted, is fitted again from the camera's own angle so the now plane stays in view, `follow`:
 * in Live, on Metro or Trace, while the camera, by `hold`, stayed where fitted and the now plane
 * moved at all.
 */
export function decideFollow(hold: Hold, window: FlowWindow, tab: Tab3d, nowShift: number): Refit {
  return hold === "fitted" && isFollowing(tab, window) && nowShift > 0 ? "follow" : "keep";
}

/** The angle a camera standing `offset` from its target views from. */
export function readViewAngle(offset: Vector): ViewAngle {
  const [x, y, z] = offset;
  return {
    azimuth: (Math.atan2(x, z) * 180) / Math.PI,
    elevation: (Math.atan2(y, Math.hypot(x, z)) * 180) / Math.PI,
  };
}

/**
 * The angle a `tab` scene is fitted from by `refit`: the angle of the camera standing `offset`
 * from its target as it follows now, so its turn goes on; else the tab's own.
 */
export function selectFitAngle(
  refit: Exclude<Refit, "keep">,
  tab: Tab3d,
  offset: Vector,
): ViewAngle {
  return refit === "follow" ? readViewAngle(offset) : VIEW_ANGLES[tab];
}

/**
 * The points the camera fits for a scene `shown`, outlined by `outline`: its outline, and its now
 * plane where the camera follows now, so the fit keeps it in view.
 */
export function addNowToOutline(
  outline: readonly Point3[],
  shown: Pick<Framed, "tab" | "window" | "now">,
): readonly Point3[] {
  return shown.now !== null && isFollowing(shown.tab, shown.window)
    ? [...outline, shown.now]
    : outline;
}

/** A direction in the scene. */
export type Vector = readonly [number, number, number];

/** The camera's axes: towards it from the target, `back`, its `right` and its `up`. */
export interface Axes {
  readonly back: Vector;
  readonly right: Vector;
  readonly up: Vector;
}

/** The dot product of `first` and `second`. */
function computeDot(first: Vector, second: Vector): number {
  return first[0] * second[0] + first[1] * second[1] + first[2] * second[2];
}

/** `point` moved by `by` times `direction`. */
function move(point: Vector, direction: Vector, by: number): Point3 {
  return [point[0] + direction[0] * by, point[1] + direction[1] * by, point[2] + direction[2] * by];
}

/** The camera's axes viewing from `angle`, its up as near the scene's as it can be. */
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

/**
 * How far `direction` reaches on the view across the time axis, viewed from `angle`: along the
 * normal of the time axis's direction on the view, turned a quarter towards the view's up.
 */
function measureAcross(angle: ViewAngle, direction: Vector): number {
  const { right, up } = findAxes(angle);
  const along = Math.hypot(right[0], up[0]);
  return (right[0] * computeDot(up, direction) - up[0] * computeDot(right, direction)) / along;
}

/**
 * The phase `φ` of a ring round the time axis viewed from `angle`: a point on the ring at
 * `a`, turned from the scene's up towards its depth, lies across the time axis on the view by
 * its radius times a constant times `cos(a + φ)`.
 */
export function findAcrossPhase(angle: ViewAngle): number {
  return Math.atan2(-measureAcross(angle, [0, 0, 1]), measureAcross(angle, [0, 1, 0]));
}

/** The eight corners of `bounds`. */
export function listCorners(bounds: Bounds3): readonly Point3[] {
  const { min, max } = bounds;
  return [0, 1, 2, 3, 4, 5, 6, 7].map(
    (at) =>
      [at & 1 ? max[0] : min[0], at & 2 ? max[1] : min[1], at & 4 ? max[2] : min[2]] as Point3,
  );
}

/** How many points outline a circle, each a twenty-fourth of a turn from the next. */
const CIRCLE_POINTS = 24;

/**
 * Points around the circle of `radius` about `centre`, square to the scene's axis `normal`: `0`
 * for a circle across the time axis, `1` for one on the ground.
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
 * Where on the view a scene is fitted: its centre, `x` and `y`, in shares of the view's half
 * width and half height from its middle, right and up, and its `width` and `height`, in shares of
 * the view's.
 */
interface Window {
  readonly x: number;
  readonly y: number;
  readonly width: number;
  readonly height: number;
}

/** How much of the view's sides the `cards` cover: the widest card on each side, the tallest at top and bottom. */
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

/**
 * Which way a window keeps clear of the cards: `beside` them, the view's height kept and its
 * width narrowed, or `below` them (or above), its width kept and its height narrowed.
 */
type Side = "beside" | "below";

/**
 * The window keeping clear `share` of the band `cards` cover on `side`: none of it the whole view,
 * all of it a window the cards don't reach.
 */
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

/** The tangents of half the view's field across, `x`, and up, `y`. */
function measureSpread(view: FrameView): { readonly x: number; readonly y: number } {
  const y = Math.tan((view.fov * Math.PI) / 360);
  return { x: y * view.aspect, y };
}

/**
 * Where a point sits from the outline's centre along the camera's axes: `back` towards the camera,
 * `right` and `up`.
 */
interface Placed {
  readonly back: number;
  readonly right: number;
  readonly up: number;
}

/** Each of `points` placed from `centre` along `axes`. */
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

/**
 * The slice of the view, across or up, a scene's image may fill: its edges `low` and `high` as
 * tangents of the angle from the camera's axis.
 */
interface Slice {
  readonly low: number;
  readonly high: number;
}

/**
 * The slice across a view's half-field `spread` that a window centred `middle` and `size` wide,
 * both in shares of the half-field, leaves inside the `margin`.
 */
function measureSlice(spread: number, middle: number, size: number, margin: number): Slice {
  const half = Math.max(LEAST_WINDOW, size - 2 * margin);
  return { low: spread * (middle - half), high: spread * (middle + half) };
}

/**
 * How far back the camera stands for every point's `side`, `right` or `up`, of `placed` to
 * project into `slice`, the camera free to slide along that side: the nearest distance at which
 * the point reaching furthest towards the slice's high edge and the one reaching furthest towards
 * its low edge both fit.
 */
function measureSideDistance(
  placed: readonly Placed[],
  side: "right" | "up",
  slice: Slice,
): number {
  const high = findMost(placed, (each) => each[side] + slice.high * each.back);
  const low = findLeast(placed, (each) => each[side] + slice.low * each.back);
  return (high - low) / (slice.high - slice.low);
}

/** How many halvings find the slide centring a scene's image, to well under a pixel. */
const SLIDE_HALVINGS = 48;

/**
 * How far along `side` the camera slides, standing `distance` back, to centre the image of
 * `placed` in `slice`: halving the slides that keep every point inside it, from `least` to
 * `most`, `halvings` times, towards the one whose image's edges sit as far from the slice's.
 */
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

/**
 * How far along `side` the camera slides, standing `distance` back, to centre the image of
 * `placed` in `slice`, among the slides that keep every point inside it.
 */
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

/** Where the camera stands fitting `placed` to `window` of `view`: its distance back and slides. */
interface Fit {
  readonly distance: number;
  readonly right: number;
  readonly up: number;
}

/**
 * The fit of `placed` into `window` of `view`, inside its margin: the camera as near as lets every
 * point's projection show in the window, slid so the image sits in its middle.
 */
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

/**
 * Whether `card` covers the point at `x` across and `y` up the view, each from -1 to 1, its edge
 * pushed out by `margin`.
 */
function isCovered(card: CardArea, x: number, y: number, margin: Margin): boolean {
  const across = card.corner.endsWith("left")
    ? x <= -1 + 2 * (card.width + margin.x)
    : x >= 1 - 2 * (card.width + margin.x);
  const upward = card.corner.startsWith("top")
    ? y >= 1 - 2 * (card.height + margin.y)
    : y <= -1 + 2 * (card.height + margin.y);
  return across && upward;
}

/** Whether, the camera standing as `fit` says, no point of `placed` shows under `view`'s cards. */
function isClear(placed: readonly Placed[], fit: Fit, view: FrameView): boolean {
  const spread = measureSpread(view);
  return placed.every((each) => {
    const depth = fit.distance - each.back;
    const x = (each.right - fit.right) / (depth * spread.x);
    const y = (each.up - fit.up) / (depth * spread.y);
    return !view.cards.some((card) => isCovered(card, x, y, view.margin));
  });
}

/** How many halvings find how much of the cards' band a window keeps clear. */
const RESERVE_HALVINGS = 10;

/**
 * The fit of `binding`, the points of `placed` that can bind a fit, to `view` on `side` of its
 * cards, keeping clear as little of their band as leaves every point of `placed` out from under
 * them: the whole view if that does, else the least share of the band that does.
 */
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

/**
 * The least share of a band that `isShareClear` holds clear, to within its halvings: halving the
 * shares between `least`, which isn't, and `most`, which is, `halvings` times.
 */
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

/**
 * How far `point` turns left of the line from `origin` through `pivot`, on the plane of `side`
 * and back: positive turning left, zero in line.
 */
function computeTurn(origin: Placed, pivot: Placed, point: Placed, side: "right" | "up"): number {
  return (
    (pivot[side] - origin[side]) * (point.back - origin.back) -
    (pivot.back - origin.back) * (point[side] - origin[side])
  );
}

/** The chain of `sorted` that turns only left on the plane of `side` and back, as the hull's half. */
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

/** The corners of the convex hull of `placed` on the plane of `side` and back. */
function listHull(placed: readonly Placed[], side: "right" | "up"): readonly Placed[] {
  const sorted = [...placed].sort((first, second) =>
    first[side] === second[side] ? first.back - second.back : first[side] - second[side],
  );
  return [...traceChain(sorted, side), ...traceChain([...sorted].reverse(), side)];
}

/**
 * The points of `placed` that can bind a fit: the corners of its hulls across and back, and up
 * and back. How far back the camera stands, how far it slides and where the image's edges fall
 * each take the most or least over the points of a measure of one side and back, linear or a
 * ratio of linear ones, which a hull's corner always attains.
 */
function selectBinding(placed: readonly Placed[]): readonly Placed[] {
  return [...new Set([...listHull(placed, "right"), ...listHull(placed, "up")])];
}

/**
 * The points of `outline` that can bind its fit viewed from `angle`, so fitting them alone frames
 * it as fitting the whole does, clear of no cards: those `selectBinding` keeps, and one at each
 * edge of its bounds, so its centre stays.
 */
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

/** Where among `items` the one of least `measure` sits; -1 for none. */
function findIndexOfLeast<T>(items: readonly T[], measure: (item: T) => number): number {
  return items.reduce(
    (best, item, at) => (best < 0 || measure(item) < measure(items[best] as T) ? at : best),
    -1,
  );
}

/**
 * The camera fitting `outline`, the points of a scene's content, to `view`: viewing from its
 * angle, from as near as lets every point's projection show inside the margin and out from under
 * its cards, beside them or below them, whichever lets it come nearer, and slid across and up so
 * the projected scene sits in its window's middle.
 */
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
