/** The task list's controller, apart from the app. */

import type { AppEvent, AppState } from "../state/app";
import { INITIAL_STATE } from "../state/app";
import { NOWHERE } from "../state/place";
import { NO_TASK_LIST, type TaskList } from "../state/taskList";
import { TaskListControl } from "./task-keys";

/** A controller recording what it dispatches and what it asks its scroller to scroll by. */
function control(): { tasks: TaskListControl; events: AppEvent[]; scrolled: number[] } {
  const events: AppEvent[] = [];
  const tasks = new TaskListControl((event) => events.push(event));
  const scrolled: number[] = [];
  tasks.attach({ scrollBy: (lines) => scrolled.push(lines) });
  return { tasks, events, scrolled };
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

test.each<[string, AppState]>([
  ["another window selected", { ...selected(), selected: "conversation" }],
  ["no session viewed", { ...selected(), place: NOWHERE }],
  ["a picker open", { ...selected(), picker: { kind: "open", highlighted: 0, note: null } }],
])("the list binds nothing with %s", (_, state) => {
  expect(control().tasks.keys(state)).toEqual([]);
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

test("a click selects the list, a row's highlights it, and scrolling holds it", () => {
  const { tasks, events } = control();
  tasks.select();
  tasks.click("12");
  tasks.hold();
  expect(events).toEqual([
    { kind: "windowSelected", window: "tasks" },
    { kind: "taskClicked", id: "12" },
    { kind: "taskListHeld" },
  ]);
});
