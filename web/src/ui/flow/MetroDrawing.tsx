import { useRef } from "react";
import type { AreaSize } from "../../view/flow/area";
import { countLabelChars, FLAT_LABEL_FONT } from "../../view/flow/labels";
import {
  isDraftStart,
  type Metro,
  type MetroLine,
  type MetroNote,
  routeBranch,
} from "../../view/flow/metro";
import { LANDED_SPOKE } from "../../view/flow/orbital";
import { wordFlowItem } from "../../view/flow/words";
import { cutText } from "../../view/wording";
import { useAreaSize } from "./areaSize";

const LEFT = 64;
const RIGHT = 64;
const TOP = 72;
const BOTTOM = 64;

const LABEL_COLUMNS = 3;

const NOTE_DROP = 26;
const TIER_GAP = 14;

const NOTE_DESCENT = 4;
const NOTE_CLEARANCE = 8;

const RING_RADIUS = 12;

const NOTES_BOTTOM = NOTE_DROP + TIER_GAP + NOTE_DESCENT;

const FIX_LABEL_GAP = 24;
const FIX_LABEL_RISE = 2;
const FIX_NOTE_DROP = 12;
const FIX_LABEL_MARGIN = 8;

const STUB_INSET = 40;
const STUB_LABEL_GAP = 10;

const MERGE_NOTE_INSET = 10;

const MIN_ROW_GAP = NOTE_DROP + TIER_GAP + NOTE_DESCENT + NOTE_CLEARANCE + RING_RADIUS;
const MAX_ROW_GAP = 84;

interface Scale {
  readonly x: (column: number) => number;
  readonly y: (row: number) => number;
  readonly gap: number;
  readonly width: number;
  readonly height: number;
}

function layMetro(metro: Metro, size: AreaSize): Scale {
  const rows = metro.rows + (metro.history === null ? 0 : 1);
  const step = (size.width - LEFT - RIGHT) / Math.max(1, metro.columns - 1);
  const room = (size.height - TOP - BOTTOM) / Math.max(1, rows);
  const gap = Math.min(MAX_ROW_GAP, Math.max(MIN_ROW_GAP, room));
  return {
    x: (column) => LEFT + column * step,
    y: (row) => TOP + (row + 0.5) * gap,
    gap,
    width: size.width,
    height: Math.max(size.height, TOP + BOTTOM + rows * gap),
  };
}

function pickLineColour(line: MetroLine): string {
  if (line.reach === "failed") {
    return "var(--error)";
  }
  return line.reach === "held" ? "var(--warn)" : `var(--role-${line.hue})`;
}

export function MetroDrawing({
  metro,
  chosen,
  onTask,
}: {
  readonly metro: Metro;
  readonly chosen: string | null;
  readonly onTask: (id: string) => void;
}) {
  const area = useRef<HTMLDivElement>(null);
  const scale = layMetro(metro, useAreaSize(area));
  return (
    <div className="metro" ref={area}>
      {metro.leftOut === null ? null : <p className="metro-left-out">{metro.leftOut}</p>}
      <svg
        className="metro-map"
        width={scale.width}
        height={scale.height}
        viewBox={`0 0 ${scale.width} ${scale.height}`}
        role="img"
        aria-label="Metro"
      >
        <StationHeads stations={metro.stations} scale={scale} />
        {metro.lines.map((line) => (
          <LineBranch key={`branch-${line.id}`} line={line} scale={scale} />
        ))}
        {metro.lines.map((line) => (
          <Line
            key={line.id}
            line={line}
            stations={metro.stations}
            scale={scale}
            chosen={line.id === chosen}
            onTask={onTask}
          />
        ))}
        <Stub metro={metro} scale={scale} chosen={chosen === LANDED_SPOKE} onTask={onTask} />
        <Chip chip={metro.chips.checks} scale={scale} />
        <Chip chip={metro.chips.reviews} scale={scale} />
      </svg>
    </div>
  );
}

type StationList = Metro["stations"];

