import { useRef, useState } from "react";
import { LANDED_SPOKE } from "../../view/flow/orbital";
import {
  GATE_COLUMNS,
  GATE_LEGEND,
  type GateRow,
  type GroupShow,
  listCollapsed,
  listTraceRows,
  SPAN_LEGEND,
  type Trace,
  type TraceAxis,
  type TraceRow,
  type TraceSpan,
} from "../../view/flow/trace";
import type { FlowHistory } from "../../view/flow/window";
import { tokenText } from "../../view/usage";
import { useAreaSize } from "./areaSize";

/** The height of a waterfall row, its bar's inset, and the height of the axis's header row. */
const ROW_HEIGHT = 27;
const BAR_INSET = 5;
const AXIS_HEIGHT = 22;

/** The room kept at either end of the time axis, and the narrowest a bar draws. */
const PAD = 8;
const MIN_BAR = 3;

/**
 * The Trace tab's drawing of `trace`: the Gates by landing card, the Why merges are held card
 * beside it while merges are held, and the waterfall below, its bars scaled to its area's width
 * and redrawn on resize, its groups collapsible by their caret, the item `chosen` marked; a click
 * on a row or a bar told to `onTask`, the history row's as Orbital's landed spoke's.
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
        <GatesCard
          key={trace.windowGates === null ? "session" : "live"}
          gates={trace.gates}
          windowGates={trace.windowGates}
        />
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

/** Which landings the Gates by landing card lists in Live: the window's, or every one. */
type GatesShown = "window" | "all";

/**
 * The Gates by landing card: a row of coloured cells per landed task, the landings of
 * `windowGates` in Live with a `Show all` button switching to every landing of `gates` and back,
 * every landing in Session, and the legend.
 */
function GatesCard({
  gates,
  windowGates,
}: {
  readonly gates: readonly GateRow[];
  readonly windowGates: readonly GateRow[] | null;
}) {
  const [shown, setShown] = useState<GatesShown>("window");
  const listed = windowGates === null || shown === "all" ? gates : windowGates;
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
          {listed.map((row) => (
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
      {windowGates === null ? null : (
        <button
          type="button"
          className="trace-show-all"
          onClick={() => setShown(shown === "all" ? "window" : "all")}
        >
          {shown === "all" ? "Show window" : "Show all"}
        </button>
      )}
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

/** The user's `choices` with the group `key`, now `collapsed` or not, switched the other way. */
function toggleChoice(
  choices: ReadonlyMap<string, GroupShow>,
  key: string,
  collapsed: ReadonlySet<string>,
): ReadonlyMap<string, GroupShow> {
  return new Map([...choices, [key, collapsed.has(key) ? "open" : "collapsed"]]);
}

/**
 * The waterfall card: the notes on earlier tasks left out past its limit and on tasks left out
 * for want of times, then the axis's header row, sticking to the top while the rows scroll, the
 * history row first in Live, and a label and a bar per row, scaled to the axis's measured
 * width, each group open or collapsed as the user chose with its caret, else as it first shows,
 * the item `chosen` marked; a click on a row or bar told to `onTask`.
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
  const [choices, setChoices] = useState<ReadonlyMap<string, GroupShow>>(new Map());
  const area = useRef<HTMLDivElement>(null);
  const { width } = useAreaSize(area);
  const collapsed = listCollapsed(trace.groups, choices);
  const rows = listTraceRows(trace.groups, collapsed);
  const onToggle = (key: string) => setChoices((before) => toggleChoice(before, key, collapsed));
  const { history } = trace;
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
      {trace.leftOut === null ? null : <p className="trace-left-out">{trace.leftOut}</p>}
      {trace.untimed === null ? null : <p className="trace-untimed">{trace.untimed}</p>}
      <div className="trace-rows">
        <div className="trace-axis">
          <span />
          <div ref={area}>
            <svg
              className="trace-svg"
              width={width}
              height={AXIS_HEIGHT}
              viewBox={`0 0 ${width} ${AXIS_HEIGHT}`}
              aria-hidden="true"
            >
              {trace.axis === null ? null : <Ticks axis={trace.axis} width={width} y={15} />}
            </svg>
          </div>
        </div>
        <ol className="trace-labels">
          {history === null ? null : (
            <HistoryLabel history={history} chosen={chosen === LANDED_SPOKE} onTask={onTask} />
          )}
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
        <Bars
          rows={rows}
          axis={trace.axis}
          width={width}
          historyRows={history === null ? 0 : 1}
          chosen={chosen}
          onTask={onTask}
        />
      </div>
    </section>
  );
}

/**
 * The label of the row of `history`, `3 landed earlier`, `chosen` marked; a click told
 * to `onTask` as Orbital's landed spoke's, opening the Landed card.
 */
function HistoryLabel({
  history,
  chosen,
  onTask,
}: {
  readonly history: FlowHistory;
  readonly chosen: boolean;
  readonly onTask: (id: string) => void;
}) {
  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents: Flow's keys are bound on the page.
    <li
      className="trace-label depth-0 trace-history-row"
      data-task={LANDED_SPOKE}
      aria-current={chosen ? "true" : undefined}
      onClick={() => onTask(LANDED_SPOKE)}
    >
      <b title={history.label}>{history.label}</b>
    </li>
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

/**
 * The bars of `rows` on `axis`, an SVG `width` wide, below the history rows' empty lanes, as
 * many as `historyRows`, the task `chosen` marked; a click on a bar told to `onTask`.
 */
function Bars({
  rows,
  axis,
  width,
  historyRows,
  chosen,
  onTask,
}: {
  readonly rows: readonly TraceRow[];
  readonly axis: TraceAxis | null;
  readonly width: number;
  readonly historyRows: number;
  readonly chosen: string | null;
  readonly onTask: (id: string) => void;
}) {
  const height = (historyRows + rows.length) * ROW_HEIGHT;
  return (
    <div className="trace-bars">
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
                y={(historyRows + index) * ROW_HEIGHT}
                x={(time) => placeTime(axis, width, time)}
                chosen={row.span.task === chosen}
                onTask={onTask}
              />
            ))}
      </svg>
    </div>
  );
}

/** The axis's worded ticks along `width`, at `y`, and `now` at its end. */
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
      {axis.ticks.map(({ at, label }) => (
        <text
          key={at}
          className="trace-tick"
          x={placeTime(axis, width, at)}
          y={y}
          textAnchor="middle"
        >
          {label}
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
