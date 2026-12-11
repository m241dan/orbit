/** The Flow view in the app's state: switching to it and back, its selection shared with the task list. */

import type { TaskState } from "../protocol";
import { findMark } from "../view/browsing";
import { type FlowTab, selectFlowTasks } from "../view/flow/filters";
import { buildMetro } from "../view/flow/metro";
import { layoutMetro3d } from "../view/flow/metro3d";
import { buildOrbital, LANDED_SPOKE } from "../view/flow/orbital";
import { buildTrace } from "../view/flow/trace";
import { findAxisEnd, METRO_AXIS_STEP } from "../view/flow/window";
import {
  type AppEvent,
  type AppState,
  findFlowItem,
  findFlowSelection,
  findMarkedTaskRow,
  INITIAL_STATE,
  isConversationOpen,
  reduce,
  WEBGL_LOST,
} from "./app";
import type { FlowDimension, FlowDrawing } from "./flow";
import {
  drawFlow,
  type FlowSource,
  findFlowContext,
  isFlowMoving,
  isSameFlowAgents,
  listFlowTasks,
  listLandedCard,
  readFlowSource,
} from "./flow-view";

const TASKS: TaskState[] = [
  { id: "7", status: "completed", task: { prompt: "Add a flag" } },
  { id: "8", status: "running", task: { prompt: "Fix the parser" } },
  {
    id: "9",
    status: "running",
    queued_as: "review",
    reviewed: ["7"],
    task: { prompt: "Review #7", role: "bugs-reviewer" },
  },
];

/** The event of `payload` of s1 on w1. */
function received(payload: object): AppEvent {
  return {
    kind: "received",
    envelope: { seq: 1, workspace: "w1", session: "s1", payload },
    at: 0,
  } as AppEvent;
}

/** `state` once each of `events` happened. */
function after(state: AppState, ...events: AppEvent[]): AppState {
  return events.reduce<AppState>(reduce, state);
}

/** The Snapshot of s1 with `extra` fields. */
function snapshot(extra: object = {}): AppEvent {
  return received({ type: "snapshot", session: { id: "s1", name: "s1" }, tasks: TASKS, ...extra });
}

/** The app viewing s1 on w1, its Snapshot with `extra` fields, welcomed and connected. */
function viewing(extra: object = {}): AppState {
  return after(
    { ...INITIAL_STATE, serverVersion: "1.0", link: { kind: "connected", url: "wss://cp/" } },
    { kind: "attachSent", attach: { type: "attach", workspace: "w1", session: "s1" } },
    snapshot(extra),
  );
}

const FLOW: AppEvent = { kind: "centreShown", view: "flow" };

/** Flow in Session, where Metro, the first tab, runs its lines in task order. */
const IN_TASK_ORDER: AppEvent = { kind: "flowWindowChosen", window: "session" };
const CONVERSATION: AppEvent = { kind: "centreShown", view: "conversation" };

test("showing Flow selects it in the conversation's place, and the conversation no longer shows", () => {
  const state = after(viewing(), FLOW);

  expect(state.flow.view).toBe("flow");
  expect(state.selected).toBe("flow");
  expect(isConversationOpen(state)).toBe(false);
});

test("showing the view already shown changes nothing", () => {
  const state = viewing();

  expect(reduce(state, CONVERSATION)).toBe(state);
});

test("showing Flow closes the detail pane and keeps a sidebar window selected", () => {
  const open = after(viewing(), { kind: "windowSelected", window: "tasks" }, FLOW);
  const detail = after(
    { ...viewing(), detail: { kind: "open", focus: "active", note: null }, selected: "detail" },
    FLOW,
  );

  expect(open.selected).toBe("tasks");
  expect(detail.detail.kind).toBe("closed");
  expect(detail.selected).toBe("flow");
});

test("entering Flow takes the task list's highlight as its selection, not the new task row", () => {
  const highlighted = after(viewing(), { kind: "taskClicked", id: "8" }, FLOW);
  const newRow = after(viewing(), { kind: "taskClicked", id: "+" }, FLOW);

  expect(findFlowSelection(highlighted)).toBe("8");
  expect(findFlowSelection(newRow)).toBeNull();
});

test("a held request's card shown alone is asked about in the modal too once Flow shows", () => {
  const call = {
    type: "tool_call_held",
    call: 1,
    agent_id: "a1",
    role: "coder",
    server: "github",
    tool: "github__create_issue",
    arguments: {},
  };
  const placed = after(viewing(), received(call), {
    kind: "heldPlaced",
    key: "tool_call 1",
    ratio: 1,
  });

  expect(placed.heldPlace?.show).toBe("card");
  expect(after(placed, FLOW).heldPlace?.show).toBe("card and modal");
  expect(after(viewing(), FLOW).heldPlace).toBeNull();
});

