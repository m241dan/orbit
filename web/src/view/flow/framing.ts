/**
 * Framing Flow's 3D scenes: where the camera stands and what it looks at so that a scene's bounds
 * fit the view with a margin, from each tab's viewing angle, clear of the cards over the scene.
 */

import type { Point3 } from "./metro3d";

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

/** The share of the view's width and height left clear on each side of a fitted scene. */
export const FRAME_MARGIN = 0.08;

/**
 * How far, in pixels, a label at the edge of each tab's scene may reach past the point it's
 * pinned to, across and up: the tunnel's and the orrery's name their tasks, the skyline's edges
 * carry only `#7`, the times and `now`.
 */
const LABEL_REACHES: Readonly<Record<Tab3d, Margin>> = {
  metro: { x: 64, y: 14 },
  orbital: { x: 64, y: 14 },
  trace: { x: 24, y: 14 },
};

/** The most of the view's width or height a margin takes. */
const MOST_MARGIN = 0.3;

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
  const along = (axis: (typeof AXES)[number]) => points.map((point) => point[axis]);
  return {
    min: [Math.min(...along(0)), Math.min(...along(1)), Math.min(...along(2))],
    max: [Math.max(...along(0)), Math.max(...along(1)), Math.max(...along(2))],
  };
}

/** The centre of `bounds`. */
export function findCentre({ min, max }: Bounds3): Point3 {
  return [(min[0] + max[0]) / 2, (min[1] + max[1]) / 2, (min[2] + max[2]) / 2];
}

/**
 * The margin a view of `tab`'s scene `width` by `height` pixels keeps: 8% each side, and room for
 * the labels at its edges.
 */
export function measureMargin(tab: Tab3d, width: number, height: number): Margin {
  const reach = LABEL_REACHES[tab];
  return {
    x: Math.min(MOST_MARGIN, FRAME_MARGIN + reach.x / Math.max(1, width)),
    y: Math.min(MOST_MARGIN, FRAME_MARGIN + reach.y / Math.max(1, height)),
  };
}

/**
 * The card `box` covers on a view of `width` by `height` pixels, in the corner nearest its centre,
 * counted from the view's edges; nothing for a box covering nothing.
 */
export function readCardArea(box: ViewBox, width: number, height: number): CardArea | null {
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

/** What the camera was last fitted to: the scene's `tab` and its `bounds`. */
export interface Framed {
  readonly tab: Tab3d;
  readonly bounds: Bounds3;
}

/** What the camera does as a scene shows: fits it again, `refit`, or stays where it is, `keep`. */
export type Refit = "refit" | "keep";

/**
 * Whether a scene of `tab` within `bounds` is fitted again: when nothing was fitted yet, the tab
 * changed, or the bounds much changed from those `framed` while the camera, by `hold`, stayed
 * where fitted.
 */
export function decideRefit(framed: Framed | null, hold: Hold, tab: Tab3d, bounds: Bounds3): Refit {
  if (framed === null || framed.tab !== tab) {
    return "refit";
  }
  return hold === "fitted" && isMuchChanged(framed.bounds, bounds) ? "refit" : "keep";
}

/** A direction in the scene. */
type Vector = readonly [number, number, number];

/** The camera's axes: towards it from the target, `back`, its `right` and its `up`. */
interface Axes {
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
function findAxes(angle: ViewAngle): Axes {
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

/** The eight corners of `bounds`. */
function listCorners(bounds: Bounds3): readonly Point3[] {
  const { min, max } = bounds;
  return [0, 1, 2, 3, 4, 5, 6, 7].map(
    (at) =>
      [at & 1 ? max[0] : min[0], at & 2 ? max[1] : min[1], at & 4 ? max[2] : min[2]] as Point3,
  );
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
 * The two windows clear of `cards`: beside them, the view's height kept and its width narrowed,
 * and above or below them, its width kept and its height narrowed.
 */
function listWindows(cards: readonly CardArea[]): readonly Window[] {
  const { left, right, top, bottom } = reserveSides(cards);
  return [
    { x: left - right, y: 0, width: Math.max(LEAST_WINDOW, 1 - left - right), height: 1 },
    { x: 0, y: bottom - top, width: 1, height: Math.max(LEAST_WINDOW, 1 - top - bottom) },
  ];
}

/** The tangents of half the view's field across, `x`, and up, `y`. */
function measureSpread(view: FrameView): { readonly x: number; readonly y: number } {
  const y = Math.tan((view.fov * Math.PI) / 360);
  return { x: y * view.aspect, y };
}

/**
 * How far back from `centre` along `axes` the camera stands for `corners` to fit `window` of
 * `view`, inside its margin.
 */
function measureDistance(
  corners: readonly Point3[],
  centre: Point3,
  axes: Axes,
  window: Window,
  view: FrameView,
): number {
  const spread = measureSpread(view);
  const across = spread.x * Math.max(LEAST_WINDOW, window.width - 2 * view.margin.x);
  const upward = spread.y * Math.max(LEAST_WINDOW, window.height - 2 * view.margin.y);
  return Math.max(
    ...corners.map((corner) => {
      const offset: Vector = [corner[0] - centre[0], corner[1] - centre[1], corner[2] - centre[2]];
      const reach = Math.max(
        Math.abs(computeDot(offset, axes.right)) / across,
        Math.abs(computeDot(offset, axes.up)) / upward,
      );
      return computeDot(offset, axes.back) + reach;
    }),
  );
}

/**
 * The camera fitting `bounds` to `view`: viewing from its angle, from as near as lets every corner
 * of the bounds show inside the margin, in whichever window clear of its cards lets it come
 * nearer. The target is the bounds' centre, shifted towards the cards' side by as much as the
 * scene's image must move away from them.
 */
export function fitScene(bounds: Bounds3, view: FrameView): Framing {
  const axes = findAxes(view.angle);
  const centre = findCentre(bounds);
  const corners = listCorners(bounds);
  const fits = listWindows(view.cards).map((window) => ({
    window,
    distance: measureDistance(corners, centre, axes, window, view),
  }));
  const best = fits.reduce((first, second) => (second.distance < first.distance ? second : first));
  const spread = measureSpread(view);
  const target = move(
    move(centre, axes.right, -best.window.x * best.distance * spread.x),
    axes.up,
    -best.window.y * best.distance * spread.y,
  );
  return { position: move(target, axes.back, best.distance), target };
}