function StationHeads({
  stations,
  scale,
}: {
  readonly stations: StationList;
  readonly scale: Scale;
}) {
  return (
    <g className="metro-heads">
      {stations.map(({ station, label }, column) => (
        <g key={station}>
          <line
            className="metro-guide"
            x1={scale.x(column)}
            x2={scale.x(column)}
            y1={TOP - 16}
            y2={scale.height - BOTTOM}
          />
          <text className="metro-head" x={scale.x(column)} y={TOP - 28} textAnchor="middle">
            {label}
          </text>
        </g>
      ))}
    </g>
  );
}

function LineBranch({ line, scale }: { readonly line: MetroLine; readonly scale: Scale }) {
  if (line.branch === null) {
    return null;
  }
  const frame = { x: scale.x, y: scale.y, ring: RING_RADIUS, notesBottom: NOTES_BOTTOM };
  return <path className="metro-branch" d={routeBranch(line.branch, line.row, frame).path} />;
}

function placeLabel(line: MetroLine, scale: Scale) {
  const y = scale.y(line.row);
  if (isDraftStart(line)) {
    const chars = countLabelChars(scale.x(LABEL_COLUMNS) - scale.x(0), FLAT_LABEL_FONT);
    return { x: scale.x(0) - 10, y: y - 16, anchor: "start" as const, chars };
  }
  const x = scale.x(line.start) - FIX_LABEL_GAP;
  const chars = countLabelChars(x - FIX_LABEL_MARGIN, FLAT_LABEL_FONT);
  return { x, y: y - FIX_LABEL_RISE, anchor: "end" as const, chars };
}

function Line({
  line,
  stations,
  scale,
  chosen,
  onTask,
}: {
  readonly line: MetroLine;
  readonly stations: StationList;
  readonly scale: Scale;
  readonly chosen: boolean;
  readonly onTask: (id: string) => void;
}) {
  const y = scale.y(line.row);
  const colour = pickLineColour(line);
  const label = wordFlowItem(line.id, line.title);
  const place = placeLabel(line, scale);
  const end = scale.x(stations.length - 1);
  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: a click selects the task, as j/k do.
    <g
      className={`metro-line${chosen ? " chosen" : ""}`}
      data-task={line.id}
      aria-current={chosen ? "true" : undefined}
      opacity={line.fade}
      onClick={() => onTask(line.id)}
    >
      <title>{label}</title>
      <line
        className="metro-ahead"
        x1={scale.x(line.reached)}
        x2={end}
        y1={y}
        y2={y}
        style={{ stroke: colour }}
      />
      <line
        className="metro-track"
        x1={scale.x(line.start)}
        x2={scale.x(line.reached)}
        y1={y}
        y2={y}
        style={{ stroke: colour }}
      />
      <Nodes line={line} stations={stations} scale={scale} colour={colour} />
      <text className="metro-label" x={place.x} y={place.y} textAnchor={place.anchor}>
        {cutText(label, place.chars)}
      </text>
      <Notes line={line} scale={scale} />
    </g>
  );
}

function Nodes({
  line,
  stations,
  scale,
  colour,
}: {
  readonly line: MetroLine;
  readonly stations: StationList;
  readonly scale: Scale;
  readonly colour: string;
}) {
  const y = scale.y(line.row);
  return (
    <>
      {stations.map(({ station }, column) =>
        column < line.start ? null : column === line.reached ? (
          <Reached key={station} line={line} x={scale.x(column)} y={y} colour={colour} />
        ) : (
          <circle
            key={station}
            className="metro-node"
            cx={scale.x(column)}
            cy={y}
            r={5}
            style={{ stroke: pickNodeColour(column, line.reached, colour) }}
          />
        ),
      )}
    </>
  );
}

function pickNodeColour(column: number, reached: number, colour: string): string {
  return column < reached ? colour : "var(--border-strong)";
}