test("a request arriving while Flow shows is asked about in the modal at once", () => {
  const call = { ...{ type: "tool_call_held", call: 2, agent_id: "a1", role: "coder" } };
  const state = after(
    viewing(),
    FLOW,
    received({ ...call, server: "s", tool: "t", arguments: {} }),
  );

  expect(state.heldPlace?.show).toBe("card and modal");
});

test("j selects the first task, highlighting its row on Work, and k stays on it", () => {
  const state = after(viewing(), FLOW, IN_TASK_ORDER, { kind: "flowMoved", by: 1 });
  const back = after(state, { kind: "flowMoved", by: -1 });

  expect(findFlowSelection(state)).toBe("7");
  expect(state.taskList.highlighted).toBe("7");
  expect(state.panelView).toBe("work");
  expect(findFlowSelection(back)).toBe("7");
});

test("selecting a review task switches the panel to Reviews, highlighting its row", () => {
  const state = after(viewing(), FLOW, { kind: "flowSelected", id: "9" });

  expect(state.panelView).toBe("reviews");
  expect(state.taskList.highlighted).toBe("9");
});

test("selecting a task the session hasn't changes nothing", () => {
  const state = after(viewing(), FLOW);

  expect(reduce(state, { kind: "flowSelected", id: "99" })).toBe(state);
});

test("stepping through a filter that keeps nothing changes nothing", () => {
  const state = after(viewing(), FLOW, { kind: "flowFiltered", filter: "attention" });

  expect(state.flow.filter).toBe("attention");
  expect(reduce(state, { kind: "flowMoved", by: 1 })).toBe(state);
});

test("with WebGL, the dimension chosen is kept, and lost WebGL draws 2D with a warning", () => {
  const start = viewing();
  const able: AppState = { ...start, flow: { ...start.flow, webgl: "available" } };
  const in3d = after(able, FLOW, { kind: "flowDimensionChosen", dimension: "3d" });
  const lost = after(in3d, { kind: "flowWebglLost" });

  expect(in3d.flow.dimension).toBe("3d");
  expect(lost.flow.dimension).toBe("2d");
  expect(lost.toasts.shown.at(-1)).toMatchObject({ message: WEBGL_LOST, severity: "warning" });
});

test("reconnecting keeps Flow's dimension, WebGL and window, starting the rest anew", () => {
  const start = viewing();
  const kept = { dimension: "3d", webgl: "available", window: "session" } as const;
  const in3d: AppState = { ...start, flow: { ...start.flow, ...kept } };

  const again = reduce(in3d, { kind: "reconnected" });

  expect(again.flow).toEqual({ ...INITIAL_STATE.flow, ...kept });
});

test("without WebGL, choosing 3D changes nothing", () => {
  const state = after(viewing(), FLOW);

  expect(reduce(state, { kind: "flowDimensionChosen", dimension: "3d" })).toBe(state);
});

test("the tab picked is kept", () => {
  expect(after(viewing(), FLOW, { kind: "flowTabShown", tab: "trace" }).flow.tab).toBe("trace");
});

test("enter shows the hidden panel on the selected task's tab, holding the list on its row", () => {
  const state = after(
    viewing(),
    FLOW,
    { kind: "flowSelected", id: "8" },
    { kind: "sidebarToggled" },
    { kind: "panelViewShown", view: "checks" },
    { kind: "flowEntered" },
  );

  expect(state.sidebar).toBe("shown");
  expect(state.panelView).toBe("work");
  expect(state.taskList).toMatchObject({ highlighted: "8", following: "held" });
});

test("enter with nothing selected changes nothing", () => {
  const state = after(viewing(), FLOW);

  expect(reduce(state, { kind: "flowEntered" })).toBe(state);
});

test("hiding the sidebar or its tab's window selects Flow in place of a sidebar window", () => {
  const selected = after(viewing(), FLOW, { kind: "windowSelected", window: "agents" });

  expect(after(selected, { kind: "sidebarToggled" }).selected).toBe("flow");
  expect(after(selected, { kind: "panelViewShown", view: "reviews" }).selected).toBe("flow");
});

test("Flow can't be selected while the conversation shows", () => {
  const state = viewing();

  expect(reduce(state, { kind: "windowSelected", window: "flow" })).toBe(state);
});

test("a Snapshot keeps the Flow view and its selection, dropping a task that's gone", () => {
  const selected = after(viewing(), FLOW, { kind: "flowSelected", id: "8" });
  const kept = after(selected, snapshot());
  const dropped = after(selected, snapshot({ tasks: [TASKS[0]] }));

  expect(kept.flow).toEqual(selected.flow);
  expect(findFlowSelection(kept)).toBe("8");
  expect(dropped.flow).toEqual(selected.flow);
  expect(findFlowSelection(dropped)).toBeNull();
});

