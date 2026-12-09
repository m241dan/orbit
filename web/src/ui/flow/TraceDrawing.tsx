import { useRef, useState } from "react";
import {
  GATE_COLUMNS,
  type GateRow,
  listTraceRows,
  type Trace,
  type TraceAxis,
  type TraceRow,
  type TraceSpan,
} from "../../view/flow/trace";
import { tokenText } from "../../view/usage";
import { useAreaSize } from "./areaSize";

/** The height of a waterfall row, its bar's inset, and the room for the axis's labels under it. */
const ROW_HEIGHT = 27;
const BAR_INSET = 5;
const AXIS_HEIGHT = 22;

/** The room kept at either end of the time axis, and the narrowest a bar draws. */
const PAD = 8;
const MIN_BAR = 3;

/** What the gates' legend names, each with the look its swatch takes. */
const GATE_LEGEND: readonly { readonly look: string; readonly label: string }[] = [
  { look: "passed", label: "passed / clean" },
  { look: "finding", label: "finding" },
  { look: "failed", label: "blocking / failed" },
  { look: "running", label: "running" },
  { look: "pending", label: "waiting" },
];

/** What the waterfall's legend names, each with the kind its swatch takes. */
const SPAN_LEGEND: readonly { readonly kind: string; readonly label: string }[] = [
  { kind: "code", label: "code" },
  { kind: "checks", label: "checks" },
  { kind: "review", label: "review" },
];

/**
 * The Trace tab's drawing of `trace`: the Gates by landing card, the Why merges are held card
 * beside it while merges are held, and the waterfall below, its bars scaled to its area's width
 * and redrawn on resize, its groups collapsible by their caret, the task `chosen` marked; a click
 * on a row or a bar told to `onTask`.
 */
export function TraceDrawing({
  trace,
  chosen,
  onTask,
}: {
  readonly trace: Trace;
  readonly chosen: string | null;
  readonly onTask: (id: string) => void;
}) {
  return (
    <div className="trace">
      <div className="trace-cards">
        <GatesCard gates={trace.gates} />
        {trace.why === null ? null : (
          <section className="card trace-card trace-why" aria-label="Why merges are held">
            <div className="card-head">Why merges are held</div>
            <p>{trace.why}</p>
          </section>
        )}
      </div>
      <Waterfall trace={trace} chosen={chosen} onTask={onTask} />
    </div>
  );
}

