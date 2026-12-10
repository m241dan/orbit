/**
 * What the Flow view draws of the app's state, and its single-entry caches: each tab's drawing,
 * the tasks Flow's filter keeps, the Landed card and the order `j`/`k` step through, each built
 * once per equal source. The caches are this module's only mutable state, kept out of `app.ts`,
 * whose `reduce` stays a pure function of its state and event.
 */

import type { TaskState } from "../protocol";
import type { AgentRow } from "../view/agents";
import { type FlowContext, type FlowTasks, selectFlowTasks } from "../view/flow/filters";
import { buildMetro, type Metro } from "../view/flow/metro";
import { buildOrbital, type OrbitalTask } from "../view/flow/orbital";
import { listOrbitalStrips } from "../view/flow/orbital3d";
import { buildTrace, type Trace } from "../view/flow/trace";
import type { AppState } from "./app";
import { type FlowDrawing, isFoldChosen } from "./flow";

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

/**
 * Whether Flow builds the same of `before` as of `after`: the same tasks under the same filter,
 * with the same work waiting to merge, holds, held requests and agents on the same tasks.
 */
function isSameFlowInput(before: FlowSource, after: FlowSource): boolean {
  return (
    before.tasks === after.tasks &&
    before.flow.filter === after.flow.filter &&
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

/** Orbital's drawing of `source`, its spokes and their lens strips, built once per source. */
const drawOrbital = rememberLast<FlowSource, FlowDrawing & { readonly tab: "orbital" }>(
  isSameFlowInput,
  (source) => {
    const tasks = keepFlowTasks(source);
    const orbital = buildOrbital(tasks, findFlowContext(source));
    return { tab: "orbital", orbital, strips: listOrbitalStrips(orbital, tasks.index) };
  },
);

/** Metro's map of `source`, built once per source. */
const drawMetro = rememberLast<FlowSource, Metro>(isSameFlowInput, (source) =>
  buildMetro(keepFlowTasks(source), findFlowContext(source)),
);

/** What Trace is drawn of: a `source`, at `now`, or at any time already drawn while it's none. */
interface TraceInput {
  readonly source: FlowSource;
  readonly now: number | null;
}

/**
 * Trace's drawing of `source` at `now`, built once per source and time; with no time, the one
 * last drawn of `source`, whose items and motion read no clock, else one drawn at the epoch.
 */
const drawTrace = rememberLast<TraceInput, Trace>(
  (last, next) =>
    isSameFlowInput(last.source, next.source) && (next.now === null || next.now === last.now),
  ({ source, now }) => buildTrace(keepFlowTasks(source), findFlowContext(source), now ?? 0),
);

/** The tasks of `source` that the Flow view's filter keeps, in task order. */
export function listFlowTasks(source: FlowSource): readonly TaskState[] {
  return keepFlowTasks(source).kept;
}

/**
 * What Flow's drawing area draws of `source` on the shown tab at `now`: Orbital's spokes and
 * their lens strips, Metro's map of the session's tasks, or Trace's gates and waterfall. Each
 * tab's drawing is built once per source, and Trace's once per time too.
 */
export function drawFlow(source: FlowSource, now: number): FlowDrawing {
  const { tab } = source.flow;
  switch (tab) {
    case "orbital":
      return drawOrbital(source);
    case "metro":
      return { tab, metro: drawMetro(source) };
    case "trace":
      return { tab, trace: drawTrace({ source, now }) };
  }
}

/**
 * The tasks the Landed card lists of `source`: those folded into Orbital's landed spoke, while
 * it's chosen and open in Flow; none otherwise. It reads Orbital's drawing of `source`, as
 * `drawFlow` built it.
 */
export function listLandedCard(source: FlowSource): readonly OrbitalTask[] | null {
  const { flow } = source;
  if (flow.view !== "flow" || !isFoldChosen(flow) || flow.fold !== "open") {
    return null;
  }
  const { folded } = drawOrbital(source).orbital;
  return folded.length > 0 ? folded : null;
}

/**
 * Whether Flow's `drawing` moves with the clock: on Trace, while a span its waterfall draws is
 * open; it reads no clock.
 */
export function isFlowMoving(drawing: FlowDrawing): boolean {
  return drawing.tab === "trace" && drawing.trace.motion === "running";
}

/**
 * The ids of the items Flow's shown tab draws of `source`, in the order `j`/`k` step through
 * them: Orbital's spokes, Metro's lines, or Trace's waterfall, read from the tab's drawing of
 * `source`, as `drawFlow` built it; Trace's order reads no clock.
 */
export function orderFlow(source: FlowSource): readonly string[] {
  switch (source.flow.tab) {
    case "orbital":
      return drawOrbital(source).orbital.items;
    case "metro":
      return drawMetro(source).items;
    case "trace":
      return drawTrace({ source, now: null }).items;
  }
}