test("the task list's highlight moved while Flow shows is Flow's selection, j stepping from it", () => {
  const moved = after(
    viewing(),
    FLOW,
    IN_TASK_ORDER,
    { kind: "flowSelected", id: "8" },
    { kind: "windowSelected", window: "tasks" },
    { kind: "taskListEntered" },
    { kind: "taskMoved", by: -1 },
    { kind: "windowSelected", window: "flow" },
  );
  const stepped = after(moved, { kind: "flowMoved", by: 1 });

  expect(moved.taskList.highlighted).toBe("7");
  expect(findFlowSelection(moved)).toBe("7");
  expect(findFlowSelection(stepped)).toBe("8");
});

test("the active task list marks its highlight, the new task row included", () => {
  const state = after(viewing(), FLOW, { kind: "taskClicked", id: "+" });

  expect(findMarkedTaskRow(state)).toBe("+");
});

test("while Flow shows and the list isn't active, the list marks Flow's selection alone", () => {
  const selected = after(viewing(), FLOW, { kind: "flowSelected", id: "8" });
  const newRow = after(
    viewing(),
    FLOW,
    { kind: "taskClicked", id: "+" },
    { kind: "windowSelected", window: "flow" },
  );

  expect(findMarkedTaskRow(selected)).toBe("8");
  expect(findMarkedTaskRow(newRow)).toBeNull();
});

test("with the list left and the conversation shown, the list marks no row", () => {
  const state = after(viewing(), FLOW, { kind: "flowSelected", id: "8" }, CONVERSATION);

  expect(findMarkedTaskRow(state)).toBeNull();
});

test("back in the conversation, Flow's selected task's header is marked in the tab shown", () => {
  const started = after(viewing(), received({ type: "task_started", task_id: "8" }));
  const header = started.conversation.entries.findLast((entry) => entry.task === "8");
  const state = after(started, FLOW, { kind: "flowSelected", id: "8" }, CONVERSATION);

  expect(state.selected).toBe("conversation");
  expect(findMark(state.browsing, null)).toBe(header?.id);
});

test("back in the conversation with no header or nothing selected, nothing is marked", () => {
  const headless = after(viewing(), FLOW, { kind: "flowSelected", id: "8" }, CONVERSATION);
  const unselected = after(viewing(), FLOW, CONVERSATION);

  expect(findMark(headless.browsing, null)).toBeNull();
  expect(findMark(unselected.browsing, null)).toBeNull();
  expect(
    after(viewing(), FLOW, { kind: "windowSelected", window: "tasks" }, CONVERSATION).selected,
  ).toBe("tasks");
});

test("Needs attention reads the held agents' tasks from the agents running", () => {
  const call = {
    type: "tool_call_held",
    call: 1,
    agent_id: "a8",
    role: "coder",
    server: "github",
    tool: "github__create_issue",
    arguments: {},
  };
  const consultation = {
    type: "approval_requested",
    consultation: 1,
    asker: "planner",
    consultant: "researcher",
    asked: 1,
    title: "Look",
  };
  const state = after(
    viewing({ agents: [{ agent_id: "a8", role: "coder", task_id: "8" }] }),
    received(call),
    received(consultation),
    { kind: "flowFiltered", filter: "attention" },
  );

  expect(findFlowContext(readFlowSource(state))).toMatchObject({ heldAgents: ["a8"] });
  expect(listFlowTasks(readFlowSource(state)).map((task) => task.id)).toEqual(["8"]);
});

/** The ids of the tasks Flow lists in `state`. */
function listFlowIds(state: AppState): string[] {
  return listFlowTasks(readFlowSource(state)).map((task) => task.id);
}

const HOLD = { set: "stress", commit: "abc1234", reason: "Stress tests failed" };

/** The app with a8 on task 8, Needs attention on, its Flow read once so its build is cached. */
function openAttention(extra: object = {}): AppState {
  const state = after(
    viewing({ agents: [{ agent_id: "a8", role: "coder", task_id: "8" }], ...extra }),
    { kind: "flowFiltered", filter: "attention" },
  );
  listFlowIds(state);
  return state;
}

test("Needs attention rebuilds when a call is held, though the tasks stay the same", () => {
  const state = openAttention();
  const held = after(
    state,
    received({
      type: "tool_call_held",
      call: 1,
      agent_id: "a8",
      role: "coder",
      server: "github",
      tool: "github__create_issue",
      arguments: {},
    }),
  );

  expect(held.conversation.tasks).toBe(state.conversation.tasks);
  expect(listFlowIds(state)).toEqual([]);
  expect(listFlowIds(held)).toEqual(["8"]);
});