/** The Gates by landing card: a row of coloured cells per landed task, and the legend. */
function GatesCard({ gates }: { readonly gates: readonly GateRow[] }) {
  return (
    <section className="card trace-card trace-gates" aria-label="Gates by landing">
      <div className="card-head">
        Gates by landing <span className="sub">newest first</span>
      </div>
      <table>
        <thead>
          <tr>
            <th aria-label="Task" />
            <th aria-label="Commit" />
            {GATE_COLUMNS.map((column) => (
              <th key={column}>{column}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {gates.map((row) => (
            <tr key={row.id} data-task={row.id}>
              <th scope="row">#{row.id}</th>
              <td className="trace-commit">{row.commit}</td>
              {row.cells.map((cell, index) => (
                <td
                  key={GATE_COLUMNS[index]}
                  className="trace-gate"
                  data-look={cell.look}
                  title={cell.label}
                />
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <div className="legend">
        {GATE_LEGEND.map(({ look, label }) => (
          <span key={look}>
            <i className="trace-swatch" data-look={look} />
            {label}
          </span>
        ))}
      </div>
    </section>
  );
}

/** The groups' keys of `collapsed` with `key` closed if it was open, else opened. */
function toggleKey(collapsed: ReadonlySet<string>, key: string): ReadonlySet<string> {
  return collapsed.has(key)
    ? new Set([...collapsed].filter((each) => each !== key))
    : new Set([...collapsed, key]);
}

/**
 * The waterfall card: the note on tasks left out for want of times, then a label and a bar per
 * row, the groups whose caret was clicked closed, the task `chosen` marked; a click on a row or
 * bar told to `onTask`.
 */
function Waterfall({
  trace,
  chosen,
  onTask,
}: {
  readonly trace: Trace;
  readonly chosen: string | null;
  readonly onTask: (id: string) => void;
}) {
  const [collapsed, setCollapsed] = useState<ReadonlySet<string>>(new Set());
  const rows = listTraceRows(trace.groups, collapsed);
  const onToggle = (key: string) => setCollapsed((before) => toggleKey(before, key));
  return (
    <section className="card trace-card trace-waterfall" aria-label="Trace waterfall">
      <div className="card-head">
        Trace <span className="sub">outlined = path to the hold lifting</span>
        <span className="legend">
          {SPAN_LEGEND.map(({ kind, label }) => (
            <span key={kind}>
              <i className={`trace-swatch ${kind}`} />
              {label}
            </span>
          ))}
        </span>
      </div>
      {trace.untimed === null ? null : <p className="trace-untimed">{trace.untimed}</p>}
      <div className="trace-rows">
        <ol className="trace-labels">
          {rows.map((row) => (
            <RowLabel
              key={row.key}
              row={row}
              chosen={row.span.task === chosen}
              collapsed={row.group !== null && collapsed.has(row.group)}
              onTask={onTask}
              onToggle={onToggle}
            />
          ))}
        </ol>
        <Bars rows={rows} axis={trace.axis} chosen={chosen} onTask={onTask} />
      </div>
    </section>
  );
}

/**
 * The label of `row`: a group's caret, `collapsed` or open, told to `onToggle`, its label and its
 * note, each cut with an ellipsis and whole in its tooltip, `chosen` marked; a click told to
 * `onTask`.
 */
function RowLabel({
  row,
  chosen,
  collapsed,
  onTask,
  onToggle,
}: {
  readonly row: TraceRow;
  readonly chosen: boolean;
  readonly collapsed: boolean;
  readonly onTask: (id: string) => void;
  readonly onToggle: (key: string) => void;
}) {
  const { span, group } = row;
  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents: Flow's keys are bound on the page.
    <li
      className={`trace-label depth-${row.depth}`}
      data-task={span.task}
      aria-current={chosen ? "true" : undefined}
      onClick={() => onTask(span.task)}
    >
      {group === null ? null : (
        <Caret label={span.label} group={group} collapsed={collapsed} onToggle={onToggle} />
      )}
      <b title={span.label}>{span.label}</b>
      {span.note === "" ? null : <span title={span.note}>{span.note}</span>}
    </li>
  );
}

/**
 * The caret of the group `group`, headed `label`, `collapsed` or open; a click told to
 * `onToggle`, and not to the row, so it doesn't select the task.
 */
function Caret({
  label,
  group,
  collapsed,
  onToggle,
}: {
  readonly label: string;
  readonly group: string;
  readonly collapsed: boolean;
  readonly onToggle: (key: string) => void;
}) {
  return (
    <button
      type="button"
      className="trace-caret"
      tabIndex={-1}
      aria-expanded={!collapsed}
      aria-label={`${collapsed ? "Open" : "Close"} ${label}`}
      onClick={(event) => {
        event.stopPropagation();
        onToggle(group);
      }}
    >
      {collapsed ? "▸" : "▾"}
    </button>
  );
}

/** Where a time lands across `width` on `axis`. */
function placeTime(axis: TraceAxis, width: number, time: number): number {
  const length = Math.max(1, axis.end - axis.start);
  return PAD + ((time - axis.start) / length) * (width - 2 * PAD);
}

/** The time `at` as the axis's labels read it, `10:44`, in the browser's time zone. */
function wordTick(at: number): string {
  const time = new Date(at);
  const pad = (part: number) => String(part).padStart(2, "0");
  return `${pad(time.getHours())}:${pad(time.getMinutes())}`;
}

/**
 * The bars of `rows` on `axis`, an SVG as wide as its area and redrawn on resize, with the
 * axis's ticks under them, the task `chosen` marked; a click on a bar told to `onTask`.
 */
function Bars({
  rows,
  axis,
  chosen,
  onTask,
}: {
  readonly rows: readonly TraceRow[];
  readonly axis: TraceAxis | null;
  readonly chosen: string | null;
  readonly onTask: (id: string) => void;
}) {
  const area = useRef<HTMLDivElement>(null);
  const { width } = useAreaSize(area);
  const height = rows.length * ROW_HEIGHT + AXIS_HEIGHT;
  return (
    <div className="trace-bars" ref={area}>
      <svg
        className="trace-svg"
        width={width}
        height={height}
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label="Trace"
      >
        {axis === null
          ? null
          : rows.map((row, index) => (
              <Bar
                key={row.key}
                span={row.span}
                y={index * ROW_HEIGHT}
                x={(time) => placeTime(axis, width, time)}
                chosen={row.span.task === chosen}
                onTask={onTask}
              />
            ))}
        {axis === null ? null : (
          <Ticks axis={axis} width={width} y={rows.length * ROW_HEIGHT + 15} />
        )}
      </svg>
    </div>
  );
}

/** The axis's ticks at round minutes along `width`, at `y`, and `now` at its end. */
function Ticks({
  axis,
  width,
  y,
}: {
  readonly axis: TraceAxis;
  readonly width: number;
  readonly y: number;
}) {
  return (
    <g className="trace-ticks">
      {axis.ticks.map((at) => (
        <text
          key={at}
          className="trace-tick"
          x={placeTime(axis, width, at)}
          y={y}
          textAnchor="middle"
        >
          {wordTick(at)}
        </text>
      ))}
      <text className="trace-tick" x={width - PAD} y={y} textAnchor="end">
        now
      </text>
    </g>
  );
}

/**
 * The bar of `span` on its row at `y`, from `x` of its start to its end, outlined on the path,
 * `chosen` marked, its tooltip naming it and its tokens; a click told to `onTask`.
 */
function Bar({
  span,
  y,
  x,
  chosen,
  onTask,
}: {
  readonly span: TraceSpan;
  readonly y: number;
  readonly x: (time: number) => number;
  readonly chosen: boolean;
  readonly onTask: (id: string) => void;
}) {
  const left = x(span.start);
  const named = span.note === "" ? span.label : `${span.label} · ${span.note}`;
  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: a click selects the task, as j/k do.
    <g
      className={`trace-bar ${span.kind}${span.mark === "path" ? " path" : ""}${chosen ? " chosen" : ""}`}
      data-task={span.task}
      data-tokens={span.tokens}
      onClick={() => onTask(span.task)}
    >
      <title>{`${named} · ${tokenText(span.tokens)} tokens`}</title>
      <rect className="trace-lane" x={0} y={y + 1} width="100%" height={ROW_HEIGHT - 2} rx={4} />
      <rect
        className="trace-span"
        x={left}
        y={y + BAR_INSET}
        width={Math.max(MIN_BAR, x(span.end) - left)}
        height={ROW_HEIGHT - 2 * BAR_INSET}
        rx={4}
      />
    </g>
  );
}
