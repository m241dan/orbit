/**
 * Trace in 3D, the skyline: Trace's waterfall laid out in scene units, each span a block along
 * the time axis, `x`, left to right, as long as its wall time and as tall as its task's tokens,
 * its tasks' lanes running back in depth, `z`. Colours are CSS variables, named, for the renderer to read.
 */

import { listCorners } from "./framing";
import type { Point3 } from "./space3d";
import { laySummary, type Summary3d } from "./summary3d";
import {
  listTraceRows,
  SPAN_LEGEND,
  type SpanKind,
  type Trace,
  type TraceAxis,
  type TraceRow,
  type TraceSpan,
} from "./trace";
import type { FlowHistory } from "./window";

/** How long the time axis is in scene units, from its start to now. */
export const SKYLINE_LENGTH = 32;

/** How far apart two tasks' lanes sit in depth, and how deep each lane is, a gap between them. */
export const LANE_GAP = 2;
export const LANE_DEPTH = 1.8;

/**
 * How tall the block of the most tokens stands, low enough that from the camera's 35° it hides
 * at most about the lane behind it, and how tall one of none still shows.
 */
export const MAX_HEIGHT = 1.4;
export const MIN_HEIGHT = 0.12;

/**
 * How deep a task's head block is, at its lane's front, how deep a block behind it in the lane
 * is at most, and the share of its slot of the lane's rest such a sliver fills.
 */
const HEAD_DEPTH = 0.9;
const CHILD_DEPTH = 0.5;
const SLIVER_SHARE = 0.8;

/** The shortest a block draws, so a span of no time still shows. */
const MIN_LENGTH = 0.06;

/** How far above the roofs the path's wire runs, and how far above a roof a label sits. */
export const WIRE_LIFT = 0.12;
const LABEL_RISE = 0.35;

/** How far above a roof the `merges held` marker sits, over the task's label. */
const HELD_RISE = 0.85;

/** How far past the last lane the ticks' labels sit. */
const TICK_SPACE = 1;

/** How far before the axis's start each row's label sits. */
const ROW_LABEL_SPACE = 1.5;

/** How far past the first and last lanes a tick's line runs. */
const TICK_OVERHANG = 0.75;

/** How far the `now` plane stands above the tallest block. */
const NOW_HEADROOM = 0.6;

/** The colour variable each kind of span is drawn in, as in 2D. */
const KIND_TOKENS: Readonly<Record<SpanKind, string>> = {
  code: "--role-2",
  checks: "--role-3",
  review: "--role-4",
};

/** How the card names the tokens each kind of span spent. */
const SHARE_LABELS: Readonly<Record<SpanKind, string>> = {
  code: "code",
  checks: "checks",
  review: "lens reviews",
};

/**
 * A span's block: its row's `key`, the `task` a double-click selects, its `kind`, coloured by
 * `token`, its `centre`, its `size` along time, up and in depth, and whether it's on the path,
 * its `mark`.
 */
export interface Trace3dBlock {
  readonly key: string;
  readonly task: string;
  readonly kind: SpanKind;
  readonly token: string;
  readonly centre: Point3;
  readonly size: Point3;
  readonly mark: TraceSpan["mark"];
}

/** The label of the task group of `id`, `#7`, its full `title`, pinned `at` its roof. */
export interface Trace3dLabel {
  readonly id: string;
  readonly text: string;
  readonly title: string;
  readonly at: Point3;
}

/** The label of the task group of `id`'s row, `#7`, pinned `at` the left edge, before the axis. */
export interface Trace3dRowLabel {
  readonly id: string;
  readonly text: string;
  readonly at: Point3;
}

/**
 * A time tick: a line across the rows between its two `ends`, overhanging the first and last
 * rows, labelled with the 2D axis's `label` pinned `at` past the last row.
 */
export interface Trace3dTick {
  readonly label: string;
  readonly at: Point3;
  readonly ends: readonly [Point3, Point3];
}

/** The `now` plane: standing `at` the axis's end, `width` deep across the lanes, `height` tall. */
export interface Trace3dNow {
  readonly at: Point3;
  readonly width: number;
  readonly height: number;
}

/** The `merges held` marker of the session's hold, over the task `id`'s block, `at`. */
export interface Trace3dHeld {
  readonly id: string;
  readonly at: Point3;
}

/** A kind's share of the tokens: its `label`, `code`, its whole `percent` and its `token`. */
export interface Trace3dShare {
  readonly kind: SpanKind;
  readonly label: string;
  readonly percent: number;
  readonly token: string;
}