test("Needs attention rebuilds when merges are held, though the tasks stay the same", () => {
  const state = openAttention({ waiting_to_merge: ["7"] });
  const held: AppState = { ...state, mergeHolds: [HOLD] };

  expect(listFlowIds(state)).toEqual([]);
  expect(listFlowIds(held)).toEqual(["7"]);
});

test("Needs attention rebuilds when the work waiting to merge changes, though the tasks stay the same", () => {
  const state = openAttention({ waiting_to_merge: ["7"], merge_holds: [HOLD] });
  const merged: AppState = { ...state, waitingToMerge: [] };

  expect(listFlowIds(state)).toEqual(["7"]);
  expect(listFlowIds(merged)).toEqual([]);
});

test("agents are the same for Flow while each names the same task, in the same order", () => {
  const a8 = { agentId: "a8", taskId: "8" };
  const a9 = { agentId: "a9", taskId: "9" };

  expect(isSameFlowAgents([a8, a9], [{ ...a8 }, { ...a9 }])).toBe(true);
  expect(isSameFlowAgents([a8, a9], [a9, a8])).toBe(false);
  expect(isSameFlowAgents([a8], [{ agentId: "a8", taskId: "9" }])).toBe(false);
  expect(isSameFlowAgents([a8], [a8, a9])).toBe(false);
});

/** Sixteen tasks, the first ten landed, the rest running. */
const CROWDED: TaskState[] = Array.from({ length: 16 }, (_, at) => ({
  id: String(at + 1),
  status: at < 10 ? "completed" : "running",
  task: { prompt: `Task ${at + 1}` },
}));

/** The app on Orbital over `CROWDED`, its landed spoke at the top, after `events`. */
function openCrowded(...events: AppEvent[]): AppState {
  return after(
    viewing({ tasks: CROWDED }),
    FLOW,
    { kind: "flowTabShown", tab: "orbital" },
    ...events,
  );
}

/** The ids of the tasks the Landed card lists in `state`, or none while it's closed. */
function listCard(state: AppState): string[] | null {
  const card = listLandedCard(readFlowSource(state));
  return card === null ? null : card.map((task) => task.id);
}

const LANDED: AppEvent = { kind: "flowSelected", id: "landed" };

test("the Landed card lists the folded tasks Orbital builds of the session, as Flow draws them", () => {
  const source = readFlowSource(openCrowded(LANDED));
  const context = findFlowContext(source);
  const { folded } = buildOrbital(selectFlowTasks(source.tasks, "all", context), context);
  const drawing = drawFlow(source, 0);

  expect(listLandedCard(source)).toEqual(folded);
  expect(drawing.tab === "orbital" ? drawing.orbital.folded : null).toEqual(folded);
});

/** `CROWDED` with times, each task starting a minute after the one before, the landed ended. */
const TIMED_CROWDED: TaskState[] = CROWDED.map((task, at) => ({
  ...task,
  started_at: new Date(Date.UTC(2026, 11, 9, 10, at)).toISOString(),
  ...(task.status === "completed"
    ? { ended_at: new Date(Date.UTC(2026, 11, 9, 10, at, 30)).toISOString() }
    : {}),
}));

/** The ids of the items each builder draws of `TIMED_CROWDED` on `tab`, filtering nothing. */
function buildItems(tab: FlowTab, state: AppState): readonly string[] {
  const context = findFlowContext(readFlowSource(state));
  const tasks = selectFlowTasks(TIMED_CROWDED, "all", context);
  const items = {
    orbital: () => buildOrbital(tasks, context, state.flow.window).items,
    metro: () => buildMetro(tasks, context, state.flow.window).items,
    trace: () => buildTrace(tasks, context, 0).items,
  };
  return items[tab]();
}

/** The items `j` selects in turn from the start of `state`'s shown tab, `count` of them. */
function stepItems(state: AppState, count: number): (string | null)[] {
  const steps = Array.from({ length: count }).reduce<AppState[]>(
    (states) => [...states, after(states.at(-1) ?? state, { kind: "flowMoved", by: 1 })],
    [],
  );
  return steps.map(findFlowItem);
}

test.each<FlowTab>(["orbital", "metro", "trace"])(
  "j steps through %s's items in the order its builder draws them",
  (tab) => {
    const state = after(viewing({ tasks: TIMED_CROWDED }), FLOW, { kind: "flowTabShown", tab });
    const items = buildItems(tab, state);

    expect(items.length).toBeGreaterThan(1);
    expect(stepItems(state, items.length)).toEqual(items);
  },
);

