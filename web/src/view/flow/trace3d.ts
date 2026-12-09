/**
 * Trace in 3D, the skyline: Trace's waterfall laid out in scene units, each span a block along
 * the time axis, `x`, left to right, as long as its wall time and as tall as its task's tokens,
 * its rows running back in depth, `z`. Colours are CSS variables, named, for the renderer to read.
 */

import { type Bounds3, measureBounds } from "./framing";
import type { Point3 } from "./metro3d";
import {
  listTraceRows,
  SPAN_LEGEND,
  type SpanKind,
  type Trace,
  type TraceAxis,
  type TraceRow,
  type TraceSpan,
} from "./trace";

/** How long the time axis is in scene units, from its start to now. */
export const SKYLINE_LENGTH = 32;

/**
 * How tall the block of the most tokens stands, an eighth of the time axis, under the sixth that
 * keeps the skyline low enough to frame whole, and how tall one of none still shows.
 */
export const MAX_HEIGHT = SKYLINE_LENGTH / 8;
export const MIN_HEIGHT = 0.12;

/** How far apart two rows sit in depth. */
export const ROW_GAP = 1.2;

/** How deep a group's head block is, and a block under it. */
const HEAD_DEPTH = 0.9;
const CHILD_DEPTH = 0.5;

/** The shortest a block draws, so a span of no time still shows. */
const MIN_LENGTH = 0.06;

/** How far above the roofs the path's wire runs, and how far above a roof a label sits. */
export const WIRE_LIFT = 0.12;
const LABEL_RISE = 0.35;

/** How far above a roof the `merges held` marker sits, over the task's label. */
const HELD_RISE = 0.85;

/** How far past the last row the ticks' labels sit. */
const TICK_SPACE = 1;

/** How far before the axis's start each row's label sits. */
const ROW_LABEL_SPACE = 1.5;

/** How far past the first and last rows a tick's line runs. */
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

/** The `now` plane: standing `at` the axis's end, `width` deep across the rows, `height` tall. */
export interface Trace3dNow {
  readonly at: Point3;
  readonly width: number;
  readonly height: number;
}

/** The `merges held` marker over the task `id`'s group, `at`. */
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
 * the `held` markers while merges are held, the token `shares`, where a selection of each task
 * flies, its `anchors`, the box holding everything it draws, `bounds`, and the `items` `j`/`k`
 * step through, Trace's own.
 */