/**
 * Trace's skyline: a block per span, the marked `path` across its roofs, a label per task group
 * over its roof and another, `rows`, at its row's left edge, the time `ticks`, the `now` plane,
 * the one `held` marker while merges are held, the token `shares`, Live's `landed earlier`
 * `summary`, if any, where a selection of each task, and of the summary, flies, its `anchors`, the
 * points outlining its content, `outline`, and the `items` `j`/`k` step through, Trace's own.
 */
export interface Trace3d {
  readonly blocks: readonly Trace3dBlock[];
  readonly path: readonly Point3[];
  readonly labels: readonly Trace3dLabel[];
  readonly rows: readonly Trace3dRowLabel[];
  readonly ticks: readonly Trace3dTick[];
  readonly now: Trace3dNow | null;
  readonly held: Trace3dHeld | null;
  readonly shares: readonly Trace3dShare[];
  readonly summary: Summary3d | null;
  readonly anchors: ReadonlyMap<string, Point3>;
  readonly outline: readonly Point3[];
  readonly items: readonly string[];
}

/** Where on the time axis `time` lands, from 0 at `axis`'s start to its length at its end. */
function placeTime(axis: TraceAxis, time: number): number {
  return ((time - axis.start) / Math.max(1, axis.end - axis.start)) * SKYLINE_LENGTH;
}

/** How tall a block of `tokens` stands, the most of any span being `most`: by square root. */
function measureHeight(tokens: number, most: number): number {
  return Math.max(MIN_HEIGHT, MAX_HEIGHT * Math.sqrt(tokens / Math.max(1, most)));
}

/** The depth of the head block of the task in lane `lane`. */
function placeLane(lane: number): number {
  return lane * LANE_GAP;
}

/**
 * The front and back of the lanes of `count` tasks, in depth, from the summary's lane in front of
 * them when there's a `summary`.
 */
function measureLanes(count: number, summary: Summary3d | null): [number, number] {
  const front = -HEAD_DEPTH / 2;
  return [
    summary === null ? front : front + placeLane(-1),
    front + placeLane(count - 1) + LANE_DEPTH,
  ];
}

/**
 * The `landed earlier` summary of `history`, the first row, in its own lane in front of the
 * tasks': its marker on the ground at the axis's start, its label at the rows' left edge; none
 * for none.
 */
function laySummaryRow(history: FlowHistory | null): Summary3d | null {
  const depth = placeLane(-1);
  return laySummary(history, [0, MIN_HEIGHT / 2, depth], [-ROW_LABEL_SPACE, 0, depth]);
}

/**
 * The centre and depth of the row at `slot` of a lane of `count` rows at `lane`: the head at the
 * lane's front, the rest packed as slivers behind it, within the lane's depth.
 */
function placeSlot(lane: number, slot: number, count: number): [number, number] {
  const head = placeLane(lane);
  if (slot === 0) {
    return [head, HEAD_DEPTH];
  }
  const share = (LANE_DEPTH - HEAD_DEPTH) / (count - 1);
  return [
    head + HEAD_DEPTH / 2 + (slot - 0.5) * share,
    Math.min(CHILD_DEPTH, share * SLIVER_SHARE),
  ];
}

/** Where in its lane a row sits: the `lane`, its `slot` there and how many rows it holds, `count`. */
interface LaneSlot {
  readonly lane: number;
  readonly slot: number;
  readonly count: number;
}

/** Where in its task's lane each of `rows` sits, a lane from each task's head to the next. */
function listSlots(rows: readonly TraceRow[]): LaneSlot[] {
  const heads = rows.flatMap((row, index) => (isTaskHead(row) ? [index] : []));
  return heads.flatMap((start, lane) => {
    const count = (heads[lane + 1] ?? rows.length) - start;
    return Array.from({ length: count }, (_, slot) => ({ lane, slot, count }));
  });
}

/** The block of `row`, at `place` in its lane, on `axis`, the most tokens of any span `most`. */
function layBlock(row: TraceRow, place: LaneSlot, axis: TraceAxis, most: number): Trace3dBlock {
  const { span } = row;
  const from = placeTime(axis, span.start);
  const to = placeTime(axis, span.end);
  const height = measureHeight(span.tokens, most);
  const [depth, deep] = placeSlot(place.lane, place.slot, place.count);
  return {
    key: row.key,
    task: span.task,
    kind: span.kind,
    token: KIND_TOKENS[span.kind],
    centre: [(from + to) / 2, height / 2, depth],
    size: [Math.max(MIN_LENGTH, to - from), height, deep],
    mark: span.mark,
  };
}

/** The point at the middle of `block`'s roof, `rise` above it. */
function placeOverRoof(block: Trace3dBlock, rise: number): Point3 {
  return [block.centre[0], block.size[1] + rise, block.centre[2]];
}