function Reached({
  line,
  x,
  y,
  colour,
}: {
  readonly line: MetroLine;
  readonly x: number;
  readonly y: number;
  readonly colour: string;
}) {
  switch (line.reach) {
    case "passed":
      return (
        <g className="metro-reached passed">
          <circle cx={x} cy={y} r={10} />
          <path d={`M${x - 4},${y} l3,3 l6,-6`} />
        </g>
      );
    case "here":
      return (
        <g className="metro-reached here">
          <circle className="ring" cx={x} cy={y} r={RING_RADIUS} />
          <circle cx={x} cy={y} r={7} />
        </g>
      );
    case "failed":
      return (
        <g className="metro-reached failed">
          <circle cx={x} cy={y} r={11} />
          <text x={x} y={y + 4} textAnchor="middle">
            !
          </text>
        </g>
      );
    case "held":
      return (
        <circle className="metro-reached held" cx={x} cy={y} r={9} style={{ stroke: colour }} />
      );
    case "drafted":
      return (
        <circle className="metro-reached drafted" cx={x} cy={y} r={8} style={{ stroke: colour }} />
      );
  }
}

function Notes({ line, scale }: { readonly line: MetroLine; readonly scale: Scale }) {
  const y = scale.y(line.row) + NOTE_DROP;
  const notes = [
    { key: "reason", note: line.reason, y: line.reason?.tier === "below" ? y + TIER_GAP : y },
    { key: "lenses", note: line.lenses, y },
  ];
  return (
    <>
      {notes.map(({ key, note, y: at }) =>
        note?.text ? (
          <text
            key={key}
            className="metro-note"
            x={scale.x(note.column)}
            y={at}
            textAnchor="middle"
          >
            {note.text}
          </text>
        ) : null,
      )}
      <MergeNote note={line.mergeNote} scale={scale} y={y} />
      <BranchLabel line={line} scale={scale} />
    </>
  );
}

function MergeNote({
  note,
  scale,
  y,
}: {
  readonly note: MetroNote | null;
  readonly scale: Scale;
  readonly y: number;
}) {
  if (note === null) {
    return null;
  }
  return (
    <text className="metro-note" x={scale.x(note.column) + MERGE_NOTE_INSET} y={y}>
      {note.text}
    </text>
  );
}

function BranchLabel({ line, scale }: { readonly line: MetroLine; readonly scale: Scale }) {
  if (line.branch === null) {
    return null;
  }
  return (
    <text
      className="metro-note branch"
      x={scale.x(line.start) - FIX_LABEL_GAP}
      y={scale.y(line.row) + FIX_NOTE_DROP}
      textAnchor="end"
    >
      {line.branch.label}
    </text>
  );
}

function Stub({
  metro,
  scale,
  chosen,
  onTask,
}: {
  readonly metro: Metro;
  readonly scale: Scale;
  readonly chosen: boolean;
  readonly onTask: (id: string) => void;
}) {
  if (metro.history === null) {
    return null;
  }
  const { label } = metro.history;
  const y = scale.y(metro.rows);
  const start = scale.x(metro.columns - 2) + STUB_INSET;
  const done = scale.x(metro.columns - 1);
  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: a click selects the stub, as j/k do.
    <g
      className={`metro-stub${chosen ? " chosen" : ""}`}
      data-task={LANDED_SPOKE}
      aria-current={chosen ? "true" : undefined}
      onClick={() => onTask(LANDED_SPOKE)}
    >
      <title>{label}</title>
      <line className="metro-track" x1={start} x2={done} y1={y} y2={y} />
      <circle className="metro-node" cx={done} cy={y} r={5} />
      <text className="metro-label" x={start - STUB_LABEL_GAP} y={y + 4} textAnchor="end">
        {label}
      </text>
    </g>
  );
}

function Chip({ chip, scale }: { readonly chip: MetroNote; readonly scale: Scale }) {
  const x = scale.x(chip.column);
  const y = scale.height - 36;
  return (
    <g className="metro-chip">
      <rect x={x - 62} y={y - 13} width={124} height={26} rx={13} />
      <text x={x} y={y + 4} textAnchor="middle">
        {chip.text}
      </text>
    </g>
  );
}
