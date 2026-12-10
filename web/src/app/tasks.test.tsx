/** The task list in the app: its rows, following and holding, narrowing, the why modal, ctrl+b. */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import type { Clipboard } from "../link/clipboard";
import type { TaskState, Usage } from "../protocol";
import { type FakeSocket, fakeDeps } from "../testing/fakes";
import { StatusIcon } from "../ui/StatusIcon";
import { buildTaskRows, type TaskStatus } from "../view/tasks";
import { App } from "./App";
import { startLink } from "./connect";

// The task rows as they are, their building wrapped in a spy so tests can count the times the
// list's rows are built.
vi.mock("../view/tasks", async (importActual) => {
  const actual = await importActual<typeof import("../view/tasks")>();
  return { ...actual, buildTaskRows: vi.fn(actual.buildTaskRows) };
});

// The status icon as it is, wrapped in a spy so tests can count the times a row's icon is drawn.
vi.mock("../ui/StatusIcon", async (importActual) => {
  const actual = await importActual<typeof import("../ui/StatusIcon")>();
  return { ...actual, StatusIcon: vi.fn(actual.StatusIcon) };
});

type Socket = () => FakeSocket;

let seq = 1000;

/** Have `socket` receive `payload`, an event of s1 on w1, or of the control plane for `null`. */
function receive(socket: Socket, payload: object, session: string | null = "s1"): void {
  seq += 1;
  act(() => socket().receive({ seq, session, workspace: session && "w1", payload }));
}

/** Task `id` of `prompt` standing at `status`, as `extra` says beyond. */
function task(
  id: string,
  prompt: string,
  status: TaskStatus,
  extra: Partial<TaskState> = {},
): TaskState {
  return { id, status, task: { prompt }, ...extra };
}

const TASKS = [
  task("7", "Add a flag", "completed"),
  task("12", "Fix the parser", "running", { attempt: 1, max_attempts: 5 }),
  task("13", "Fix failing check: Unit tests", "pending", { fixes: "12" }),
  {
    ...task("40", "Review it", "error", { reason: "Unit tests failed" }),
    task: { prompt: "Review it", role: "reviewer" },
    reason_detail: "pytest said no",
  },
];

/**
 * The app over fake sockets, shown the Snapshot of s1 on w1 listing `tasks`, the session having
 * spent `usage` as saved, copying to `clipboard`.
 */
function viewing(
  tasks: readonly TaskState[] = TASKS,
  usage: Usage = {},
  clipboard: Clipboard = { writeText: async () => {} },
): Socket {
  const fakes = fakeDeps();
  const start = () =>
    startLink({ url: "wss://cp/", version: "1.2" }, "ws://localhost/ws", fakes.deps, () => "h1");
  render(<App startLink={start} clock={fakes.clock} newId={() => "c1"} clipboard={clipboard} />);
  const socket = () => fakes.sockets.last;
  act(() => socket().open());
  receive(socket, { type: "welcome", command_id: "h1", server_version: "1.2" }, null);
  receive(
    socket,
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
          agents: [
            { name: "coder", label: "Coder", conversational: false },
            { name: "reviewer", label: "Reviewer", conversational: false, lane: "review" },
          ],
        },
      ],
    },
    null,
  );
  press("Enter");
  press("Enter");
  receive(socket, {
    type: "snapshot",
    session: { id: "s1", name: "today", usage },
    agents: [],
    busy: {},
    tasks,
    steps: [],
  });
  return socket;
}

/** Press the key `key`, with `ctrl` held if asked. */
function press(key: string, ctrl = false): void {
  act(() => {
    fireEvent.keyDown(document, { key, ctrlKey: ctrl, code: `Key${key.toUpperCase()}` });
  });
}

/** The task list, if the sidebar shows it. */
function taskList(): HTMLElement | null {
  return screen.queryByRole("region", { name: /^Task list/ });
}

/** The task list's rows. */
function rows(): HTMLElement[] {
  return within(taskList() as HTMLElement).getAllByRole("listitem");
}

/** The row of the task `id`. */
function row(id: string): HTMLElement {
  return rows().find((each) => each.getAttribute("data-task") === id) as HTMLElement;
}

/** What the row of the task `id` shows: its status icon's name, its id and title, and its role tag. */
function describeRow(id: string): (string | null)[] {
  const each = row(id);
  return [
    within(each).getByRole("img").getAttribute("aria-label"),
    (each.querySelector(".t-title") as HTMLElement).textContent,
    (each.querySelector(".role-tag") as HTMLElement).textContent,
  ];
}

