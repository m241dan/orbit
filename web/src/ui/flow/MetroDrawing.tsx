import { useRef } from "react";
import {
  cutLabel,
  METRO_STATIONS,
  type Metro,
  type MetroLine,
  type MetroNote,
} from "../../view/flow/metro";
import { wordFlowItem } from "../../view/flow/words";
import { type Size, useAreaSize } from "./areaSize";

/** The margins around the stations' columns, room for the heads above and the chips below. */
const LEFT = 64;
const RIGHT = 64;
const TOP = 72;
const BOTTOM = 64;

/** About how wide a character of a line's label is, and how many columns its label may span. */
const CHAR_WIDTH = 7;
const LABEL_COLUMNS = 3;

/** How far under a row's node its notes sit, and how far apart their tiers are. */
const NOTE_DROP = 26;
const TIER_GAP = 14;

/** How far a note's glyphs reach below its baseline, and the clear space kept under them. */
const NOTE_DESCENT = 4;
const NOTE_CLEARANCE = 8;

/** The radius of the `here` ring, the largest of a row's nodes. */
const RING_RADIUS = 12;

/**
 * The gap between lines: as wide as fits, within these bounds; at the least, room for a reason on
 * the lower tier of notes above the next row's largest node.
 */
const MIN_ROW_GAP = NOTE_DROP + TIER_GAP + NOTE_DESCENT + NOTE_CLEARANCE + RING_RADIUS;
const MAX_ROW_GAP = 84;

/** How the abstract units of a map land on the drawing: each column's `x`, each row's `y`. */
interface Scale {
  readonly x: (column: number) => number;
  readonly y: (row: number) => number;
  readonly gap: number;
  readonly width: number;
  readonly height: number;
}

/** How `metro`'s columns and rows scale to `size`, growing taller when its lines need it. */
function layMetro(metro: Metro, size: Size): Scale {
  const step = (size.width - LEFT - RIGHT) / Math.max(1, metro.columns - 1);
  const room = (size.height - TOP - BOTTOM) / Math.max(1, metro.rows);
  const gap = Math.min(MAX_ROW_GAP, Math.max(MIN_ROW_GAP, room));
  return {
    x: (column) => LEFT + column * step,
    y: (row) => TOP + (row + 0.5) * gap,
    gap,
    width: size.width,
    height: Math.max(size.height, TOP + BOTTOM + metro.rows * gap),
  };
}

/** The colour of `line`: the error's when it failed, the warning's when held, else its hue. */
function pickLineColour(line: MetroLine): string {
  if (line.reach === "failed") {
    return "var(--error)";
  }
  return line.reach === "held" ? "var(--warn)" : `var(--role-${line.hue})`;
}

/**
 * The Metro tab's drawing of `metro`, an SVG scaled to its area's size and redrawn on resize: the
 * station heads, a line per task, the task `chosen` emphasised, the capacity chips, and over them
 * the note on the earlier tasks left out, if any; a click on a line or its nodes told to `onTask`.
 */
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
      {metro.earlier === null ? null : <p className="metro-earlier">{metro.earlier}</p>}
      <svg
        className="metro-map"
        width={scale.width}
        height={scale.height}
        viewBox={`0 0 ${scale.width} ${scale.height}`}
        role="img"
        aria-label="Metro"
      >
        <StationHeads scale={scale} />
        {metro.lines.map((line) => (
          <LineBranch key={`branch-${line.id}`} line={line} scale={scale} />
        ))}
        {metro.lines.map((line) => (
          <Line
            key={line.id}
            line={line}
            scale={scale}
            chosen={line.id === chosen}
            onTask={onTask}
          />
        ))}
        <Chip chip={metro.chips.checks} scale={scale} />
        <Chip chip={metro.chips.reviews} scale={scale} />
      </svg>
    </div>
  );
}

