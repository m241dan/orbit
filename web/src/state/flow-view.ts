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

export type FlowAgent = Pick<AgentRow, "agentId" | "taskId">;

export type FlowSource = Pick<AppState, "flow" | "waitingToMerge" | "mergeHolds" | "held"> & {
  readonly tasks: readonly TaskState[];
  readonly agents: readonly FlowAgent[];
};

export function readFlowSource(state: AppState): FlowSource {
  return { ...state, tasks: state.conversation.tasks, agents: state.agentsPane.rows };
}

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

function isSameFlowShown(before: Flow, after: Flow): boolean {
  return before.filter === after.filter && before.window === after.window;
}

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

function rememberLast<I, O>(
  isSame: (last: I, next: I) => boolean,
  build: (input: I) => O,
): (input: I) => O {
  let last: { readonly input: I; readonly built: O } | null = null;
  return (input) => {
    if (last === null || !isSame(last.input, input)) {
      last = { input, built: build(input) };
    }
    return last.built;
  };
}

const keepFlowTasks = rememberLast<FlowSource, FlowTasks>(isSameFlowInput, (source) =>
  selectFlowTasks(source.tasks, source.flow.filter, findFlowContext(source)),
);

interface TimedInput {
  readonly source: FlowSource;
  readonly now: number | null;
}

interface Drawn<O> {
  readonly source: FlowSource;
  readonly now: number;
  readonly built: O;
}

function isSameTimed<O>(
  last: Drawn<O>,
  next: TimedInput,
  isTimed: (source: FlowSource) => boolean,
): boolean {
  const sameTime = next.now === null || next.now === last.now || !isTimed(next.source);
  return sameTime && isSameFlowInput(last.source, next.source);
}

function rememberTimed<O>(
  isTimed: (source: FlowSource) => boolean,
  build: (source: FlowSource, now: number) => O,
  isSameDrawing: (last: O, next: O, source: FlowSource) => boolean = () => false,
): (input: TimedInput) => O {
  let last: Drawn<O> | null = null;
  return (input) => {
    if (last === null || !isSameTimed(last, input, isTimed)) {
      last = keepSameDrawing(last, drawAt(input, last?.now ?? 0, build), isSameDrawing);
    }
    return last.built;
  };
}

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

function drawAt<O>(
  input: TimedInput,
  before: number,
  build: (source: FlowSource, now: number) => O,
): Drawn<O> {
  const now = input.now ?? before;
  return { source: input.source, now, built: build(input.source, now) };
}

function isLive(source: FlowSource): boolean {
  return source.flow.window === "live";
}

type OrbitalDrawing = FlowDrawing & { readonly tab: "orbital" };

function isSameIds(before: readonly string[], after: readonly string[]): boolean {
  return before.length === after.length && before.every((id, at) => id === after[at]);
}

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

const drawOrbital = rememberTimed<OrbitalDrawing>(
  isLive,
  (source, now) => {
    const tasks = keepFlowTasks(source);
    const orbital = buildOrbital(tasks, findFlowContext(source), source.flow.window, now);
    return { tab: "orbital", orbital, strips: listOrbitalStrips(orbital, tasks.index) };
  },
  isSameOrbital,
);

type MetroDrawing = FlowDrawing & { readonly tab: "metro" };

function isMetroTimed(source: FlowSource): boolean {
  return isLive(source) || source.flow.dimension === "3d";
}

function isSameMetro(last: MetroDrawing, next: MetroDrawing, source: FlowSource): boolean {
  return (
    (source.flow.dimension === "2d" || last.metro.axisEnd === next.metro.axisEnd) &&
    isSameIds(last.metro.items, next.metro.items) &&
    last.metro.history?.tasks.length === next.metro.history?.tasks.length &&
    last.metro.leftOut === next.metro.leftOut &&
    last.metro.lines.every((line, at) => line.fade === next.metro.lines[at]?.fade)
  );
}

const drawMetro = rememberTimed<MetroDrawing>(
  isMetroTimed,
  (source, now) => ({
    tab: "metro",
    metro: buildMetro(keepFlowTasks(source), findFlowContext(source), source.flow.window, now),
  }),
  isSameMetro,
);

const drawTrace = rememberTimed<FlowDrawing & { readonly tab: "trace" }>(
  () => true,
  (source, now) => ({
    tab: "trace",
    trace: buildTrace(keepFlowTasks(source), findFlowContext(source), now, source.flow.window),
  }),
);

export function listFlowTasks(source: FlowSource): readonly TaskState[] {
  return keepFlowTasks(source).kept;
}

/**
 * Cached per source, and per time while the tab reads the clock; a new time that shows the same
 * keeps the last drawing, so its identity changes only with what's seen.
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

function listHistoryTasks(history: FlowHistory | null): readonly TitledTask[] {
  return history?.tasks ?? [];
}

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

export function listLandedCard(source: FlowSource): readonly TitledTask[] | null {
  const { flow } = source;
  if (flow.view !== "flow" || !isFoldChosen(flow) || flow.fold !== "open") {
    return null;
  }
  const folded = listSummarised(source);
  return folded.length > 0 ? folded : null;
}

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