/** The details line of the row of the task `id`, after its role tag. */
function findDetails(id: string): string {
  const meta = row(id).querySelector(".t-meta") as HTMLElement;
  const tag = meta.querySelector(".role-tag")?.textContent ?? "";
  return (meta.textContent ?? "").slice(tag.length);
}

/** How many times a running task's status icon has been drawn. */
function countRunningIcons(): number {
  return vi.mocked(StatusIcon).mock.calls.filter(([props]) => props.status === "running").length;
}

/** The id of the task whose row is highlighted, if any. */
function highlighted(): string | null {
  return rows().find((each) => each.getAttribute("aria-current") === "true")?.dataset.task ?? null;
}

/** The task list's title. */
function title(): string | null | undefined {
  return taskList()?.getAttribute("aria-label");
}

/** What the panel header says the session has spent; empty while it has spent nothing. */
function spend(): string | null | undefined {
  return document.querySelector(".panel-head .panel-spend")?.textContent;
}

/** Have `socket` say task 12 is done and task 51 runs, at the bottom of the list. */
function runLast(socket: Socket): void {
  receive(socket, { type: "task_changed", task: task("12", "Fix the parser", "completed") });
  receive(socket, { type: "task_changed", task: task("51", "Last", "running") });
}

/**
 * Give the task list's rows the layout of rows 40px tall, in the list's body 80px tall, and return
 * the list's body, which scrolls.
 */
