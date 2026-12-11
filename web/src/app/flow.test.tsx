/** The Flow view in the app: the switch, the tool row, the empty state, dimming and shared selection. */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import type { TaskState } from "../protocol";
import { FLOW_3D_KEY, FLOW_WINDOW_KEY } from "../state/flow";
import { type FakeClock, FakePreferences, type FakeSockets, fakeDeps } from "../testing/fakes";
import { WORKSPACE_ROLES } from "../testing/tabs";
import { makeFakeThree } from "../testing/three";
import type { ThreeWiring } from "../ui/flow/three/wiring";
import { selectFlowTasks } from "../view/flow/filters";
import type { TaskStatus } from "../view/tasks";
import { App } from "./App";
import { startLink } from "./connect";

// Flow's tasks built as they are, wrapped in a spy so tests can count the times they're worked out.
vi.mock("../view/flow/filters", async (importActual) => {
  const actual = await importActual<typeof import("../view/flow/filters")>();
  return { ...actual, selectFlowTasks: vi.fn(actual.selectFlowTasks) };
});

let seq = 0;

/** The app's sockets and clock. */
interface Fakes {
  readonly sockets: FakeSockets;
  readonly clock: FakeClock;
}

/** Have the last socket of `fakes` receive `payload`, an event of `session` on w1, or of none. */
function receive(fakes: Fakes, payload: object, session: string | null = "s1"): void {
  seq += 1;
  act(() => fakes.sockets.last.receive({ seq, session, workspace: session && "w1", payload }));
}

/** Have the last socket of `fakes` open, and the control plane welcome it. */
function greetLink(fakes: Fakes): void {
  act(() => fakes.sockets.last.open());
  receive(fakes, { type: "welcome", command_id: "h1", server_version: "1.2" }, null);
}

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

/**
 * The app over fake sockets and a fake clock, keeping `preferences`, viewing s1 on w1, its
 * Snapshot listing `tasks`, drawing Flow in 3D through `three`, the browser having WebGL, when
 * it's given.
 */
function viewing(
  tasks: readonly TaskState[] = TASKS,
  preferences: FakePreferences = new FakePreferences(),
  three?: ThreeWiring,
): Fakes {
  const fakes = fakeDeps();
  const start = () =>
    startLink({ url: "wss://cp/", version: "1.2" }, "ws://localhost/ws", fakes.deps, () => "h1");
  render(
    <App
      startLink={start}
      clock={fakes.clock}
      newId={() => "c1"}
      preferences={preferences}
      {...(three && { webgl: "available", three })}
    />,
  );
  greetLink(fakes);
  receive(
    fakes,
    {
      type: "catalog",
      agents: [],
      lanes: [],
      triggers: [],
      workspaces: [
        {
          id: "w1",
          label: "mine",
          sessions: [{ id: "s1", name: "today", active: true }],
          agents: WORKSPACE_ROLES,
        },
      ],
    },
    null,
  );
  fireEvent.keyDown(document.body, { key: "Enter" });
  fireEvent.keyDown(document.body, { key: "Enter" });
  receive(fakes, { type: "snapshot", session: { id: "s1", name: "today" }, tasks });
  return fakes;
}

/** A turn of agent `agentId` finishing, adding to what it has spent and nothing else. */
function spend(agentId: string): object {
  return {
    type: "turn_finished",
    turn_id: "t1",
    reason: "completed",
    agent_id: agentId,
    usage: { cost_usd: 0.25 },
  };
}

/** Press `key` on the page, as the TUI names it, `alt` held if `alt`. */
function press(key: string, alt = false): void {
  fireEvent.keyDown(document.body, { key, code: `Key${key.toUpperCase()}`, altKey: alt });
}

/** Flow's drawing area, if it shows. */
function findFlow(): HTMLElement | null {
  return screen.queryByRole("region", { name: "Flow" });
}

/** The prompt's box, if it shows. */
function findPrompt(): HTMLElement | null {
  return screen.queryByRole("textbox", { name: /^Prompt/ });
}

/** The id of the task whose row the task list highlights, if any. */
function findHighlighted(): string | null {
  const list = screen.getByRole("region", { name: /^Task list/ });
  return list.querySelector<HTMLElement>('li[aria-current="true"]')?.dataset.task ?? null;
}

/** The ids of the tasks whose lines Metro draws, top to bottom. */
function listLines(): (string | null)[] {
  const lines = (findFlow() as HTMLElement).querySelectorAll(".metro-line");
  return [...lines].map((line) => line.getAttribute("data-task"));
}