export interface Trace3d {
  readonly blocks: readonly Trace3dBlock[];
  readonly path: readonly Point3[];
  readonly labels: readonly Trace3dLabel[];
  readonly rows: readonly Trace3dRowLabel[];
  readonly ticks: readonly Trace3dTick[];
  readonly now: Trace3dNow | null;
  readonly held: readonly Trace3dHeld[];
  readonly shares: readonly Trace3dShare[];
  readonly anchors: ReadonlyMap<string, Point3>;
  readonly bounds: Bounds3;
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

/** The depth of the row at `index`. */
function placeRow(index: number): number {
  return index * ROW_GAP;
}

/** The block of `row`, the row at `index`, on `axis`, the most tokens of any span `most`. */
function layBlock(row: TraceRow, index: number, axis: TraceAxis, most: number): Trace3dBlock {
  const { span } = row;
  const from = placeTime(axis, span.start);
  const to = placeTime(axis, span.end);
  const height = measureHeight(span.tokens, most);
  return {
    key: row.key,
    task: span.task,
    kind: span.kind,
    token: KIND_TOKENS[span.kind],
    centre: [(from + to) / 2, height / 2, placeRow(index)],
    size: [Math.max(MIN_LENGTH, to - from), height, row.depth === 0 ? HEAD_DEPTH : CHILD_DEPTH],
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

/** The polyline across the roofs of the marked head blocks of `rows`' `blocks`, in time order. */
function layPath(rows: readonly TraceRow[], blocks: readonly Trace3dBlock[]): Point3[] {
  const marked = blocks.filter((block, index) => block.mark === "path" && rows[index]?.depth === 0);
  const ordered = [...marked].sort((first, second) => findStart(first) - findStart(second));
  return ordered.flatMap((block) => {
    const roof = block.size[1] + WIRE_LIFT;
    return [
      [findStart(block), roof, block.centre[2]] as Point3,
      [findStart(block) + block.size[0], roof, block.centre[2]] as Point3,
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

/** The corners of `block` at its floor and its roof's far and near edges. */
function listCorners(block: Trace3dBlock): Point3[] {
  const [x, , z] = block.centre;
  const [length, height, depth] = block.size;
  return [
    [x - length / 2, 0, z - depth / 2],
    [x + length / 2, height, z + depth / 2],
  ];
}

/** The box holding every block, label and tick of `skyline`, and its `now` plane. */
function measureSkyline(skyline: Omit<Trace3d, "bounds">, now: Trace3dNow): Bounds3 {
  return measureBounds([
    ...skyline.blocks.flatMap(listCorners),
    ...skyline.labels.map((label) => label.at),
    ...skyline.rows.map((row) => row.at),
    ...skyline.ticks.flatMap((tick) => [tick.at, ...tick.ends]),
    ...skyline.held.map((held) => held.at),
    [now.at[0], now.height, now.at[2] - now.width / 2],
    [now.at[0], 0, now.at[2] + now.width / 2],
  ]);
}

/** The `merges held` marker over each task group of `rows` on the path, in `blocks`. */
function layHeld(rows: readonly TraceRow[], blocks: readonly Trace3dBlock[]): Trace3dHeld[] {
  return rows.flatMap((row, index) =>
    isTaskHead(row) && row.span.mark === "path"
      ? [{ id: row.span.task, at: placeOverRoof(blocks[index] as Trace3dBlock, HELD_RISE) }]
      : [],
  );
}

/** The centre of each task's first block of `blocks`, its head's, by the task's id. */
function placeAnchors(blocks: readonly Trace3dBlock[]): ReadonlyMap<string, Point3> {
  return new Map(blocks.toReversed().map((block) => [block.task, block.centre]));
}

/** The tick at `at` on the time axis, labelled `label`, the last row at `depth`. */
function layTick(at: number, label: string, depth: number): Trace3dTick {
  return {
    label,
    at: [at, 0, depth + TICK_SPACE],
    ends: [
      [at, 0, -TICK_OVERHANG],
      [at, 0, depth + TICK_OVERHANG],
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

/** The skyline with nothing to draw, stepping through `items`. */
function layEmpty(items: readonly string[]): Trace3d {
  return {
    blocks: [],
    path: [],
    labels: [],
    rows: [],
    ticks: [],
    now: null,
    held: [],
    shares: [],
    anchors: new Map(),
    bounds: { min: [0, 0, 0], max: [SKYLINE_LENGTH, 0, 0] },
    items,
  };
}

/**
 * Trace's skyline of `trace`, Trace's model: per waterfall row, every group open, a block placed
 * along the time axis by its span's start, as long as its wall time and as tall as its tokens by
 * square root, the rows back in depth; the path across the roofs of the marked groups' heads in
 * time order; a label per task group over its roof and at its row's left edge; a tick at each of the 2D axis's and the `now` plane at its
 * end; the `merges held` marker over the path's task groups while merges are held; the token
 * shares by kind; each task's anchor at its head block; and Trace's own item order. A trace with no timed tasks draws nothing.
 */
export function layoutTrace3d(trace: Trace): Trace3d {
  const axis = trace.axis;
  if (axis === null) {
    return layEmpty(trace.items);
  }
  const rows = listTraceRows(trace.groups, new Set());
  const most = Math.max(...rows.map((row) => row.span.tokens));
  const blocks = rows.map((row, index) => layBlock(row, index, axis, most));
  const depth = placeRow(rows.length - 1);
  const tallest = Math.max(...blocks.map((block) => block.size[1]));
  const now: Trace3dNow = {
    at: [SKYLINE_LENGTH, 0, depth / 2],
    width: depth + 2 * ROW_GAP,
    height: tallest + NOW_HEADROOM,
  };
  const skyline: Omit<Trace3d, "bounds"> = {
    blocks,
    path: layPath(rows, blocks),
    labels: layLabels(rows, blocks),
    rows: layRowLabels(rows, blocks),
    ticks: axis.ticks.map(({ at, label }) => layTick(placeTime(axis, at), label, depth)),
    now,
    held: trace.why === null ? [] : layHeld(rows, blocks),
    shares: splitShares(rows),
    anchors: placeAnchors(blocks),
    items: trace.items,
  };
  return { ...skyline, bounds: measureSkyline(skyline, now) };
}