test("j onto Orbital's landed spoke selects it, the list marking no row, the card closed", () => {
  const state = openCrowded({ kind: "flowMoved", by: 1 });

  expect(findFlowItem(state)).toBe("landed");
  expect(findMarkedTaskRow(state)).toBeNull();
  expect(listCard(state)).toBeNull();
  expect(findFlowItem(after(state, { kind: "flowMoved", by: 1 }))).toBe("11");
});

test("enter on the landed spoke shows the hidden panel with the Landed card", () => {
  const state = openCrowded(
    { kind: "flowMoved", by: 1 },
    { kind: "sidebarToggled" },
    {
      kind: "flowEntered",
    },
  );

  expect(state.sidebar).toBe("shown");
  expect(listCard(state)).toEqual(["1", "2", "3", "4", "5", "6", "7", "8", "9", "10"]);
});

test("a click on the landed spoke opens its card, and selecting a task closes it", () => {
  const opened = openCrowded(LANDED);
  const closed = after(opened, { kind: "flowSelected", id: "4" });

  expect(listCard(opened)).toHaveLength(10);
  expect(listCard(closed)).toBeNull();
  expect(findFlowSelection(closed)).toBe("4");
});

test("the task list's highlight moving closes the Landed card", () => {
  const state = openCrowded(
    { kind: "flowSelected", id: "12" },
    LANDED,
    { kind: "windowSelected", window: "tasks" },
    { kind: "taskListEntered" },
    { kind: "taskMoved", by: -1 },
  );

  expect(listCard(state)).toBeNull();
});

test("with the panel hidden, a click on the landed spoke shows it with the Landed card", () => {
  const state = openCrowded({ kind: "sidebarToggled" }, LANDED);

  expect(state.sidebar).toBe("shown");
  expect(listCard(state)).toHaveLength(10);
});

test("the task list's highlight moving away and back leaves the Landed card closed", () => {
  const opened = openCrowded(
    { kind: "windowSelected", window: "tasks" },
    { kind: "taskListEntered" },
    { kind: "taskMoved", by: 1 },
    LANDED,
  );
  const state = after(
    opened,
    { kind: "taskMoved", by: 1 },
    { kind: "taskMoved", by: -1 },
    { kind: "taskListEscaped" },
  );

  expect(opened.taskList.highlighted).toBe("12");
  expect(listCard(opened)).toHaveLength(10);
  expect(state.taskList.highlighted).toBe("12");
  expect(listCard(state)).toBeNull();
  expect(findFlowItem(state)).toBe("12");
  expect(findMarkedTaskRow(state)).toBe("12");
});

test("a click on another row and back leaves the Landed card closed", () => {
  const state = openCrowded(
    { kind: "flowSelected", id: "12" },
    LANDED,
    { kind: "taskClicked", id: "13" },
    { kind: "taskClicked", id: "12" },
  );

  expect(listCard(state)).toBeNull();
  expect(findFlowItem(state)).toBe("12");
});

test("changing the filter away and back leaves the Landed card closed", () => {
  const state = openCrowded(
    LANDED,
    { kind: "flowFiltered", filter: "review" },
    { kind: "flowFiltered", filter: "all" },
  );

  expect(listCard(state)).toBeNull();
  expect(findFlowItem(state)).not.toBe("landed");
});

test("another tab, or the conversation, shows no Landed card", () => {
  expect(listCard(openCrowded(LANDED, { kind: "flowTabShown", tab: "metro" }))).toBeNull();
  expect(listCard(openCrowded(LANDED, { kind: "flowTabShown", tab: "orbital" }))).toBeNull();
  expect(listCard(openCrowded(LANDED, CONVERSATION))).toBeNull();
});

test("another filter closes the Landed card", () => {
  expect(listCard(openCrowded(LANDED, { kind: "flowFiltered", filter: "work" }))).toBeNull();
});

test("a Snapshot leaving too few tasks to fold shows no Landed card", () => {
  const state = openCrowded(LANDED, snapshot({ tasks: CROWDED.slice(0, 15) }));

  expect(state.flow.fold).toBe("open");
  expect(listCard(state)).toBeNull();
});

/** Ten hours past the epoch: a time no other test's tasks end before, by 40 minutes or more. */
const NOW = 10 * 3_600_000;

/** Three tasks landed 40 minutes before `NOW`, one 10 minutes before, and one running. */
const AGED: TaskState[] = [
  ...["1", "2", "3"].map((id) => ({
    id,
    status: "completed" as const,
    task: { prompt: `Task ${id}` },
    ended_at: new Date(NOW - 40 * 60_000).toISOString(),
  })),
  {
    id: "4",
    status: "completed",
    task: { prompt: "Task 4" },
    ended_at: new Date(NOW - 10 * 60_000).toISOString(),
  },
  {
    id: "5",
    status: "running",
    task: { prompt: "Task 5" },
    started_at: new Date(NOW - 5 * 60_000).toISOString(),
  },
];