/** Metro's line of the task `id`. */
function findLine(id: string): Element {
  return (findFlow() as HTMLElement).querySelector(`.metro-line[data-task="${id}"]`) as Element;
}

test("alt+v shows Flow in place of the composer, and again brings the conversation back", () => {
  viewing();

  press("v", true);

  expect(findFlow()).not.toBeNull();
  expect(findPrompt()).toBeNull();
  expect(screen.getByRole("button", { name: "Flow" }).getAttribute("aria-pressed")).toBe("true");
  press("v", true);
  expect(findFlow()).toBeNull();
  expect(findPrompt()).not.toBeNull();
});

test("the top bar's switch names alt+v and shows each view on a click", () => {
  viewing();
  const flow = screen.getByRole("button", { name: "Flow" });

  expect(flow.title).toBe("Flow (alt+v)");
  expect(flow.textContent).toBe("Flow");
  fireEvent.click(flow);
  expect(findFlow()).not.toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Conversation" }));
  expect(findFlow()).toBeNull();
});

test("alt+v while typing in the prompt switches nothing", () => {
  viewing();
  const prompt = findPrompt() as HTMLElement;

  fireEvent.keyDown(prompt, { key: "v", code: "KeyV", altKey: true });

  expect(findFlow()).toBeNull();
});

test("l selects the task list from Flow, and h comes back to it", () => {
  viewing();
  press("v", true);
  const flow = () => (findFlow() as HTMLElement).parentElement as HTMLElement;

  expect(flow().className).toBe("flow-view selected");
  press("l");
  expect(flow().className).toBe("flow-view");
  press("h");
  expect(flow().className).toBe("flow-view selected");
});

test("in Flow, 3 picks Trace and 1 Orbital, Metro first, each tab naming its key", () => {
  viewing();
  press("v", true);
  const tab = (name: string) => screen.getByRole("tab", { name });

  expect(tab("Metro").getAttribute("aria-selected")).toBe("true");
  expect(tab("Trace").title).toBe("Trace (3)");
  press("3");
  expect(tab("Trace").getAttribute("aria-selected")).toBe("true");
  press("1");
  expect(tab("Orbital").getAttribute("aria-selected")).toBe("true");
  fireEvent.click(tab("Metro"));
  expect(tab("Metro").getAttribute("aria-selected")).toBe("true");
});

test("clicking Needs attention presses it, keeping only the tasks needing attention", () => {
  viewing();
  press("v", true);
  const chip = screen.getByRole("button", { name: "Needs attention" });

  fireEvent.click(chip);

  expect(chip.getAttribute("aria-pressed")).toBe("true");
  expect(screen.getByRole("button", { name: "All" }).getAttribute("aria-pressed")).toBe("false");
  expect(listLines()).toEqual([]);
});

test("a session with no tasks says to ask the planner for some", () => {
  viewing([]);
  press("v", true);

  expect((findFlow() as HTMLElement).textContent).toBe("No tasks yet. Ask the planner for some.");
});

test("while the link reconnects Flow keeps its state, dimmed, and undims on reconnect", () => {
  const fakes = viewing();
  press("v", true);

  act(() => fakes.sockets.last.closeWith(1006));
  expect((findFlow() as HTMLElement).getAttribute("aria-busy")).toBe("true");
  expect(listLines()).toEqual(["8", "7"]);
  act(() => fakes.clock.runNext());
  greetLink(fakes);

  expect((findFlow() as HTMLElement).getAttribute("aria-busy")).toBe("false");
});

test("j selects task 8, highlighting its row on Work", () => {
  viewing(TASKS, keepSession());
  press("v", true);

  press("j");
  press("j");

  expect(findHighlighted()).toBe("8");
  expect(findLine("8").getAttribute("aria-current")).toBe("true");
});

test("enter with the panel hidden by ctrl+b shows it on task 8's row", () => {
  viewing(TASKS, keepSession());
  press("v", true);
  press("j");
  press("j");
  fireEvent.keyDown(document.body, { key: "b", code: "KeyB", ctrlKey: true });
  expect(screen.queryByRole("region", { name: /^Task list/ })).toBeNull();

  press("Enter");

  expect(screen.getByRole("region", { name: /^Task list/ }).getAttribute("aria-label")).toBe(
    "Task list · held",
  );
  expect(findHighlighted()).toBe("8");
});