/** Where on the time axis `block` starts. */
function findStart(block: Trace3dBlock): number {
  return block.centre[0] - block.size[0] / 2;
}

/** Where on the time axis `block` ends. */
function findEnd(block: Trace3dBlock): number {
  return findStart(block) + block.size[0];
}

/** The marked head blocks of `rows`' `blocks`. */
function listPathHeads(rows: readonly TraceRow[], blocks: readonly Trace3dBlock[]): Trace3dBlock[] {
  return blocks.filter((block, index) => block.mark === "path" && rows[index]?.depth === 0);
}

/** The polyline across the roofs of the marked head blocks of `rows`' `blocks`, in time order. */
function layPath(rows: readonly TraceRow[], blocks: readonly Trace3dBlock[]): Point3[] {
  const ordered = listPathHeads(rows, blocks).sort(
    (first, second) => findStart(first) - findStart(second),
  );
  return ordered.flatMap((block) => {
    const roof = block.size[1] + WIRE_LIFT;
    return [
      [findStart(block), roof, block.centre[2]] as Point3,
      [findEnd(block), roof, block.centre[2]] as Point3,
    ];
  });
}

/** Whether the row `row` heads a task's own group, not its review's. */
function isTaskHead(row: TraceRow): boolean {
  return row.heads === "task";
}

/** The label of each task group of `rows`, over its head's block in `blocks`. */
function layLabels(rows: readonly TraceRow[], blocks: readonly Trace3dBlock[]): Trace3dLabel[] {
  return rows.flatMap((row, index) =>
    isTaskHead(row)
      ? [
          {
            id: row.span.task,
            text: `#${row.span.task}`,
            title: row.span.label,
            at: placeOverRoof(blocks[index] as Trace3dBlock, LABEL_RISE),
          },
        ]
      : [],
  );
}

/** The label at the left edge of each task group's row of `rows`, in `blocks`. */
function layRowLabels(
  rows: readonly TraceRow[],
  blocks: readonly Trace3dBlock[],
): Trace3dRowLabel[] {
  return rows.flatMap((row, index) =>
    isTaskHead(row)
      ? [
          {
            id: row.span.task,
            text: `#${row.span.task}`,
            at: [-ROW_LABEL_SPACE, 0, (blocks[index] as Trace3dBlock).centre[2]] as Point3,
          },
        ]
      : [],
  );
}

/** The eight corners of `block`, its floor on the ground. */
function listBlockCorners(block: Trace3dBlock): readonly Point3[] {
  const [x, , z] = block.centre;
  const [length, height, depth] = block.size;
  return listCorners({
    min: [x - length / 2, 0, z - depth / 2],
    max: [x + length / 2, height, z + depth / 2],
  });
}

/**
 * The points outlining what `skyline` draws: every block's corners, and where its axis's labels,
 * the times and the rows' `#7`s, are pinned on the ground, so the axis shows whole, and the
 * summary's marker and label; the labels over the roofs, the markers and the `now` plane left out.
 */
export function traceSkyline(skyline: Omit<Trace3d, "outline">): readonly Point3[] {
  const summary = skyline.summary;
  return [
    ...skyline.blocks.flatMap(listBlockCorners),
    ...skyline.ticks.map((tick) => tick.at),
    ...skyline.rows.map((row) => row.at),
    ...(summary === null ? [] : [summary.at, summary.label]),
  ];
}

/** The one `merges held` marker, over the marked head block of `rows`' `blocks` ending latest. */
function layHeld(rows: readonly TraceRow[], blocks: readonly Trace3dBlock[]): Trace3dHeld | null {
  const latest = listPathHeads(rows, blocks)
    .sort((first, second) => findEnd(first) - findEnd(second))
    .at(-1);
  return latest === undefined ? null : { id: latest.task, at: placeOverRoof(latest, HELD_RISE) };
}

/**
 * The centre of each task's first block of `blocks`, its head's, by the task's id, and the
 * `summary`'s marker by its id.
 */
function placeAnchors(
  blocks: readonly Trace3dBlock[],
  summary: Summary3d | null,
): ReadonlyMap<string, Point3> {
  return new Map([
    ...(summary === null ? [] : [[summary.id, summary.at] as const]),
    ...blocks.toReversed().map((block) => [block.task, block.centre] as const),
  ]);
}

/** The tick at `at` on the time axis, labelled `label`, across the lanes from `front` to `back`. */
function layTick(at: number, label: string, [front, back]: [number, number]): Trace3dTick {
  return {
    label,
    at: [at, 0, back + TICK_SPACE],
    ends: [
      [at, 0, front - TICK_OVERHANG],
      [at, 0, back + TICK_OVERHANG],
    ],
  };
}

