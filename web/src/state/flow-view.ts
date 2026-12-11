/**
 * What the Flow view draws of the app's state, and its single-entry caches: each tab's drawing,
 * the tasks Flow's filter keeps, the Landed card and the order `j`/`k` step through, each built
 * once per equal source, and while a drawing reads the clock, once per time. The caches are this module's only mutable state, kept out of `app.ts`,
 * whose `reduce` stays a pure function of its state and event.
 */

import type { TaskState } from "../protocol";
import type { AgentRow } from "../view/agents";
import { type FlowContext, type FlowTasks, selectFlowTasks } from "../view/flow/filters";
import { buildMetro } from "../view/flow/metro";
import { buildOrbital } from "../view/flow/orbital";
import { listOrbitalStrips } from "../view/flow/orbital3d";
import { buildTrace } from "../view/flow/trace";
import type { FlowHistory } from "../view/flow/window";
import type { TitledTask } from "../view/tasks";
import type { AppState } from "./app";
import {
  type Flow,
  type FlowDimension,
  type FlowDrawing,
  type FlowWindow,
  isFoldChosen,
} from "./flow";

/** What Flow's filter reads of a running agent: its id and the task it works on. */
export type FlowAgent = Pick<AgentRow, "agentId" | "taskId">;

/**
 * Where the tasks Flow shows come from: the session's `tasks`, Flow's own state, the work
 * waiting to merge, the holds on merges, the held requests and the running `agents`.
 */
export type FlowSource = Pick<AppState, "flow" | "waitingToMerge" | "mergeHolds" | "held"> & {
  readonly tasks: readonly TaskState[];
  readonly agents: readonly FlowAgent[];
};

/** What Flow's filter reads in `state`: the session's tasks and agents, and the rest as it is. */
export function readFlowSource(state: AppState): FlowSource {
  return { ...state, tasks: state.conversation.tasks, agents: state.agentsPane.rows };
}

/** Whether `before` and `after` name the same agents working on the same tasks, in order. */
export function isSameFlowAgents(
  before: readonly FlowAgent[],
  after: readonly FlowAgent[],
): boolean {
  return (
    before.length === after.length &&
    before.every(
      (agent, index) =>
        agent.agentId === after[index]?.agentId && agent.taskId === after[index]?.taskId,
    )
  );
}

/**
 * What Flow's Needs attention reads in `source`: the work waiting to merge, the holds on merges,
 * the agents with a call held for approval and the task each running agent works on.
 */
export function findFlowContext(source: FlowSource): FlowContext {
  return {
    waitingToMerge: source.waitingToMerge,
    mergeHolds: source.mergeHolds,
    heldAgents: source.held.flatMap((request) =>
      request.type === "tool_call_held" ? [request.agent_id] : [],
    ),
    agentTasks: new Map(source.agents.map((agent) => [agent.agentId, agent.taskId])),
  };
}

/** Whether `before` and `after` show Flow's tasks under the same filter and window. */
function isSameFlowShown(before: Flow, after: Flow): boolean {
  return before.filter === after.filter && before.window === after.window;
}

/**
 * Whether Flow builds the same of `before` as of `after`: the same tasks under the same filter
 * and window, with the same work waiting to merge, holds, held requests and agents on the same
 * tasks.
 */
function isSameFlowInput(before: FlowSource, after: FlowSource): boolean {
  return (
    before.tasks === after.tasks &&
    isSameFlowShown(before.flow, after.flow) &&
    before.waitingToMerge === after.waitingToMerge &&
    before.mergeHolds === after.mergeHolds &&
    before.held === after.held &&
    isSameFlowAgents(before.agents, after.agents)
  );
}

/**
 * `build`, remembering its last input and what it built of it: an input `isSame` as the last
 * gets what was built of that, without building again.
 */
function rememberLast<I, O>(
  isSame: (last: I, next: I) => boolean,
  build: (input: I) => O,
): (input: I) => O {
  // The module's only changing state, one entry per cache, kept here rather than in `app.ts`: a
  // task event's derivations, the drawing, the Landed card and `j`/`k`'s order, each read the
  // same build rather than building the session's again.
  let last: { readonly input: I; readonly built: O } | null = null;
  return (input) => {
    if (last === null || !isSame(last.input, input)) {
      last = { input, built: build(input) };
    }
    return last.built;
  };
}

/** The Flow tasks of `source`: those its filter keeps and its review index, built once per source. */
const keepFlowTasks = rememberLast<FlowSource, FlowTasks>(isSameFlowInput, (source) =>
  selectFlowTasks(source.tasks, source.flow.filter, findFlowContext(source)),
);

/** What a tab is drawn of: a `source`, at `now`, or at any time already drawn while it's none. */
interface TimedInput {
  readonly source: FlowSource;
  readonly now: number | null;
}

/** What a tab was last drawn of: its `source`, the time it was drawn at, `now`, and its drawing. */
interface Drawn<O> {
  readonly source: FlowSource;
  readonly now: number;
  readonly built: O;
}

