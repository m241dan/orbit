/** The task list's controller, apart from the app. */

import type { AppEvent, AppState } from "../state/app";
import { INITIAL_STATE } from "../state/app";
import { NOWHERE } from "../state/place";
import { NEW_TASK_ROW, NO_TASK_LIST, type TaskList } from "../state/taskList";
import type { Command, Sending } from "./desk";
import { ACCEPT_TASK_KEY, TaskListControl } from "./task-keys";

/** A command the controller sent, and what awaits its outcome. */
type Sent = [Command, Sending | undefined];

/**
 * A controller recording what it dispatches, what it sends, and what it asks its scroller to
 * scroll by.
 */
function control(): {
  tasks: TaskListControl;
  events: AppEvent[];
  sent: Sent[];
  scrolled: number[];
  copied: string[];
} {
  const events: AppEvent[] = [];
  const sent: Sent[] = [];
  const copied: string[] = [];
  const desk = { send: (command: Command, sending?: Sending) => sent.push([command, sending]) > 0 };
  const clipboard = {
    writeText: async (text: string) => {
      if (text.includes("refused")) {
        throw new Error("denied");
      }
      copied.push(text);
    },
  };
  const tasks = new TaskListControl({
    desk,
    dispatch: (event) => events.push(event),
    clipboard,
  });
  const scrolled: number[] = [];
  tasks.attach({ scrollBy: (lines) => scrolled.push(lines) });
  return { tasks, events, sent, scrolled, copied };
}

/** A session's state with the task list selected, as `list` says. */
function selected(list: Partial<TaskList> = {}): AppState {
  return {
    ...INITIAL_STATE,
    place: { ...NOWHERE, workspace: "w1", session: "s1" },
    selected: "tasks",
    taskList: { ...NO_TASK_LIST, ...list },
  };
}

/** The keys `tasks` binds in `state`, with what the footer shows them by. */
function described(tasks: TaskListControl, state: AppState): [string, string | undefined][] {
  return tasks.keys(state).map(({ key, description }) => [key, description]);
}

/** The events pressing each of `keys` among `tasks`' keys in `state` dispatches. */
function press(tasks: TaskListControl, state: AppState, ...keys: string[]): void {
  for (const key of keys) {
    const binding = tasks.keys(state).find((each) => each.key === key);
    if (binding === undefined) {
      throw new Error(`Nothing binds ${key}.`);
    }
    binding.run();
  }
}

test("the selected list, following, binds enter alone; held, esc lets go", () => {
  const { tasks, events } = control();
  expect(described(tasks, selected())).toEqual([["enter", "Activate"]]);
  expect(described(tasks, selected({ following: "held" }))).toEqual([
    ["enter", "Activate"],
    ["esc", "Follow"],
  ]);
  press(tasks, selected({ following: "held" }), "enter", "esc");
  expect(events).toEqual([{ kind: "taskListEntered" }, { kind: "taskListEscaped" }]);
});

test("the active list moves, explains, narrows and leaves", () => {
  const { tasks, events } = control();
  const state = selected({ following: "held", focus: "active" });
  expect(described(tasks, state).filter(([, description]) => description)).toEqual([
    ["enter", "Edit"],
    ["a", "Accept"],
    ["x", "Remove"],
    ["f", "Why"],
    ["L", "Lanes"],
    ["esc", "Leave"],
  ]);
  press(tasks, state, "j", "down", "k", "up", "f", "L", "esc");
  expect(events).toEqual([
    { kind: "taskMoved", by: 1 },
    { kind: "taskMoved", by: 1 },
    { kind: "taskMoved", by: -1 },
    { kind: "taskMoved", by: -1 },
    { kind: "whyOpened" },
    { kind: "laneCycled" },
    { kind: "taskListEscaped" },
  ]);
});

test("the list binds nothing with another window selected", () => {
  expect(control().tasks.keys({ ...selected(), selected: "conversation" })).toEqual([]);
});

