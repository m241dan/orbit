import type { AppEvent, AppState } from "../state/app";
import { INITIAL_STATE } from "../state/app";
import { NOWHERE } from "../state/place";
import { NEW_TASK_ROW, NO_TASK_LIST, type TaskList } from "../state/taskList";
import type { Sent } from "../testing/control";
import type { Binding } from "./bindings";
import type { Command, Sending } from "./desk";
import { ACCEPT_TASK_KEY, TaskListControl } from "./task-keys";

type Bindings = (state: AppState) => Binding[];

interface Controlled {
  tasks: TaskListControl;
  events: AppEvent[];
  sent: Sent[];
  scrolled: number[];
  copied: string[];
  keys: (state: AppState) => Binding[];
  press: (state: AppState, ...keys: string[]) => void;
}

function control(): Controlled {
  const shown = { state: INITIAL_STATE };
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
    read: () => shown.state,
  });
  const scrolled: number[] = [];
  tasks.attach({ scrollBy: (lines) => scrolled.push(lines) });
  const keys = (state: AppState) => {
    shown.state = state;
    return tasks.keys();
  };
  const press = (state: AppState, ...pressed: string[]) => {
    for (const key of pressed) {
      const binding = keys(state).find((each) => each.key === key);
      if (binding === undefined) {
        throw new Error(`Nothing binds ${key}.`);
      }
      binding.run();
    }
  };
  return { tasks, events, sent, scrolled, copied, keys, press };
}

function buildViewed(list: Partial<TaskList> = {}): AppState {
  return {
    ...INITIAL_STATE,
    place: { ...NOWHERE, workspace: "w1", session: "s1" },
    taskList: { ...NO_TASK_LIST, ...list },
  };
}

function described(keys: Bindings, state: AppState): [string, string | undefined][] {
  return keys(state).map(({ key, description }) => [key, description]);
}

test("the list binds nothing while following, or held on no row", () => {
  const { keys } = control();
  expect(keys(buildViewed({ highlighted: "12" }))).toEqual([]);
  expect(keys(buildViewed({ following: "picked" }))).toEqual([]);
});

test("a held list the hidden sidebar, the Checks tab or the open detail pane hides binds nothing", () => {
  const { keys } = control();
  const state = buildViewed({ following: "picked", highlighted: "12" });
  expect(keys({ ...state, sidebar: "hidden" })).toEqual([]);
  expect(keys({ ...state, panelView: "checks" })).toEqual([]);
  expect(keys({ ...state, detail: { kind: "open", note: null } })).toEqual([]);
});

test("the list held on a row moves, explains, narrows and lets go", () => {
  const { events, press, keys } = control();
  const state = buildViewed({ following: "picked", highlighted: "12" });
  expect(described(keys, state).filter(([, description]) => description)).toEqual([
    ["enter", "Edit"],
    ["a", "Accept"],
    ["x", "Remove"],
    ["f", "Why"],
    ["L", "Lanes"],
    ["esc", "Follow"],
  ]);
  press(state, "j", "down", "k", "up", "f", "L", "esc");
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

test("the why modal scrolls with j/k and closes with esc, until its scroller goes", () => {
  const { tasks, events, scrolled, press } = control();
  const state = { ...buildViewed(), why: { id: "4", task: { prompt: "x" } } };
  press(state, "j", "down", "k", "up", "esc");
  expect(scrolled).toEqual([1, 1, -1, -1]);
  expect(events).toEqual([{ kind: "whyClosed" }]);
  tasks.attach(null);
  press(state, "j", "k");
  expect(scrolled).toHaveLength(4);
});

test("y in the why modal copies why the task ended, and a toast says so", async () => {
  const { events, copied, press } = control();
  const why = { id: "4", status: "error", task: { prompt: "x" }, reason: "boom" } as const;
  press({ ...buildViewed(), why }, "y");
  await vi.waitFor(() => expect(copied).toEqual(["boom"]));
  expect(events).toEqual([
    { kind: "toastShown", toast: { message: "Copied 1 line", severity: "information" } },
  ]);
});

test("y in the why modal says why copying failed", async () => {
  const { events, press } = control();
  const why = { id: "4", status: "error", task: { prompt: "x" }, reason: "refused" } as const;
  press({ ...buildViewed(), why }, "y");
  await vi.waitFor(() =>
    expect(events).toEqual([
      {
        kind: "toastShown",
        toast: { message: "Couldn't copy: Error: denied", severity: "warning" },
      },
    ]),
  );
});

test("a row's click highlights it, scrolling holds it, and why? explains it", () => {
  const { tasks, events } = control();
  tasks.click("12");
  tasks.hold();
  tasks.why("40");
  expect(events).toEqual([
    { kind: "taskClicked", id: "12" },
    { kind: "taskListHeld" },
    { kind: "whyClicked", id: "40" },
  ]);
});

function holding(list: Partial<TaskList>): AppState {
  const tasks = [
    { id: "12", status: "draft" as const, task: { prompt: "Draft it" } },
    { id: "7", status: "running" as const, task: { prompt: "Run it" } },
  ];
  const state = buildViewed({ following: "picked", ...list });
  return { ...state, conversation: { ...state.conversation, tasks } };
}

test("a on a draft accepts it, awaiting nothing, so a refusal shows in the conversation", () => {
  const { events, sent, press } = control();
  press(holding({ highlighted: "12" }), "a");
  expect(sent).toEqual([[{ type: "accept_task", task_id: "12" }, undefined]]);
  expect(events).toEqual([{ kind: "taskListNoted", note: null }]);
});

test("a does nothing on a task that isn't a draft, or the + new task row", () => {
  const { events, sent, press } = control();
  press(holding({ highlighted: "7" }), "a");
  press(holding({ highlighted: NEW_TASK_ROW }), "a");
  expect([sent, events]).toEqual([[], []]);
});

test("x removes the highlighted task, but nothing on the + new task row", () => {
  const { events, sent, press } = control();
  press(holding({ highlighted: "7" }), "x");
  press(holding({ highlighted: NEW_TASK_ROW }), "x");
  expect(sent.map(([command]) => command)).toEqual([{ type: "remove_task", task_id: "7" }]);
  expect(events).toEqual([{ kind: "taskListNoted", note: null }]);
});

test("enter edits the highlighted task, or a new one on the + new task row", () => {
  const { events, press } = control();
  press(holding({ highlighted: "12" }), "enter");
  press(holding({ highlighted: NEW_TASK_ROW }), "enter");
  expect(events).toEqual([
    { kind: "editorOpened", taskId: "12" },
    { kind: "editorOpened", taskId: null },
  ]);
});

test("the key the Accept buttons name is the one the held list binds to accept", () => {
  const { keys } = control();
  const state = buildViewed({ following: "picked", highlighted: "12" });
  expect(described(keys, state)).toContainEqual([ACCEPT_TASK_KEY, "Accept"]);
});

test("a task loads from the session shown, and in none asks for nothing", () => {
  const { tasks, keys, sent, events } = control();
  tasks.load("7");
  expect(sent).toEqual([]);

  keys(buildViewed());
  tasks.load("7");

  const [command, sending] = sent[0] as Sent;
  expect(command).toEqual({ type: "show_task", session: "s1", task: "7" });
  sending?.why?.("Gone.");
  expect(events).toEqual([{ kind: "taskLoadRefused", taskId: "7", why: "Gone." }]);
});