/**
 * Whether `next` draws what `last` drew: the same source, at any time given none, or while
 * `isTimed` says the drawing reads no clock, else at the same time.
 */
function isSameTimed<O>(
  last: Drawn<O>,
  next: TimedInput,
  isTimed: (source: FlowSource) => boolean,
): boolean {
  const sameTime = next.now === null || next.now === last.now || !isTimed(next.source);
  return sameTime && isSameFlowInput(last.source, next.source);
}

/**
 * `build`, remembering its last source, the time it drew at and what it built: an input
 * `isSameTimed` as the last gets what was built of it. With no time, it draws at the time last
 * drawn at, else at the epoch. A drawing of the same source at a new time that `isSameDrawing`
 * says shows what the last did, as that source shows it, keeps the last one, so its identity
 * changes only with what's seen.
 */
function rememberTimed<O>(
  isTimed: (source: FlowSource) => boolean,
  build: (source: FlowSource, now: number) => O,
  isSameDrawing: (last: O, next: O, source: FlowSource) => boolean = () => false,
): (input: TimedInput) => O {
  // One entry per cache, as `rememberLast`'s; its time stands in for a call giving none, so the
  // Landed card and `j`/`k`'s order read the drawing Flow last drew, not one at the epoch.
  let last: Drawn<O> | null = null;
  return (input) => {
    if (last === null || !isSameTimed(last, input, isTimed)) {
      last = keepSameDrawing(last, drawAt(input, last?.now ?? 0, build), isSameDrawing);
    }
    return last.built;
  };
}

/**
 * `next`, with `last`'s drawing in place of its own while both are of the same source and
 * `isSameDrawing` says they show the same as `next`'s source shows them; `next` as it is
 * otherwise.
 */
function keepSameDrawing<O>(
  last: Drawn<O> | null,
  next: Drawn<O>,
  isSameDrawing: (last: O, next: O, source: FlowSource) => boolean,
): Drawn<O> {
  const same =
    last !== null &&
    isSameFlowInput(last.source, next.source) &&
    isSameDrawing(last.built, next.built, next.source);
  return same ? { ...next, built: last.built } : next;
}

/** What `build` draws of `input`'s source at its time, or at `before` while it gives none. */
function drawAt<O>(
  input: TimedInput,
  before: number,
  build: (source: FlowSource, now: number) => O,
): Drawn<O> {
  const now = input.now ?? before;
  return { source: input.source, now, built: build(input.source, now) };
}

/** Whether `source`'s window is Live, where Orbital reads the clock. */
function isLive(source: FlowSource): boolean {
  return source.flow.window === "live";
}

/** Orbital's drawing, as `drawFlow` gives it. */
type OrbitalDrawing = FlowDrawing & { readonly tab: "orbital" };

/** Whether `before` and `after` hold the same ids, in order. */
function isSameIds(before: readonly string[], after: readonly string[]): boolean {
  return before.length === after.length && before.every((id, at) => id === after[at]);
}

/**
 * Whether two Orbital drawings of one source show the same: the same spokes, in order, each with
 * the same words, angle and fade. Of one source, the clock moves only which tasks fold, whether
 * any landed earlier, and in Live the spokes' angles and fades, so the rest is the same too.
 */
function isSameOrbital(last: OrbitalDrawing, next: OrbitalDrawing): boolean {
  return (
    isSameIds(last.orbital.items, next.orbital.items) &&
    last.orbital.spokes.every((spoke, at) => {
      const other = next.orbital.spokes[at];
      return (
        spoke.label === other?.label && spoke.angle === other.angle && spoke.fade === other.fade
      );
    })
  );
}

/**
 * Orbital's drawing of `source`, its spokes and their lens strips, built once per source and,
 * while Live, once per time, keeping the last drawing until a task crosses the window's edge.
 */
const drawOrbital = rememberTimed<OrbitalDrawing>(
  isLive,
  (source, now) => {
    const tasks = keepFlowTasks(source);
    const orbital = buildOrbital(tasks, findFlowContext(source), source.flow.window, now);
    return { tab: "orbital", orbital, strips: listOrbitalStrips(orbital, tasks.index) };
  },
  isSameOrbital,
);

/** Metro's drawing, as `drawFlow` gives it. */
type MetroDrawing = FlowDrawing & { readonly tab: "metro" };

/** Whether `source`'s Metro reads the clock: while Live, or in 3D, as its axis follows now. */
function isMetroTimed(source: FlowSource): boolean {
  return isLive(source) || source.flow.dimension === "3d";
}

/**
 * Whether two Metro drawings of one source show the same as `source` shows them: the same items,
 * in order, each line as strong, as many tasks in its history and as many left out past the
 * limit, and in 3D on an axis ending at the same step, which 2D doesn't draw. Of one source, the
 * clock moves only which tasks fold, the lines' order, their fade steps and the axis's step, and a
 * source's history only grows, so a history of the same count holds the same tasks and the rest is
 * the same.
 */
