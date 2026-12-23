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

/** In scene units, from the axis's start to now. */
export const SKYLINE_LENGTH = 32;

export const LANE_GAP = 2;
export const LANE_DEPTH = 1.8;

/**
 * Low enough that from the camera's 35° the tallest block hides at most about the lane behind it.
 */
export const MAX_HEIGHT = 1.4;
export const MIN_HEIGHT = 0.12;

const HEAD_DEPTH = 0.9;
const CHILD_DEPTH = 0.5;
const SLIVER_SHARE = 0.8;

const MIN_LENGTH = 0.06;

export const WIRE_LIFT = 0.12;
const LABEL_RISE = 0.35;

const HELD_RISE = 0.85;

const TICK_SPACE = 1;

const ROW_LABEL_SPACE = 1.5;

const TICK_OVERHANG = 0.75;

const NOW_HEADROOM = 0.6;

const KIND_TOKENS: Readonly<Record<SpanKind, string>> = {
  code: "--role-2",
  checks: "--role-3",
  review: "--role-4",
};

const SHARE_LABELS: Readonly<Record<SpanKind, string>> = {
  code: "code",
  checks: "checks",
  review: "lens reviews",
};

export interface Trace3dBlock {
  readonly key: string;
  readonly task: string;
  readonly kind: SpanKind;
  readonly token: string;
  readonly centre: Point3;
  readonly size: Point3;
  readonly mark: TraceSpan["mark"];
}

export interface Trace3dLabel {
  readonly id: string;
  readonly text: string;
  readonly title: string;
  readonly at: Point3;
}

export interface Trace3dRowLabel {
  readonly id: string;
  readonly text: string;
  readonly at: Point3;
}

export interface Trace3dTick {
  readonly label: string;
  readonly at: Point3;
  readonly ends: readonly [Point3, Point3];
}

export interface Trace3dNow {
  readonly at: Point3;
  readonly width: number;
  readonly height: number;
}

export interface Trace3dHeld {
  readonly id: string;
  readonly at: Point3;
}

export interface Trace3dShare {
  readonly kind: SpanKind;
  readonly label: string;
  readonly percent: number;
  readonly token: string;
}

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

function placeTime(axis: TraceAxis, time: number): number {
  return ((time - axis.start) / Math.max(1, axis.end - axis.start)) * SKYLINE_LENGTH;
}

function measureHeight(tokens: number, most: number): number {
  return Math.max(MIN_HEIGHT, MAX_HEIGHT * Math.sqrt(tokens / Math.max(1, most)));
}

function placeLane(lane: number): number {
  return lane * LANE_GAP;
}

function measureLanes(count: number, summary: Summary3d | null): [number, number] {
  const front = -HEAD_DEPTH / 2;
  return [
    summary === null ? front : front + placeLane(-1),
    front + placeLane(count - 1) + LANE_DEPTH,
  ];
}

function laySummaryRow(history: FlowHistory | null): Summary3d | null {
  const depth = placeLane(-1);
  return laySummary(history, [0, MIN_HEIGHT / 2, depth], [-ROW_LABEL_SPACE, 0, depth]);
}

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

interface LaneSlot {
  readonly lane: number;
  readonly slot: number;
  readonly count: number;
}

function listSlots(rows: readonly TraceRow[]): LaneSlot[] {
  const heads = rows.flatMap((row, index) => (isTaskHead(row) ? [index] : []));
  return heads.flatMap((start, lane) => {
    const count = (heads[lane + 1] ?? rows.length) - start;
    return Array.from({ length: count }, (_, slot) => ({ lane, slot, count }));
  });
}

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

function placeOverRoof(block: Trace3dBlock, rise: number): Point3 {
  return [block.centre[0], block.size[1] + rise, block.centre[2]];
}

function findStart(block: Trace3dBlock): number {
  return block.centre[0] - block.size[0] / 2;
}

function findEnd(block: Trace3dBlock): number {
  return findStart(block) + block.size[0];
}

function listPathHeads(rows: readonly TraceRow[], blocks: readonly Trace3dBlock[]): Trace3dBlock[] {
  return blocks.filter((block, index) => block.mark === "path" && rows[index]?.depth === 0);
}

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

function isTaskHead(row: TraceRow): boolean {
  return row.heads === "task";
}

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

function listBlockCorners(block: Trace3dBlock): readonly Point3[] {
  const [x, , z] = block.centre;
  const [length, height, depth] = block.size;
  return listCorners({
    min: [x - length / 2, 0, z - depth / 2],
    max: [x + length / 2, height, z + depth / 2],
  });
}

export function traceSkyline(skyline: Omit<Trace3d, "outline">): readonly Point3[] {
  const summary = skyline.summary;
  return [
    ...skyline.blocks.flatMap(listBlockCorners),
    ...skyline.ticks.map((tick) => tick.at),
    ...skyline.rows.map((row) => row.at),
    ...(summary === null ? [] : [summary.at, summary.label]),
  ];
}

function layHeld(rows: readonly TraceRow[], blocks: readonly Trace3dBlock[]): Trace3dHeld | null {
  const latest = listPathHeads(rows, blocks)
    .sort((first, second) => findEnd(first) - findEnd(second))
    .at(-1);
  return latest === undefined ? null : { id: latest.task, at: placeOverRoof(latest, HELD_RISE) };
}

function placeAnchors(
  blocks: readonly Trace3dBlock[],
  summary: Summary3d | null,
): ReadonlyMap<string, Point3> {
  return new Map([
    ...(summary === null ? [] : [[summary.id, summary.at] as const]),
    ...blocks.toReversed().map((block) => [block.task, block.centre] as const),
  ]);
}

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

/** Only group heads count, as a verify span carries its task's tokens. */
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