test("back in the conversation, task 8's header entry is marked", () => {
  const fakes = viewing(TASKS, keepSession());
  receive(fakes, { type: "task_started", task_id: "8" });
  press("v", true);
  fireEvent.click(screen.getByRole("region", { name: "Flow" }));
  press("j");
  press("j");

  press("v", true);

  const marked = document.querySelector('.timeline [aria-current="true"]');
  expect(marked?.textContent).toContain("8");
});

test("a transcript event or an agent's call or spend leaves Flow's tasks be, while a task change redoes them", () => {
  const fakes = viewing();
  receive(fakes, { type: "agent_started", agent_id: "a8", role: "coder", task_id: "8" });
  press("v", true);
  vi.mocked(selectFlowTasks).mockClear();

  receive(fakes, { type: "assistant_message", agent_id: "a8", turn_id: "t1", text: "hm" });
  receive(fakes, {
    type: "agent_request",
    agent_id: "a8",
    request_id: "r1",
    tool: "get_task",
    arguments: {},
  });
  receive(fakes, spend("a8"));

  expect(selectFlowTasks).not.toHaveBeenCalled();
  receive(fakes, { type: "agent_started", agent_id: "a9", role: "coder", task_id: "9" });
  expect(selectFlowTasks).toHaveBeenCalledTimes(1);
  receive(fakes, { type: "task_changed", task: { ...TASKS[1], status: "error" } });
  expect(selectFlowTasks).toHaveBeenCalledTimes(2);
  expect(listLines()).toEqual(["8", "7"]);
});

test("clicking task 8's line on Metro selects task 8, highlighting its row", () => {
  viewing();
  press("v", true);

  fireEvent.click(findLine("8"));

  expect(findHighlighted()).toBe("8");
  expect(findLine("8").getAttribute("aria-current")).toBe("true");
  expect(findLine("7").getAttribute("aria-current")).toBeNull();
});

test("on Metro, j steps through its lines, review tasks drawing none", () => {
  viewing(TASKS, keepSession());
  press("v", true);

  press("j");
  press("j");
  press("j");

  expect(findHighlighted()).toBe("8");
});

/** Tasks 1 to 8, each running, more than the task list shows at once. */
const MANY: TaskState[] = [1, 2, 3, 4, 5, 6, 7, 8].map((n) => ({
  id: `${n}`,
  status: "running",
  task: { prompt: `Task ${n}` },
}));

/**
 * The task list's body, which scrolls, laid out 80px tall, with each row 40px tall at 40px per
 * row down it.
 */
function layOut(): HTMLElement {
  const list = screen.getByRole("region", { name: /^Task list/ });
  const body = list.querySelector(".card-body") as HTMLElement;
  Object.defineProperty(body, "clientHeight", { configurable: true, value: 80 });
  vi.spyOn(HTMLElement.prototype, "offsetTop", "get").mockImplementation(function (
    this: HTMLElement,
  ) {
    const lists = { LI: [...(this.parentElement?.children ?? [])].indexOf(this) * 40, OL: 40 };
    return lists[this.tagName as keyof typeof lists] ?? 0;
  });
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(40);
  return body;
}

test("j and k in Flow scroll the task list to the selected row, leaving the list inactive", () => {
  viewing(MANY, keepSession());
  const body = layOut();
  press("v", true);

  for (const _ of MANY) {
    press("j");
  }
  expect(findHighlighted()).toBe("8");
  expect(body.scrollTop).toBe(240);
  for (const _ of MANY) {
    press("k");
  }

  expect(findHighlighted()).toBe("1");
  expect(body.scrollTop).toBe(0);
  expect(screen.getByRole("region", { name: /^Task list/ }).getAttribute("aria-label")).toBe(
    "Task list",
  );
});

test("while the link reconnects Flow shows the reconnecting banner beside it", () => {
  const fakes = viewing();
  press("v", true);

  act(() => fakes.sockets.last.closeWith(1006));

  expect(findFlow()).not.toBeNull();
  expect(screen.getByRole("status").textContent).toBe("Reconnecting to wss://cp/…");
});

/** Tasks 7 and 8 with times, 7 landed and reviewed by 9, and 3 without. */
const TIMED: TaskState[] = [
  {
    id: "7",
    status: "completed",
    commit: "8e41c2a99",
    started_at: "2026-12-09T10:00:00Z",
    ended_at: "2026-12-09T10:10:00Z",
    task: { prompt: "Add a flag" },
  },
  { id: "3", status: "pending", task: { prompt: "Later" } },
  {
    id: "8",
    status: "running",
    started_at: "2026-12-09T10:05:00Z",
    task: { prompt: "Fix the parser" },
  },
  {
    id: "9",
    status: "completed",
    queued_as: "review",
    reviewed: ["7"],
    started_at: "2026-12-09T10:11:00Z",
    ended_at: "2026-12-09T10:12:00Z",
    task: { prompt: "Review #7", role: "bugs-reviewer" },
  },
];