const SESSION: AppEvent = { kind: "flowWindowChosen", window: "session" };

/** The app on `tab` over `AGED`, after `events`. */
function showAged(tab: FlowTab, ...events: AppEvent[]): AppState {
  return after(viewing({ tasks: AGED }), FLOW, { kind: "flowTabShown", tab }, ...events);
}

test("Flow starts Live, and choosing Session shows Session", () => {
  expect(INITIAL_STATE.flow.window).toBe("live");
  expect(showAged("orbital", SESSION).flow.window).toBe("session");
});

/** `source` with Flow shown in 3D. */
function showIn3d(source: FlowSource): FlowSource {
  return { ...source, flow: { ...source.flow, dimension: "3d" } };
}

test.each<[FlowTab, FlowDimension]>([
  ["orbital", "2d"],
  ["metro", "2d"],
  ["metro", "3d"],
  ["trace", "2d"],
])("while Live, %s in %s moves with the clock", (tab, dimension) => {
  const state = showAged(tab);

  expect(isFlowMoving(drawFlow(readFlowSource(state), NOW), "live", dimension)).toBe(true);
});

test.each<[FlowTab, FlowDimension, boolean]>([
  ["orbital", "2d", false],
  ["metro", "2d", false],
  ["metro", "3d", true],
  ["trace", "2d", true],
])("while Session, %s in %s moves with the clock: %s", (tab, dimension, moving) => {
  const state = showAged(tab, SESSION);

  expect(isFlowMoving(drawFlow(readFlowSource(state), NOW), "session", dimension)).toBe(moving);
});

/** The words on the landed spoke of `drawing`, if it's Orbital's and has one. */
function readLandedLabel(drawing: FlowDrawing): string | undefined {
  return drawing.tab === "orbital"
    ? drawing.orbital.spokes.find((spoke) => spoke.id === LANDED_SPOKE)?.label
    : undefined;
}

test("in Live, Orbital's landed spoke says `3 landed earlier`, its card listing those three", () => {
  const shown = showAged("orbital");
  const drawing = drawFlow(readFlowSource(shown), NOW);
  const opened = after(shown, LANDED);

  expect(readLandedLabel(drawing)).toBe("3 landed earlier");
  expect(listCard(opened)).toEqual(["1", "2", "3"]);
});

test("in Session, the same tasks are spokes as before, with no landed spoke", () => {
  const source = readFlowSource(showAged("orbital", SESSION));
  const drawing = drawFlow(source, NOW);

  expect(drawing.tab === "orbital" ? drawing.orbital.items : null).toEqual([
    "1",
    "2",
    "3",
    "4",
    "5",
  ]);
});

test("Live keeps Orbital's drawing while no spoke moves or fades and no task crosses the window's edge; Session whatever the time", () => {
  const still = [
    ...AGED.slice(0, 3),
    { id: "5", status: "running" as const, task: { prompt: "Q" } },
  ];
  const live = readFlowSource(
    after(viewing({ tasks: still }), FLOW, { kind: "flowTabShown", tab: "orbital" }),
  );
  const session = readFlowSource(showAged("orbital", SESSION));

  expect(drawFlow(live, NOW)).toBe(drawFlow(live, NOW + 5_000));
  expect(drawFlow(session, NOW)).toBe(drawFlow(session, NOW + 5_000));
});

test("Live redraws Orbital as a started spoke turns round the dial with the clock", () => {
  const live = readFlowSource(showAged("orbital"));
  const before = drawFlow(live, NOW);
  const later = drawFlow(live, NOW + 5_000);

  expect(later).not.toBe(before);
  expect(later.tab === "orbital" ? later.orbital.items : null).toEqual(
    before.tab === "orbital" ? before.orbital.items : null,
  );
});

test("Live redraws Orbital once a landed task crosses the window's edge, folding it", () => {
  const live = readFlowSource(showAged("orbital"));
  const before = drawFlow(live, NOW);
  const crossed = drawFlow(live, NOW + 25 * 60_000);

  expect(crossed).not.toBe(before);
  expect(readLandedLabel(crossed)).toBe("4 landed earlier");
  expect(crossed.tab === "orbital" ? crossed.orbital.folded.map((task) => task.id) : null).toEqual([
    "1",
    "2",
    "3",
    "4",
  ]);
});