function laidOut(): HTMLElement {
  const body = (taskList() as HTMLElement).querySelector(".card-body") as HTMLElement;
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

afterEach(() => {
  vi.restoreAllMocks();
});

test("the sidebar lists the session's tasks by id, a fix task indented under its task", () => {
  viewing();

  expect(["7", "12", "13", "40"].map(describeRow)).toEqual([
    ["done", "7 Add a flag", "coder"],
    ["running", "12 Fix the parser", "coder"],
    ["pending", "13 Fix failing check: Unit tests", "coder"],
    ["failed", "40 Review it", "reviewer · review"],
  ]);
  expect(row("13").classList).toContain("fix");
  expect(findDetails("12")).toBe("default · read + web · fix 1/5");
});

test("a running task's icon is named running, and a gave-up task's gave up, looking failed", () => {
  viewing([task("12", "Fix the parser", "running"), task("41", "Try it", "gave_up")]);

  const running = within(row("12")).getByRole("img", { name: "running" });
  expect(running.className).toBe("status running");
  const gaveUp = within(row("41")).getByRole("img", { name: "gave up" });
  expect(gaveUp.className).toBe("status failed");
});

test("a failed task shows why under its row", () => {
  viewing();

  expect(row("40").querySelector(".t-reason-text")?.textContent).toBe("↳ Unit tests failed");
  expect(row("7").querySelector(".t-reason")).toBeNull();
});

test("TaskChanged updates its task's row in place, the others kept", () => {
  const socket = viewing([task("7", "Add a flag", "running"), ...TASKS.slice(1)]);
  const done = row("7");
  const drawn = countRunningIcons();

  receive(socket, { type: "task_changed", task: task("12", "Fix the parser", "verifying") });

  expect(describeRow("12")).toEqual(["verifying", "12 Fix the parser", "coder"]);
  expect(row("7")).toBe(done);
  expect(countRunningIcons()).toBe(drawn);
});

test("the panel header shows what the session saved it spent, and adds a turn's", () => {
  const socket = viewing(
    [
      task("7", "Add a flag", "completed", { usage: { input_tokens: 1_000, cost_usd: 0.5 } }),
      task("12", "Fix the parser", "running"),
    ],
    { input_tokens: 2_000, cost_usd: 1 },
  );
  expect(spend()).toBe("2k tok · $1.00");
  expect(taskList()?.textContent).not.toContain("session:");

  receive(socket, {
    type: "turn_finished",
    agent_id: null,
    turn_id: "t1",
    reason: "completed",
    usage: { input_tokens: 500, cost_usd: 0.25 },
  });

  expect(spend()).toBe("2.5k tok · $1.25");
});

test("removing a task that has spent leaves the spend as it was", () => {
  const spent = task("7", "Add a flag", "completed", { usage: { cost_usd: 0.5 } });
  const socket = viewing([spent, task("12", "Fix the parser", "running")], { cost_usd: 1 });

  receive(socket, { type: "tasks_changed", tasks: [task("12", "Fix the parser", "running")] });

  expect(rows()).toHaveLength(1);
  expect(spend()).toBe("$1.00");
});

/** The task list's visible head: its title, then its note, if any. */
function findHead(): string[] {
  const head = (taskList() as HTMLElement).querySelector(".card-head") as HTMLElement;
  return [...head.children].map((child) => child.textContent ?? "");
}

test("the task list is headed Work, noting the task it follows, then that it's held", () => {
  viewing();
  expect(findHead()).toEqual(["Work", "following #12"]);
  expect(title()).toBe("Task list");

  press("l");
  press("Enter");
  press("Escape");

  expect(findHead()).toEqual(["Work", "held"]);
  expect(title()).toBe("Task list · held");
});

test("a task's id shows bare, without a trailing dot", () => {
  viewing();

  expect(row("7").querySelector(".tid")?.textContent).toBe("7");
});

test("a session that has spent nothing shows no spend", () => {
  viewing();

  expect(spend()).toBe("");
});

test("following brings the running task into view, with the row above it", () => {
  const socket = viewing([...TASKS, task("50", "Later", "pending"), task("51", "Last", "pending")]);
  const list = laidOut();

  runLast(socket);

  expect(list.scrollTop).toBe(160);
});

test("enter, j and esc hold the list; a new running task doesn't move it; esc again follows", () => {
  const socket = viewing([...TASKS, task("50", "Later", "pending"), task("51", "Last", "pending")]);
  const list = laidOut();
  press("l");
  press("Enter");
  expect(highlighted()).toBe("12");
  press("j");
  expect(highlighted()).toBe("13");
  press("Escape");
  expect(title()).toBe("Task list · held");
  list.scrollTop = 0;

  runLast(socket);
  expect(list.scrollTop).toBe(0);

  press("Escape");
  expect(title()).toBe("Task list");
  expect(list.scrollTop).toBe(160);
});

const MANY = [...TASKS, task("50", "Later", "pending"), task("51", "Last", "pending")];

/** An assistant message in the transcript, which changes no task. */
const SAID = { type: "assistant_message", agent_id: "agent-3", turn_id: "t1", text: "hm" };

test("j and k on the active list scroll the highlighted row into view", () => {
  viewing(MANY);
  const list = laidOut();
  press("l");
  press("Enter");

  for (const _ of [1, 2, 3, 4]) {
    press("j");
  }
  expect(highlighted()).toBe("51");
  expect(list.scrollTop).toBe(160);
  for (const _ of [1, 2, 3, 4, 5]) {
    press("k");
  }
  expect(highlighted()).toBe("7");
  expect(list.scrollTop).toBe(0);
});

test("a held, active list scrolled away from its highlight stays put as the tasks change", () => {
  const socket = viewing(MANY);
  const list = laidOut();
  press("l");
  press("Enter");
  list.scrollTop = 200;

  receive(socket, { type: "task_changed", task: task("50", "Later", "running") });
  expect(list.scrollTop).toBe(200);
  receive(socket, SAID);
  expect(list.scrollTop).toBe(200);
});

/** `MANY`, with 12 done and 51 the task running. */
const LAST_RUNS = MANY.map((each) =>
  each.id === "12"
    ? task("12", "Fix the parser", "completed")
    : each.id === "51"
      ? task("51", "Last", "running")
      : each,
);

test("a following list scrolls again when a row is added above the task it follows", () => {
  const socket = viewing(LAST_RUNS);
  const list = laidOut();
  list.scrollTop = 0;

  const added = [...LAST_RUNS.slice(0, 4), task("45", "Between", "pending"), ...LAST_RUNS.slice(4)];
  receive(socket, { type: "tasks_changed", tasks: added });
  expect(list.scrollTop).toBe(200);

  receive(socket, { type: "task_changed", task: task("7", "Add a flag", "error") });
  expect(list.scrollTop).toBe(200);
});

test("a transcript event that changes no task builds no rows and lays none out", () => {
  const socket = viewing(MANY);
  laidOut();
  const tops = vi.spyOn(HTMLElement.prototype, "offsetTop", "get");
  tops.mockClear();
  vi.mocked(buildTaskRows).mockClear();

  receive(socket, SAID);

  expect(buildTaskRows).not.toHaveBeenCalled();
  expect(tops).not.toHaveBeenCalled();
  receive(socket, { type: "task_changed", task: task("50", "Later", "running") });
  expect(buildTaskRows).toHaveBeenCalledTimes(1);
  expect(tops).toHaveBeenCalled();
});

test("y in the why modal copies the task's reason and details, a toast saying so", async () => {
  const written: string[] = [];
  viewing(TASKS, {}, { writeText: async (text) => void written.push(text) });
  press("l");
  press("Enter");
  press("j");
  press("j");
  press("f");

  await act(async () => {
    fireEvent.keyDown(document.body, { key: "y" });
  });
  expect(written).toEqual(["Unit tests failed\n\npytest said no"]);
  const toasts = screen.getByRole("region", { name: "Notifications" });
  expect(toasts.textContent).toContain("Copied 3 lines");
  expect(screen.getByRole("dialog", { name: "Why task 40 failed" })).toBeTruthy();
});

test("f on a failed task opens a modal naming it, with its full reason; esc closes it", () => {
  viewing();
  press("l");
  press("Enter");
  press("j");
  press("j");

  press("f");
  const modal = screen.getByRole("dialog", { name: "Why task 40 failed" });
  expect(modal.textContent).toContain("Unit tests failed\n\npytest said no");
  const text = modal.querySelector(".why-text") as HTMLElement;
  text.style.lineHeight = "20px";
  press("j");
  expect(text.scrollTop).toBe(20);
  press("L");
  expect(title()).toBe("Task list · held");

  press("Escape");
  expect(screen.queryByRole("dialog")).toBeNull();
  press("f");
  fireEvent.click(screen.getByRole("button", { name: "Close" }));
  expect(screen.queryByRole("dialog")).toBeNull();
});

test("an unverified task's why? highlights its row and opens why it failed; a done row has none", () => {
  viewing([
    task("7", "Add a flag", "completed"),
    task("9", "Check it", "unverified", { reason: "Unit tests failed" }),
  ]);
  expect(within(row("7")).queryByRole("button", { name: "why?" })).toBeNull();
  press("l");
  press("Enter");

  fireEvent.click(within(row("9")).getByRole("button", { name: "why?" }));
  expect(highlighted()).toBe("9");
  const modal = screen.getByRole("dialog", { name: /^Why task 9/ });
  expect(modal.textContent).toContain("Unit tests failed");
  expect(screen.getAllByRole("dialog")).toEqual([modal]);
});

test("L narrows the list to each lane its tasks run in, then shows them all again", () => {
  viewing();
  press("l");
  press("Enter");

  press("L");
  press("L");
  expect(title()).toBe("Task list · held · review");
  expect(rows().map((each) => each.dataset.task)).toEqual(["40"]);
  press("L");
  expect(rows()).toHaveLength(4);
});

test("ctrl+b hides the sidebar, and l from the conversation then skips it", () => {
  viewing();
  const conversation = () => screen.getByRole("region", { name: /^Conversation/ });

  press("b", true);
  expect(taskList()).toBeNull();
  press("l");
  expect(conversation().classList).toContain("selected");

  press("b", true);
  press("l");
  expect(taskList()?.classList).toContain("selected");
});

test("a row clicked takes the highlight, holding the list, and a click elsewhere selects it", () => {
  viewing();

  fireEvent.click(within(row("7")).getByText("Add a flag"));
  expect(highlighted()).toBe("7");
  expect(taskList()?.classList).toContain("active");
  expect(title()).toBe("Task list · held");
  fireEvent.click(screen.getByRole("region", { name: /^Conversation/ }));
  fireEvent.click(screen.getByRole("heading", { name: "Work" }));
  expect(taskList()?.classList).toContain("selected");
});

test("the title names the sets holding merges, and the waiting task says so, as the TUI's do", () => {
  const socket = viewing();
  const state = { type: "session_state_changed", session: "s1", active: true, state: "idle" };

  receive(socket, {
    ...state,
    viewers: 1,
    merge_holds: [{ set: "stress", commit: "1a2b3c4d5e", reason: "Stress tests failed" }],
    waiting_to_merge: ["7"],
  });

  expect(title()).toBe("Task list · merges held: stress failed");
  expect(row("7").textContent).toContain("waiting to merge");
  receive(socket, { ...state, viewers: 1 });
  expect(title()).toBe("Task list");
});

/** Fire `event` at `target`, as if it happened `at` that `timeStamp`. */
function fireAt(target: EventTarget, event: Event, at: number): void {
  Object.defineProperty(event, "timeStamp", { value: at });
  act(() => {
    target.dispatchEvent(event);
  });
}

/** Scroll the list's body `body` to `top`, its scroll event firing `at` that `timeStamp`. */
function scrollAt(body: HTMLElement, top: number, at: number): void {
  body.scrollTop = top;
  fireAt(body, new Event("scroll"), at);
}

/** Wheel `deltaY` over `target`, `at` that `timeStamp`. */
function turnWheelAt(target: EventTarget, deltaY: number, at: number): void {
  fireAt(target, new WheelEvent("wheel", { deltaY, bubbles: true }), at);
}

test("the list's body scrolling by the user holds the list, and the rows changing don't scroll", () => {
  const socket = viewing(MANY);
  const body = laidOut();

  turnWheelAt(body, 40, 100);
  scrollAt(body, 40, 150);
  runLast(socket);

  expect(title()).toBe("Task list · held");
  expect(body.scrollTop).toBe(40);
});

test("a follow the list's body can't scroll for leaves the user's next scroll holding the list", () => {
  const socket = viewing(MANY);
  const body = laidOut();
  Object.defineProperty(body, "scrollTop", { configurable: true, get: () => 0, set: () => {} });

  runLast(socket);
  expect(title()).toBe("Task list");
  turnWheelAt(body, 40, 100);
  fireAt(body, new Event("scroll"), 150);

  expect(title()).toBe("Task list · held");
});

test("another card's body scrolling doesn't hold the list", () => {
  viewing();
  const agents = screen.getByRole("region", { name: /^Agents/ });

  fireEvent.scroll(agents.querySelector(".card-body") as HTMLElement);

  expect(title()).toBe("Task list");
});

test("the scroll a following list makes to keep its task in view doesn't hold it", () => {
  const socket = viewing(LAST_RUNS);
  const body = laidOut();
  body.scrollTop = 0;

  const added = [...LAST_RUNS.slice(0, 4), task("45", "Between", "pending"), ...LAST_RUNS.slice(4)];
  receive(socket, { type: "tasks_changed", tasks: added });
  expect(body.scrollTop).toBe(200);
  fireEvent.scroll(body);

  expect(title()).toBe("Task list");
  turnWheelAt(body, -40, 100);
  scrollAt(body, 40, 150);
  expect(title()).toBe("Task list · held");
});

test("the list's body scrolling with nothing the user did, as the browser clamps it, doesn't hold", () => {
  viewing(MANY);
  const body = laidOut();

  scrollAt(body, 40, 150);

  expect(title()).toBe("Task list");
});

test("a scroll long after the user's last wheel doesn't hold the list", () => {
  viewing(MANY);
  const body = laidOut();

  turnWheelAt(body, 40, 100);
  scrollAt(body, 40, 1101);
  expect(title()).toBe("Task list");
  scrollAt(body, 0, 1100 + 1000);
  expect(title()).toBe("Task list");
});

test("a pointer held on the list's body holds the list as it scrolls, until a while after it's let go", () => {
  viewing(MANY);
  const body = laidOut();

  fireAt(window, new Event("pointerup"), 50);
  scrollAt(body, 20, 60);
  expect(title()).toBe("Task list");
  fireAt(body, new Event("pointerdown", { bubbles: true }), 400);
  fireAt(window, new Event("pointerup"), 5000);
  scrollAt(body, 40, 6001);
  expect(title()).toBe("Task list");
  fireAt(body, new Event("pointerdown", { bubbles: true }), 7000);
  scrollAt(body, 0, 9000);
  expect(title()).toBe("Task list · held");
});

test("a pointer held on a row, not the list's scrollbar, doesn't hold the list", () => {
  viewing(MANY);
  const body = laidOut();

  fireAt(row("7"), new Event("pointerdown", { bubbles: true }), 100);
  scrollAt(body, 40, 150);

  expect(title()).toBe("Task list");
});

test("a wheel just after the scroll it made, as the browser may fire them, holds the list", () => {
  viewing(MANY);
  const body = laidOut();

  scrollAt(body, 40, 100);
  expect(title()).toBe("Task list");
  turnWheelAt(body, 40, 350);

  expect(title()).toBe("Task list · held");
});

test("a grab of the scrollbar a while after the browser scrolled the list's body doesn't hold", () => {
  viewing(MANY);
  const body = laidOut();

  scrollAt(body, 40, 100);
  fireAt(body, new Event("pointerdown", { bubbles: true }), 351);
  fireAt(window, new Event("pointerup"), 360);

  expect(title()).toBe("Task list");
});

test("a touch on the list's body holds the list as it scrolls, and while its scroll runs on", () => {
  viewing(MANY);
  const body = laidOut();

  fireAt(body, new Event("touchstart", { bubbles: true }), 100);
  fireAt(window, new Event("pointercancel"), 120);
  fireAt(body, new Event("touchmove", { bubbles: true }), 140);
  fireAt(window, new Event("touchend"), 200);
  scrollAt(body, 40, 900);

  expect(title()).toBe("Task list · held");
});

test("a key that scrolls the list's body holds the list, and another key doesn't", () => {
  viewing(MANY);
  const body = laidOut();

  fireAt(body, new KeyboardEvent("keydown", { key: "a", bubbles: true }), 100);
  scrollAt(body, 40, 150);
  expect(title()).toBe("Task list");
  fireAt(body, new KeyboardEvent("keydown", { key: "PageDown", bubbles: true }), 200);
  scrollAt(body, 80, 250);
  expect(title()).toBe("Task list · held");
});

test("a wheel over another card doesn't hold the list as the list's body scrolls", () => {
  viewing(MANY);
  const body = laidOut();
  const agents = screen.getByRole("region", { name: /^Agents/ });

  turnWheelAt(agents, 40, 100);
  scrollAt(body, 40, 150);

  expect(title()).toBe("Task list");
});

test("the Reviews body scrolling by the user, after a switch from Work, holds the list", () => {
  viewing(QUEUED);
  fireEvent.click(findPanelTab("Reviews 1"));
  const body = (taskList() as HTMLElement).querySelector(".review-groups") as HTMLElement;

  turnWheelAt(body, 40, 100);
  scrollAt(body, 40, 150);

  expect(title()).toBe("Task list · held");
});

test("Work's body scrolling by the user, after a round trip through Reviews, holds the list", () => {
  viewing(QUEUED);
  fireEvent.click(findPanelTab("Reviews 1"));
  fireEvent.click(findPanelTab("Work 2"));
  const body = (taskList() as HTMLElement).querySelector(".task-rows") as HTMLElement;

  turnWheelAt(body, 40, 100);
  scrollAt(body, 40, 150);

  expect(title()).toBe("Task list · held");
});

const QUEUED = [
  task("7", "Add a flag", "completed", { queued_as: "task" }),
  task("9", "Review task 7", "pending", { queued_as: "review" }),
  task("13", "Tidy the docs", "pending"),
];

/** The right panel's tab named `name`. */
function findPanelTab(name: string): HTMLElement {
  const tabs = screen.getByRole("tablist", { name: "Panel" });
  return within(tabs).getByRole("tab", { name });
}

test("the panel head's tabs count Work's and Reviews' tasks, and Checks", () => {
  viewing(QUEUED);

  const tabs = within(screen.getByRole("tablist", { name: "Panel" })).getAllByRole("tab");
  expect(tabs.map((each) => each.textContent)).toEqual(["Work 2", "Reviews 1", "Checks"]);
  expect(findPanelTab("Work 2").getAttribute("aria-selected")).toBe("true");
  expect(rows().map((each) => each.dataset.task)).toEqual(["7", "13"]);
  expect(within(taskList() as HTMLElement).getByText("New task")).toBeTruthy();
});

test("Reviews by click shows only the review row, which j and enter act on", () => {
  viewing(QUEUED);

  fireEvent.click(findPanelTab("Reviews 1"));
  expect(within(taskList() as HTMLElement).queryAllByRole("listitem")).toEqual([]);
  expect(findHead()[0]).toBe("Reviews");
  press("l");
  press("Enter");
  press("j");
  expect(rows().map((each) => each.dataset.task)).toEqual(["9"]);
  expect(highlighted()).toBe("9");
  press("Enter");

  expect(within(taskList() as HTMLElement).getByRole("status").textContent).toBe(
    "Reviews can't be edited; remove it instead.",
  );
});

test("the arrow keys move along the panel head's tabs, and the page's keys don't hear them", () => {
  viewing(QUEUED);
  const work = findPanelTab("Work 2");

  fireEvent.keyDown(work, { key: "ArrowRight" });
  expect(findPanelTab("Reviews 1").getAttribute("aria-selected")).toBe("true");
  expect(document.activeElement).toBe(findPanelTab("Reviews 1"));
  fireEvent.keyDown(findPanelTab("Reviews 1"), { key: "ArrowLeft" });
  fireEvent.keyDown(findPanelTab("Work 2"), { key: "ArrowLeft" });
  expect(findPanelTab("Checks").getAttribute("aria-selected")).toBe("true");
  expect(taskList()).toBeNull();
  fireEvent.keyDown(findPanelTab("Checks"), { key: "j" });
  expect(findPanelTab("Checks").getAttribute("aria-selected")).toBe("true");
});

/** The review task `id` of `role` over task 7, at `status`, having reported `findings`. */
function makeLensOf7(
  id: string,
  role: string,
  status: TaskStatus,
  findings: NonNullable<TaskState["findings"]> = [],
): TaskState {
  return task(id, `Review 7 as ${role}`, status, {
    queued_as: "review",
    reviewed: ["7"],
    findings,
    task: { prompt: `Review 7 as ${role}`, role },
  });
}

const REVIEWED = [
  task("7", "Add a token bucket", "completed", {
    commit: "8e41c2a9d0",
    usage: { input_tokens: 1000, cost_usd: 0.22 },
  }),
  task("14", "Guard the bucket against clock skew", "running", { fixes: "7" }),
  task("15", "Test refill at the boundary", "pending", { fixes: "7" }),
  makeLensOf7("r1", "fit-reviewer", "completed"),
  makeLensOf7("r2", "security-reviewer", "completed", [
    {
      id: "F1",
      title: "Clock skew",
      lens: "security-reviewer",
      blocking: true,
      outcome: "filed",
      task: "14",
    },
    { id: "F3", title: "Naming", lens: "security-reviewer", outcome: "dismissed", reason: "style" },
  ]),
  makeLensOf7("r3", "bugs-reviewer", "completed", [
    { id: "F2", title: "Refill edge", lens: "bugs-reviewer", outcome: "merged", task: "15" },
  ]),
  task("m1", "Merge the findings", "completed", {
    origin: "merge-pass",
    queued_as: "review",
    reviewed: ["7"],
  }),
];

/** The names of the lens squares under the row of the task `id`. */
function listSquares(id: string): (string | null)[] {
  return [...row(id).querySelectorAll(".review-strip .lens")].map((square) =>
    square.getAttribute("aria-label"),
  );
}

test("a reviewed task's Work row shows where it landed, its lens strip, findings and fixes", () => {
  viewing(REVIEWED);

  expect(rows().map((each) => each.dataset.task)).toEqual(["7", "14", "15"]);
  expect(findDetails("7")).toBe("landed 8e41c2a · 1k tok · $0.22");
  expect(listSquares("7")).toEqual([
    "Fit: clean",
    "Bugs: findings",
    "Security: blocking",
    "Merge pass: done",
  ]);
  const strip = row("7").querySelector(".review-strip") as HTMLElement;
  expect(within(strip).getByRole("img", { name: "Security: blocking" }).title).toBe(
    "Security: blocking",
  );
  expect(strip.querySelector(".lens.block")?.textContent).toBe("S");
  expect(strip.querySelector(".lens-arrow")?.textContent).toBe("→");
  expect(strip.querySelector(".find-count")?.textContent).toBe("3 findings");
  expect(strip.textContent).toContain("→ fixes #14, #15");
});

test("a fix filed for a finding says which review it came from, blocking in red if it blocks", () => {
  viewing(REVIEWED);

  expect(findDetails("14")).toBe("from review of #7 · blocking");
  expect(row("14").querySelector(".sev-block")?.textContent).toBe("blocking");
  expect(findDetails("15")).toBe("from review of #7");
  expect(row("15").querySelector(".sev-block")).toBeNull();
  expect(row("14").querySelector(".review-strip")).toBeNull();
});

test("a review with no findings and no merge pass shows no count, no fixes and no arrow", () => {
  viewing([REVIEWED[0] as TaskState, makeLensOf7("r1", "fit-reviewer", "running")]);

  const strip = row("7").querySelector(".review-strip") as HTMLElement;
  expect(listSquares("7")).toEqual(["Fit: running"]);
  expect(strip.querySelector(".lens-arrow")).toBeNull();
  expect(strip.querySelector(".find-count")).toBeNull();
  expect(strip.textContent).toBe("F");
});

test("a reviewed row is drawn again when its strip changes, and not when another task does", () => {
  const socket = viewing(REVIEWED);
  const completedIcons = () =>
    vi.mocked(StatusIcon).mock.calls.filter(([props]) => props.status === "completed").length;
  const drawn = completedIcons();

  receive(socket, {
    type: "task_changed",
    task: task("15", "Test refill at the boundary", "running", { fixes: "7" }),
  });
  expect(completedIcons()).toBe(drawn);

  receive(socket, { type: "task_changed", task: makeLensOf7("r1", "fit-reviewer", "error") });
  expect(completedIcons()).toBe(drawn + 1);
  expect(listSquares("7")[0]).toBe("Fit: failed");
});

test("Reviews groups by the task reviewed, each group showing its head, strip and findings, its rows folded", () => {
  viewing([
    ...REVIEWED,
    task("s1", "Super review", "pending", { origin: "super-review", queued_as: "review" }),
  ]);

  fireEvent.click(findPanelTab("Reviews 2"));
  const groups = within(taskList() as HTMLElement).getAllByRole("group");
  expect(groups.map((group) => group.getAttribute("aria-label"))).toEqual([
    "Super review",
    "Review of #7",
  ]);
  const card = groups[1] as HTMLElement;
  expect(card.querySelector(".card-head")?.textContent).toBe("Review of #78e41c2amerge pass done");
  expect(card.querySelectorAll(".review-strip .lens")).toHaveLength(4);
  const findings = [...card.querySelectorAll(".finding")].map((each) => each.textContent);
  expect(findings).toEqual([
    "F1Clock skewblockingsecurity · filed as #14",
    "F2Refill edgebugs · merged into #15",
    "F3Namingsecurity · dismissed: style",
  ]);
  const disclosure = card.querySelector(".group-disclosure") as HTMLElement;
  expect([disclosure.textContent, disclosure.getAttribute("aria-expanded")]).toEqual([
    "4 review tasks",
    "false",
  ]);
  expect(card.querySelectorAll("li")).toHaveLength(0);
  expect(groups[0]?.querySelector(".finding")).toBeNull();
  expect(groups[0]?.querySelector(".review-strip")).toBeNull();
  expect((taskList() as HTMLElement).querySelector(".review-groups .card")).toBeNull();
});

test("j moves across the rows of every Reviews group in the order drawn, opening the group it enters and leaving it open", () => {
  viewing([
    ...REVIEWED,
    task("s1", "Super review", "pending", { origin: "super-review", queued_as: "review" }),
  ]);
  fireEvent.click(findPanelTab("Reviews 2"));
  press("l");
  press("Enter");
  const first = highlighted();

  expect(rows().map((each) => each.dataset.task)).toEqual(["s1"]);

  const seen = ["r1", "r2", "r3", "m1"].map(() => {
    press("j");
    return highlighted();
  });

  expect(rows().map((each) => each.dataset.task)).toEqual(["s1", "r1", "r2", "r3", "m1"]);
  expect([first, ...seen]).toEqual(["s1", "r1", "r2", "r3", "m1"]);
});

test("a Reviews group clicked closed stays closed when the list is left and activated again, and j within it opens it", () => {
  viewing([
    ...REVIEWED,
    task("s1", "Super review", "pending", { origin: "super-review", queued_as: "review" }),
  ]);
  fireEvent.click(findPanelTab("Reviews 2"));
  press("l");
  press("Enter");
  press("j");
  const card = within(taskList() as HTMLElement).getByRole("group", { name: "Review of #7" });
  const disclosure = () => card.querySelector(".group-disclosure") as HTMLElement;
  fireEvent.click(disclosure());
  expect(disclosure().getAttribute("aria-expanded")).toBe("false");

  fireEvent.click(screen.getByRole("region", { name: /^Conversation/ }));
  expect(taskList()?.classList).not.toContain("active");
  fireEvent.click(screen.getByRole("heading", { name: "Reviews" }));
  press("Enter");
  expect(taskList()?.classList).toContain("active");

  expect(disclosure().getAttribute("aria-expanded")).toBe("false");
  press("j");
  expect(disclosure().getAttribute("aria-expanded")).toBe("true");
  expect(highlighted()).toBe("r2");
});