function isSameMetro(last: MetroDrawing, next: MetroDrawing, source: FlowSource): boolean {
  return (
    (source.flow.dimension === "2d" || last.metro.axisEnd === next.metro.axisEnd) &&
    isSameIds(last.metro.items, next.metro.items) &&
    last.metro.history?.tasks.length === next.metro.history?.tasks.length &&
    last.metro.leftOut === next.metro.leftOut &&
    last.metro.lines.every((line, at) => line.fade === next.metro.lines[at]?.fade)
  );
}

/**
 * Metro's map of `source`, built once per source and, while Live or in 3D, where its axis follows
 * now, once per time, keeping the last drawing while its lines, their order and fade steps, its
 * history's count, its note on the tasks left out and, in 3D, its axis's step stay the same, so a
 * tick that steps no line, folds no task and crosses no axis step it draws redraws nothing.
 */
const drawMetro = rememberTimed<MetroDrawing>(
  isMetroTimed,
  (source, now) => ({
    tab: "metro",
    metro: buildMetro(keepFlowTasks(source), findFlowContext(source), source.flow.window, now),
  }),
  isSameMetro,
);

/** Trace's drawing of `source` at `now`, in its window, built once per source and time. */
const drawTrace = rememberTimed<FlowDrawing & { readonly tab: "trace" }>(
  () => true,
  (source, now) => ({
    tab: "trace",
    trace: buildTrace(keepFlowTasks(source), findFlowContext(source), now, source.flow.window),
  }),
);

/** The tasks of `source` that the Flow view's filter keeps, in task order. */
export function listFlowTasks(source: FlowSource): readonly TaskState[] {
  return keepFlowTasks(source).kept;
}

/**
 * What Flow's drawing area draws of `source` on the shown tab at `now`, in its window: Orbital's
 * spokes and their lens strips, Metro's map of the session's tasks, or Trace's gates and
 * waterfall. Each tab's drawing is built once per source, and Trace's, Metro's while Live or in
 * 3D, or Orbital's while Live, once per time too, Orbital's and Metro's kept while a new time shows the same.
 */
export function drawFlow(source: FlowSource, now: number): FlowDrawing {
  const { tab } = source.flow;
  switch (tab) {
    case "orbital":
      return drawOrbital({ source, now });
    case "metro":
      return drawMetro({ source, now });
    case "trace":
      return drawTrace({ source, now });
  }
}

/** The tasks `history` holds; none for none. */
function listHistoryTasks(history: FlowHistory | null): readonly TitledTask[] {
  return history?.tasks ?? [];
}

/**
 * The tasks the shown tab of `source` folds into its summary of earlier work, read from its
 * drawing as `drawFlow` built it: Orbital's landed spoke's, Metro's history's, or Trace's
 * history's.
 */
function listSummarised(source: FlowSource): readonly TitledTask[] {
  switch (source.flow.tab) {
    case "orbital":
      return drawOrbital({ source, now: null }).orbital.folded;
    case "trace":
      return listHistoryTasks(drawTrace({ source, now: null }).trace.history);
    case "metro":
      return listHistoryTasks(drawMetro({ source, now: null }).metro.history);
  }
}

/**
 * The tasks the Landed card lists of `source`: those the shown tab folds into its summary of
 * earlier work, Orbital's landed spoke, or Metro's or Trace's history, while it's chosen and open in
 * Flow; none otherwise.
 */
export function listLandedCard(source: FlowSource): readonly TitledTask[] | null {
  const { flow } = source;
  if (flow.view !== "flow" || !isFoldChosen(flow) || flow.fold !== "open") {
    return null;
  }
  const folded = listSummarised(source);
  return folded.length > 0 ? folded : null;
}

/**
 * Whether Flow's `drawing` in `window` and `dimension` moves with the clock: on every tab while
 * Live, as work ages through the window; else on Metro in 3D, as its axis follows now, and on
 * Trace, while a span its waterfall draws is open. It reads no clock.
 */
export function isFlowMoving(
  drawing: FlowDrawing,
  window: FlowWindow,
  dimension: FlowDimension,
): boolean {
  return (
    window === "live" ||
    (drawing.tab === "metro" && dimension === "3d") ||
    (drawing.tab === "trace" && drawing.trace.motion === "running")
  );
}

/**
 * The ids of the items Flow's shown tab draws of `source`, in the order `j`/`k` step through
 * them: Orbital's spokes, Metro's lines, or Trace's waterfall, read from the tab's drawing of
 * `source` as `drawFlow` last drew it, at the time it drew at.
 */
export function orderFlow(source: FlowSource): readonly string[] {
  switch (source.flow.tab) {
    case "orbital":
      return drawOrbital({ source, now: null }).orbital.items;
    case "metro":
      return drawMetro({ source, now: null }).metro.items;
    case "trace":
      return drawTrace({ source, now: null }).trace.items;
  }
}