test("Live redraws Orbital when the landed spoke's words change though the same tasks fold", () => {
  const capped: TaskState[] = Array.from({ length: 17 }, (_, at) => ({
    id: `${at + 1}`,
    status: "completed",
    task: { prompt: `Task ${at + 1}` },
    ended_at: new Date(NOW - (at === 0 ? 29 : 1) * 60_000).toISOString(),
  }));
  const shown = after(viewing({ tasks: capped }), FLOW, { kind: "flowTabShown", tab: "orbital" });
  const live = readFlowSource(shown);
  const before = drawFlow(live, NOW);
  const crossed = drawFlow(live, NOW + 2 * 60_000);

  expect(before.tab === "orbital" ? before.orbital.spokes[0]?.label : null).toBe("17 landed");
  expect(crossed.tab === "orbital" ? crossed.orbital.spokes[0]?.label : null).toBe(
    "17 landed earlier",
  );
});

test("Live keeps Metro's drawing while no line fades or folds and its axis stays on one step", () => {
  const steady = AGED.filter((task) => task.id !== "4");
  const shown = after(viewing({ tasks: steady }), FLOW, { kind: "flowTabShown", tab: "metro" });
  const live = readFlowSource(shown);

  expect(drawFlow(live, NOW)).toBe(drawFlow(live, NOW + 5_000));
});

/** The time the last tick of `drawing`'s tunnel stands at along the trunk, if it's Metro's. */
function readLastTick(drawing: FlowDrawing): number | undefined {
  return drawing.tab === "metro"
    ? layoutMetro3d(drawing.metro, "UTC").ticks.at(-1)?.at[0]
    : undefined;
}

test("in 2D Session, Metro keeps its drawing across an axis step", () => {
  const steady = AGED.filter((task) => task.id !== "4");
  const shown = after(
    viewing({ tasks: steady }),
    FLOW,
    { kind: "flowTabShown", tab: "metro" },
    SESSION,
  );
  const session = readFlowSource(shown);

  expect(drawFlow(session, NOW + METRO_AXIS_STEP)).toBe(drawFlow(session, NOW));
});

test("in 2D Live, Metro keeps its drawing across an axis step while no line fades or folds", () => {
  const steady = AGED.filter((task) => task.id !== "4");
  const shown = after(viewing({ tasks: steady }), FLOW, { kind: "flowTabShown", tab: "metro" });
  const live = readFlowSource(shown);

  expect(drawFlow(live, NOW + METRO_AXIS_STEP)).toBe(drawFlow(live, NOW));
});

test.each<[string, AppEvent[]]>([
  ["Live", []],
  ["Session", [SESSION]],
])(
  "in 3D %s, Metro keeps its drawing within an axis step and moves its axis on the next",
  (_, events) => {
    const steady = AGED.filter((task) => task.id !== "4");
    const shown = after(
      viewing({ tasks: steady }),
      FLOW,
      { kind: "flowTabShown", tab: "metro" },
      ...events,
    );
    const source = showIn3d(readFlowSource(shown));
    const first = drawFlow(source, NOW);
    const within = drawFlow(source, NOW + METRO_AXIS_STEP - 1);
    const next = drawFlow(source, NOW + METRO_AXIS_STEP);

    expect(within).toBe(first);
    expect(next).not.toBe(first);
    expect(next.tab === "metro" ? next.metro.axisEnd : null).toBe(
      findAxisEnd(NOW + METRO_AXIS_STEP),
    );
    expect(readLastTick(next)).toBeLessThan(readLastTick(first) as number);
  },
);

test("in 3D Session, a quiet Metro drawn an hour later has its axis end at the later step", () => {
  const session = showIn3d(readFlowSource(showAged("metro", SESSION)));
  const before = drawFlow(session, NOW);
  const later = drawFlow(session, NOW + 60 * 60_000);

  expect(later).not.toBe(before);
  expect(later.tab === "metro" ? later.metro.axisEnd : null).toBe(findAxisEnd(NOW + 60 * 60_000));
});

test("Live keeps Metro's drawing while its recent line's fade stays within one step", () => {
  const live = readFlowSource(showAged("metro"));

  expect(drawFlow(live, NOW + 5_000)).toBe(drawFlow(live, NOW));
});

test("Live redraws Metro as a recent line fades a step, and folds it once it crosses the window's edge", () => {
  const live = readFlowSource(showAged("metro"));
  const before = drawFlow(live, NOW);
  const faded = drawFlow(live, NOW + 150_000);
  const crossed = drawFlow(live, NOW + 25 * 60_000);

  expect(faded).not.toBe(before);
  expect(crossed.tab === "metro" ? crossed.metro.history?.tasks.length : null).toBe(4);
});