/** Each station's head and the dotted guide down its column. */
function StationHeads({ scale }: { readonly scale: Scale }) {
  return (
    <g className="metro-heads">
      {METRO_STATIONS.map(({ station, label }, column) => (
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

/** The dashed branch from the line a fix `line` came from down to its start, if it has one. */
function LineBranch({ line, scale }: { readonly line: MetroLine; readonly scale: Scale }) {
  if (line.branch === null) {
    return null;
  }
  const fromX = scale.x(line.branch.column);
  const toY = scale.y(line.row);
  const track = toY - scale.gap / 2;
  return (
    <path
      className="metro-branch"
      d={`M${fromX},${scale.y(line.branch.row) + 10} V${track} H${scale.x(0)} V${toY - 8}`}
      style={{ stroke: pickLineColour(line) }}
    />
  );
}

/**
 * The line of `line`: solid to its station and dotted beyond, its nodes, the node it reached drawn
 * by how it got there, its label cut to its space with the whole in its tooltip, the notes under
 * its stations, `chosen` emphasised; a click told to `onTask`.
 */
function Line({
  line,
  scale,
  chosen,
  onTask,
}: {
  readonly line: MetroLine;
  readonly scale: Scale;
  readonly chosen: boolean;
  readonly onTask: (id: string) => void;
}) {
  const y = scale.y(line.row);
  const colour = pickLineColour(line);
  const label = wordFlowItem(line.id, line.title);
  const chars = Math.floor((scale.x(LABEL_COLUMNS) - scale.x(0)) / CHAR_WIDTH);
  const end = scale.x(METRO_STATIONS.length - 1);
  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: a click selects the task, as j/k do.
    <g
      className={`metro-line${chosen ? " chosen" : ""}`}
      data-task={line.id}
      aria-current={chosen ? "true" : undefined}
      onClick={() => onTask(line.id)}
    >
      <title>{label}</title>
      <line
        className="metro-ahead"
        x1={scale.x(line.column)}
        x2={end}
        y1={y}
        y2={y}
        style={{ stroke: colour }}
      />
      <line
        className="metro-track"
        x1={scale.x(0)}
        x2={scale.x(line.column)}
        y1={y}
        y2={y}
        style={{ stroke: colour }}
      />
      <Nodes line={line} scale={scale} colour={colour} />
      <text className="metro-label" x={scale.x(0) - 10} y={y - 16}>
        {cutLabel(label, chars)}
      </text>
      <Notes line={line} scale={scale} />
    </g>
  );
}

/** The nodes of `line` at each station, passed ones in its `colour`, the reached one by its reach. */
function Nodes({
  line,
  scale,
  colour,
}: {
  readonly line: MetroLine;
  readonly scale: Scale;
  readonly colour: string;
}) {
  const y = scale.y(line.row);
  return (
    <>
      {METRO_STATIONS.map(({ station }, column) =>
        column === line.column ? (
          <Reached key={station} line={line} x={scale.x(column)} y={y} colour={colour} />
        ) : (
          <circle
            key={station}
            className="metro-node"
            cx={scale.x(column)}
            cy={y}
            r={5}
            style={{ stroke: column < line.column ? colour : "var(--border-strong)" }}
          />
        ),
      )}
    </>
  );
}

/**
 * The node `line` reached, at `x`, `y`: done, here now, failed with `!`, held, or a draft's,
 * hollow in its `colour`.
 */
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

/**
 * The notes under `line`'s stations: why it failed, under the station it failed at, a tier lower
 * when another note shares its column; the lens letters under Lenses; the findings and fixes
 * under Merge pass; and its branch's label.
 */
function Notes({ line, scale }: { readonly line: MetroLine; readonly scale: Scale }) {
  const y = scale.y(line.row) + NOTE_DROP;
  const notes = [
    { key: "reason", note: line.reason, y: line.reason?.tier === "below" ? y + TIER_GAP : y },
    { key: "lenses", note: line.lenses, y },
    { key: "merge", note: line.mergeNote, y },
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
      {line.branch === null ? null : (
        <text className="metro-note branch" x={scale.x(0) - 10} y={y}>
          {line.branch.label}
        </text>
      )}
    </>
  );
}

/** A capacity `chip`, centred under its station's column near the foot of the map. */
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