test("on Trace, j steps through the waterfall's order and a click on a bar selects its task", () => {
  viewing(TIMED);
  press("v", true);
  press("3");

  press("j");
  press("j");
  expect(findHighlighted()).toBe("9");
  press("j");
  expect(findHighlighted()).toBe("8");
  fireEvent.click(
    (findFlow() as HTMLElement).querySelector('.trace-bar[data-task="7"]') as Element,
  );
  expect(findHighlighted()).toBe("7");
});

test("while a span is open, Trace's waterfall runs on to now with the clock", () => {
  const fakes = viewing(TIMED);
  fakes.clock.time = Date.parse("2026-12-09T10:20:00Z");
  press("v", true);
  press("3");
  const width = () =>
    (findFlow() as HTMLElement)
      .querySelector('.trace-bar[data-task="7"] .trace-span')
      ?.getAttribute("width");
  const before = width();

  act(() => fakes.clock.advance(60 * 60_000));

  expect(width()).not.toBe(before);
});

/** How many of `fakes`' clock calls wait on Trace's 5 s tick. */
function countTraceTicks(fakes: Fakes): number {
  return fakes.clock.pendingDelays().filter((delay) => delay === 5_000).length;
}

/** Preferences keeping Flow's window as Session, where Metro runs its lines in task order. */
function keepSession(): FakePreferences {
  return new FakePreferences({ [FLOW_WINDOW_KEY]: "session" });
}

test("in Session, Trace ticks only while its drawing has a span open, and 2D Metro never, building Flow's tasks once a change", () => {
  const fakes = viewing(TIMED, keepSession());
  press("v", true);
  press("3");
  expect(countTraceTicks(fakes)).toBe(1);
  vi.mocked(selectFlowTasks).mockClear();

  receive(fakes, {
    type: "task_changed",
    task: { ...TIMED[2], status: "completed", ended_at: "2026-12-09T10:15:00Z" },
  });

  expect(selectFlowTasks).toHaveBeenCalledTimes(1);
  expect(countTraceTicks(fakes)).toBe(0);
  press("2");
  receive(fakes, { type: "task_changed", task: TIMED[2] });
  expect(countTraceTicks(fakes)).toBe(0);
  press("3");
  expect(countTraceTicks(fakes)).toBe(1);
});

test("in Session, Metro ticks with the clock in 3D, and stops again back in 2D", async () => {
  const { three } = makeFakeThree();
  const preferences = new FakePreferences({ [FLOW_WINDOW_KEY]: "session", [FLOW_3D_KEY]: "2d" });
  const fakes = viewing(TIMED, preferences, three);
  press("v", true);
  press("2");
  expect(countTraceTicks(fakes)).toBe(0);

  press("v");
  await act(async () => {
    await three.load();
  });

  expect(screen.queryByRole("figure", { name: "Metro in 3D" })).not.toBeNull();
  expect(countTraceTicks(fakes)).toBe(1);
  press("v");
  expect(countTraceTicks(fakes)).toBe(0);
});

test("in Session, while the only open task draws no span, Trace's waterfall stands still", () => {
  const ended = TIMED.map((each) =>
    each.id === "8"
      ? { ...each, status: "completed" as const, ended_at: "2026-12-09T10:15:00Z" }
      : each,
  );
  const stray: TaskState = {
    id: "12",
    status: "running",
    queued_as: "review",
    reviewed: ["99"],
    started_at: "2026-12-09T10:16:00Z",
    task: { prompt: "Review #99", role: "bugs-reviewer" },
  };
  const fakes = viewing([...ended, stray], keepSession());
  fakes.clock.time = Date.parse("2026-12-09T10:20:00Z");
  press("v", true);
  press("3");
  const width = () =>
    (findFlow() as HTMLElement)
      .querySelector('.trace-bar[data-task="7"] .trace-span')
      ?.getAttribute("width");
  const before = width();

  act(() => fakes.clock.advance(60 * 60_000));

  expect(width()).toBe(before);
});

/** Orbital's spoke of the item `id`. */
function findSpoke(id: string): Element {
  return (findFlow() as HTMLElement).querySelector(`.orbital-spoke[data-task="${id}"]`) as Element;
}