/** The whole percents of `amounts`, rounded so they sum to 100: the largest remainders up. */
function splitPercents(amounts: readonly number[]): number[] {
  const total = amounts.reduce((sum, each) => sum + each, 0);
  const exact = amounts.map((each) => (each * 100) / total);
  const floors = exact.map(Math.floor);
  const left = 100 - floors.reduce((sum, each) => sum + each, 0);
  const ranked = exact
    .map((each, index) => ({ index, remainder: each - Math.floor(each) }))
    .sort((first, second) => second.remainder - first.remainder)
    .slice(0, left)
    .map(({ index }) => index);
  return floors.map((each, index) => each + (ranked.includes(index) ? 1 : 0));
}

/**
 * The shares of the tokens the group heads of `rows` spent, by kind, each kind spending any in
 * the legend's order; none while none were spent. A verify span carries its task's tokens, so
 * only heads count, each task's once.
 */
function splitShares(rows: readonly TraceRow[]): Trace3dShare[] {
  const heads = rows.filter((row) => row.depth === 0).map((row) => row.span);
  const spent = SPAN_LEGEND.map(({ kind }) => ({
    kind,
    tokens: heads.filter((span) => span.kind === kind).reduce((sum, span) => sum + span.tokens, 0),
  })).filter(({ tokens }) => tokens > 0);
  if (spent.length === 0) {
    return [];
  }
  const percents = splitPercents(spent.map(({ tokens }) => tokens));
  return spent.map(({ kind }, index) => ({
    kind,
    label: SHARE_LABELS[kind],
    percent: percents[index] as number,
    token: KIND_TOKENS[kind],
  }));
}

/** The skyline with no task to draw, but `trace`'s summary of its history, if any. */
function layEmpty(trace: Trace): Trace3d {
  const summary = laySummaryRow(trace.history);
  return {
    blocks: [],
    path: [],
    labels: [],
    rows: [],
    ticks: [],
    now: null,
    held: null,
    shares: [],
    summary,
    anchors: placeAnchors([], summary),
    outline: [
      [0, 0, 0],
      [SKYLINE_LENGTH, 0, 0],
      ...(summary === null ? [] : [summary.at, summary.label]),
    ],
    items: trace.items,
  };
}

/**
 * Trace's skyline of `trace`, Trace's model: per waterfall row, every group open, a block placed
 * along the time axis by its span's start, as long as its wall time and as tall as its tokens by
 * square root, each task's rows in a lane of fixed depth, its head at the front and the rest packed
 * as slivers behind it, the lanes back in depth; the path across the roofs of the marked groups'
 * heads in time order; a label per task group over its roof and at its lane's left edge; a tick
 * at each of the 2D axis's and the `now` plane at its end, across the lanes; while merges are
 * held, one `merges held` marker over the marked head ending latest; the token
 * shares by kind; in Live, its history's `landed earlier` summary first, in a lane in front of
 * the tasks'; each task's anchor at its head block, and the summary's at its marker; and Trace's
 * own item order. A trace with no timed tasks draws nothing but its summary.
 */
export function layoutTrace3d(trace: Trace): Trace3d {
  const axis = trace.axis;
  if (axis === null) {
    return layEmpty(trace);
  }
  const summary = laySummaryRow(trace.history);
  const rows = listTraceRows(trace.groups, new Set());
  const most = Math.max(...rows.map((row) => row.span.tokens));
  const slots = listSlots(rows);
  const blocks = rows.map((row, index) => layBlock(row, slots[index] as LaneSlot, axis, most));
  const lanes = measureLanes(rows.filter(isTaskHead).length, summary);
  const [front, back] = lanes;
  const tallest = Math.max(...blocks.map((block) => block.size[1]));
  const now: Trace3dNow = {
    at: [SKYLINE_LENGTH, 0, (front + back) / 2],
    width: back - front + 2 * TICK_OVERHANG,
    height: tallest + NOW_HEADROOM,
  };
  const skyline: Omit<Trace3d, "outline"> = {
    blocks,
    path: layPath(rows, blocks),
    labels: layLabels(rows, blocks),
    rows: layRowLabels(rows, blocks),
    ticks: axis.ticks.map(({ at, label }) => layTick(placeTime(axis, at), label, lanes)),
    now,
    held: trace.why === null ? null : layHeld(rows, blocks),
    shares: splitShares(rows),
    summary,
    anchors: placeAnchors(blocks, summary),
    items: trace.items,
  };
  return { ...skyline, outline: traceSkyline(skyline) };
}