/** 30 recent Work tasks, ended 12 to 1,521 seconds before `NOW`, 51 seconds apart. */
const SPREAD_AGED: TaskState[] = Array.from({ length: 30 }, (_, at) => ({
  id: `${at + 1}`,
  status: "completed" as const,
  task: { prompt: `Task ${at + 1}` },
  ended_at: new Date(NOW - (12 + 51 * at) * 1_000).toISOString(),
}));

test("in 2D, Live keeps Metro's drawing on every tick within a fade step, however spread its recent lines' ends", () => {
  const shown = after(viewing({ tasks: SPREAD_AGED }), FLOW, {
    kind: "flowTabShown",
    tab: "metro",
  });
  const live = readFlowSource(shown);
  const first = drawFlow(live, NOW);
  const ticks = Array.from({ length: 30 }, (_, at) => NOW + at * 5_000);

  expect(ticks.every((now) => drawFlow(live, now) === first)).toBe(true);
  expect(drawFlow(live, NOW + 150_000)).not.toBe(first);
});

/** 31 recent Work tasks, the oldest of them, `31`, past Metro's limit, and 3 landed before Live's window. */
const CROWDED_AGED: TaskState[] = [
  ...["h1", "h2", "h3"].map((id) => ({
    id,
    status: "completed" as const,
    task: { prompt: `Task ${id}` },
    ended_at: new Date(NOW - 40 * 60_000).toISOString(),
  })),
  ...Array.from({ length: 31 }, (_, at) => ({
    id: `${at + 1}`,
    status: "completed" as const,
    task: { prompt: `Task ${at + 1}` },
    ended_at: new Date(NOW - (at === 30 ? 29.5 : 1.5) * 60_000).toISOString(),
  })),
];

test("Live redraws Metro when a task past its limit folds, though its lines stay the same", () => {
  const state = after(
    viewing({ tasks: CROWDED_AGED }),
    FLOW,
    { kind: "flowTabShown", tab: "metro" },
    LANDED,
  );
  const live = readFlowSource(state);
  const before = drawFlow(live, NOW);
  const crossed = drawFlow(live, NOW + 60_000);

  expect(crossed).not.toBe(before);
  expect(
    before.tab === "metro" ? [before.metro.history?.tasks.length, before.metro.leftOut] : null,
  ).toEqual([3, "1 earlier task isn't shown; Metro keeps the latest 30."]);
  expect(
    crossed.tab === "metro" ? [crossed.metro.history?.tasks.length, crossed.metro.leftOut] : null,
  ).toEqual([4, null]);
  expect(
    crossed.tab === "metro" ? crossed.metro.history?.tasks.map((task) => task.id) : null,
  ).toEqual(["h1", "h2", "h3", "31"]);
  expect(listCard(state)).toEqual(["h1", "h2", "h3", "31"]);
});

test.each<FlowTab>(["orbital", "metro"])("in Live, a new source redraws %s", (tab) => {
  const before = drawFlow(readFlowSource(showAged(tab)), NOW);
  const changed = after(viewing({ tasks: [...AGED] }), FLOW, { kind: "flowTabShown", tab });

  expect(drawFlow(readFlowSource(changed), NOW)).not.toBe(before);
});

test("choosing another window closes the Landed card", () => {
  const state = showAged("orbital", LANDED);

  drawFlow(readFlowSource(state), NOW);

  expect(listCard(state)).toEqual(["1", "2", "3"]);
  expect(after(state, SESSION).flow.fold).toBeNull();
});

test("in Live, Metro's stub's Landed card lists the three that landed before the window", () => {
  const state = showAged("metro", LANDED);
  const drawing = drawFlow(readFlowSource(state), NOW);

  expect(drawing.tab === "metro" ? drawing.metro.history?.tasks.length : null).toBe(3);
  expect(listCard(state)).toEqual(["1", "2", "3"]);
});

test("in Live, Trace's history row's Landed card lists the three that landed before the window", () => {
  const state = showAged("trace", LANDED);
  const drawing = drawFlow(readFlowSource(state), NOW);

  expect(drawing.tab === "trace" ? drawing.trace.history?.label : null).toBe("3 landed earlier");
  expect(listCard(state)).toEqual(["1", "2", "3"]);
});

test("in Session, Trace has no history row and lists no Landed card", () => {
  const state = showAged("trace", SESSION, LANDED);

  drawFlow(readFlowSource(state), NOW);

  expect(listCard(state)).toBeNull();
});

test("in Session, Metro has no history stub and lists no Landed card", () => {
  const state = showAged("metro", SESSION, LANDED);

  drawFlow(readFlowSource(state), NOW);

  expect(listCard(state)).toBeNull();
});