test("the why modal scrolls with j/k and closes with esc, until its scroller goes", () => {
  const { tasks, events, scrolled } = control();
  const state = {
    ...selected(),
    selected: "prompt" as const,
    why: { id: "4", task: { prompt: "x" } },
  };
  press(tasks, state, "j", "down", "k", "up", "esc");
  expect(scrolled).toEqual([1, 1, -1, -1]);
  expect(events).toEqual([{ kind: "whyClosed" }]);
  tasks.attach(null);
  press(tasks, state, "j", "k");
  expect(scrolled).toHaveLength(4);
});

test("y in the why modal copies why the task ended, as the TUI's, and a toast says so", async () => {
  const { tasks, events, copied } = control();
  const why = { id: "4", status: "error", task: { prompt: "x" }, reason: "boom" } as const;
  press(tasks, { ...selected(), why }, "y");
  await vi.waitFor(() => expect(copied).toEqual(["boom"]));
  expect(events).toEqual([
    { kind: "toastShown", toast: { message: "Copied 1 line", severity: "information" } },
  ]);
});

test("y in the why modal says why copying failed", async () => {
  const { tasks, events } = control();
  const why = { id: "4", status: "error", task: { prompt: "x" }, reason: "refused" } as const;
  press(tasks, { ...selected(), why }, "y");
  await vi.waitFor(() =>
    expect(events).toEqual([
      {
        kind: "toastShown",
        toast: { message: "Couldn't copy: Error: denied", severity: "warning" },
      },
    ]),
  );
});

test("a click selects the list, a row's highlights it, scrolling holds it, and why? explains it", () => {
  const { tasks, events } = control();
  tasks.select();
  tasks.click("12");
  tasks.hold();
  tasks.why("40");
  expect(events).toEqual([
    { kind: "windowSelected", window: "tasks" },
    { kind: "taskClicked", id: "12" },
    { kind: "taskListHeld" },
    { kind: "whyClicked", id: "40" },
  ]);
});

/** The state of `selected`, the active list holding draft 12 and running task 7, as `list` says. */
function holding(list: Partial<TaskList> = {}): AppState {
  const tasks = [
    { id: "12", status: "draft" as const, task: { prompt: "Draft it" } },
    { id: "7", status: "running" as const, task: { prompt: "Run it" } },
  ];
  const state = selected({ following: "held", focus: "active", ...list });
  return { ...state, conversation: { ...state.conversation, tasks } };
}

test("a on a draft accepts it, awaiting nothing, so a refusal shows in the conversation", () => {
  const { tasks, events, sent } = control();
  press(tasks, holding({ highlighted: "12" }), "a");
  expect(sent).toEqual([[{ type: "accept_task", task_id: "12" }, undefined]]);
  expect(events).toEqual([{ kind: "taskListNoted", note: null }]);
});

test("a does nothing on a task that isn't a draft, the + new task row, or no highlight", () => {
  const { tasks, events, sent } = control();
  press(tasks, holding({ highlighted: "7" }), "a");
  press(tasks, holding({ highlighted: NEW_TASK_ROW }), "a");
  press(tasks, holding(), "a");
  expect([sent, events]).toEqual([[], []]);
});

test("x removes the highlighted task, but nothing on the + new task row", () => {
  const { tasks, events, sent } = control();
  press(tasks, holding({ highlighted: "7" }), "x");
  press(tasks, holding({ highlighted: NEW_TASK_ROW }), "x");
  expect(sent.map(([command]) => command)).toEqual([{ type: "remove_task", task_id: "7" }]);
  expect(events).toEqual([{ kind: "taskListNoted", note: null }]);
});

test("enter edits the highlighted task, or a new one on the + new task row", () => {
  const { tasks, events } = control();
  press(tasks, holding({ highlighted: "12" }), "enter");
  press(tasks, holding({ highlighted: NEW_TASK_ROW }), "enter");
  press(tasks, holding(), "enter");
  expect(events).toEqual([
    { kind: "editorOpened", taskId: "12" },
    { kind: "editorOpened", taskId: null },
  ]);
});

test("the key the Accept buttons name is the one the active list binds to accept", () => {
  const { tasks } = control();
  const state = selected({ following: "held", focus: "active" });
  expect(described(tasks, state)).toContainEqual([ACCEPT_TASK_KEY, "Accept"]);
});