/** The Landed card, if it shows. */
function findLandedCard(): HTMLElement | null {
  return screen.queryByRole("region", { name: "Landed" });
}

/** `count` tasks at `status`, numbered from `from`. */
function listTasks(count: number, status: TaskStatus, from = 1): TaskState[] {
  return Array.from({ length: count }, (_, at) => ({
    id: String(from + at),
    status,
    task: { prompt: `Task ${from + at}` },
  }));
}

test("on Orbital, j steps through the spokes, review tasks drawing none", () => {
  viewing();
  press("v", true);
  press("1");

  press("j");
  press("j");
  press("j");

  expect(findHighlighted()).toBe("8");
  expect(findSpoke("8").getAttribute("aria-current")).toBe("true");
  expect(findSpoke("9")).toBeNull();
});

test("clicking task 8's spoke on Orbital selects task 8, highlighting its row", () => {
  viewing();
  press("v", true);
  press("1");

  fireEvent.click(findSpoke("8"));

  expect(findHighlighted()).toBe("8");
});

test("with 18 tasks, enter on the landed spoke shows the Landed card; a click on a row selects it", () => {
  viewing([...listTasks(10, "completed"), ...listTasks(8, "running", 11)]);
  press("v", true);
  press("1");
  press("j");
  expect(findSpoke("landed").getAttribute("aria-current")).toBe("true");
  expect(findLandedCard()).toBeNull();

  press("Enter");

  const card = findLandedCard() as HTMLElement;
  expect(within(card).getAllByRole("button")).toHaveLength(10);
  fireEvent.click(within(card).getByRole("button", { name: "3 Task 3" }));
  expect(findHighlighted()).toBe("3");
  expect(findLandedCard()).toBeNull();
});

test("clicking the landed spoke shows the Landed card, and selecting a spoke closes it", () => {
  viewing([...listTasks(10, "completed"), ...listTasks(8, "running", 11)]);
  press("v", true);
  press("1");

  fireEvent.click(findSpoke("landed"));
  expect(findLandedCard()).not.toBeNull();
  fireEvent.click(findSpoke("12"));

  expect(findLandedCard()).toBeNull();
  expect(findHighlighted()).toBe("12");
});

/** Orbital past 15 tasks, its Landed card open, agent a12 working on task 12, no filter counted. */
function openLandedCard(): Fakes {
  const fakes = viewing([...listTasks(10, "completed"), ...listTasks(8, "running", 11)]);
  receive(fakes, { type: "agent_started", agent_id: "a12", role: "coder", task_id: "12" });
  press("v", true);
  press("1");
  fireEvent.click(findSpoke("landed"));
  vi.mocked(selectFlowTasks).mockClear();
  return fakes;
}

test("while the Landed card is open, an agent's call or spend leaves its tasks be, while a task change redoes them", () => {
  const fakes = openLandedCard();

  receive(fakes, {
    type: "agent_request",
    agent_id: "a12",
    request_id: "r1",
    tool: "get_task",
    arguments: {},
  });
  receive(fakes, spend("a12"));

  expect(selectFlowTasks).not.toHaveBeenCalled();
  receive(fakes, {
    type: "task_changed",
    task: { ...listTasks(1, "running", 12)[0], status: "completed" },
  });
  expect(within(findLandedCard() as HTMLElement).getAllByRole("button")).toHaveLength(11);
});

test("while the Landed card is open, an agent starting on another task redoes Flow's tasks once for the drawing and the card", () => {
  const fakes = openLandedCard();

  receive(fakes, { type: "agent_started", agent_id: "a13", role: "coder", task_id: "13" });

  expect(selectFlowTasks).toHaveBeenCalledTimes(1);
  expect(within(findLandedCard() as HTMLElement).getAllByRole("button")).toHaveLength(10);
});

test("while Live, every tab ticks with the clock; choosing Session keeps it and stops 2D Metro's", () => {
  const preferences = new FakePreferences();
  const fakes = viewing(TASKS, preferences);
  press("v", true);
  const live = within(screen.getByRole("group", { name: "Window" })).getByRole("button", {
    name: "Live",
  });

  expect(live.getAttribute("aria-pressed")).toBe("true");
  expect(countTraceTicks(fakes)).toBe(1);
  fireEvent.click(screen.getByRole("button", { name: "Session" }));

  expect(preferences.read(FLOW_WINDOW_KEY)).toBe("session");
  expect(countTraceTicks(fakes)).toBe(0);
});
