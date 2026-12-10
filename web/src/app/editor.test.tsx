/** Accepting, removing, adding and editing tasks in the app: the task list's keys and menus, and the editor. */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import type { CommandEnvelope, TaskState } from "../protocol";
import { type FakeSocket, fakeDeps } from "../testing/fakes";
import { TASK_SKILLS_HELP } from "../view/taskEditor";
import type { TaskStatus } from "../view/tasks";
import { App } from "./App";
import { startLink } from "./connect";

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
  task("9", "Fix the parser", "running"),
  task("12", "Tidy the docs\n\nEvery page.", "draft", {
    task: { prompt: "Tidy the docs\n\nEvery page.", skills: ["python"] },
  }),
];

const AGENTS = [
  { name: "planner", label: "Planner", conversational: true, lane: "planner" },
  { name: "coder", label: "Coder", conversational: false },
  {
    name: "reviewer",
    label: "Reviewer",
    conversational: false,
    lane: "review",
    model: "sonnet",
    workspace_level: "read",
    web: true,
    effort: "high",
  },
];

/** The app over fake sockets, shown the Snapshot of s1 on w1 listing `tasks`. */
function viewing(tasks: readonly TaskState[] = TASKS): Socket {
  const fakes = fakeDeps();
  const start = () =>
    startLink({ url: "wss://cp/", version: "1.2" }, "ws://localhost/ws", fakes.deps, () => "h1");
  let made = 0;
  const newId = () => {
    made += 1;
    return `c${made}`;
  };
  render(<App startLink={start} clock={fakes.clock} newId={newId} />);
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
          agents: AGENTS,
        },
      ],
    },
    null,
  );
  press("Enter");
  press("Enter");
  receive(socket, {
    type: "snapshot",
    session: { id: "s1", name: "today" },
    agents: [],
    busy: {},
    tasks,
    steps: [],
    settings: { model: "opus", workspace_level: "none", web: false, effort: "max" },
    model_choices: ["opus", "sonnet"],
    model_ids: { opus: "claude-opus-5-5", sonnet: "claude-sonnet-5-5" },
  });
  return socket;
}

/** Press the key `key` on `target`, with `ctrl` held if asked. */
function press(key: string, ctrl = false, target: Element | Document = document): void {
  act(() => {
    fireEvent.keyDown(target, { key, ctrlKey: ctrl, code: `Key${key.toUpperCase()}` });
  });
}

/** The task list. */
function taskList(): HTMLElement {
  return screen.getByRole("region", { name: /^Task list/ });
}

/** The row of the task `id`. */
function row(id: string): HTMLElement {
  return taskList().querySelector(`[data-task="${id}"]`) as HTMLElement;
}

/** The `New task` row's button. */
function newTaskRow(): HTMLElement {
  return within(taskList()).getByRole("button", { name: "New task" });
}

/** The commands of the type `type` the app sent on `socket`. */
function listSent(socket: Socket, type: string): CommandEnvelope[] {
  return socket()
    .commands()
    .filter((envelope) => envelope.payload.type === type);
}

/** The task editor, if it's open. */
function editor(): HTMLElement | null {
  return screen.queryByRole("dialog", { name: /^(New task|Edit task \d+)$/ });
}

/** The radio button checked in the editor's segmented picker titled `legend`. */
function checked(legend: string): string | undefined {
  const group = within(editor() as HTMLElement).getByRole("radiogroup", { name: legend });
  const radio = within(group)
    .getAllByRole("radio")
    .find((each) => (each as HTMLInputElement).checked);
  return radio?.closest("label")?.textContent ?? undefined;
}

/** The editor's model select. */
function findModelSelect(): HTMLSelectElement {
  return field("Model") as unknown as HTMLSelectElement;
}

/** The option the editor's model select lists as picked, and what the select shows of it. */
function readPickedModel(): string[] {
  const shown = findModelSelect().parentElement as HTMLElement;
  return ["option:checked", ".model-face"].map(
    (selector) => shown.querySelector(selector)?.textContent ?? "",
  );
}

/** Pick the model `model` in the editor's model select, the default for an empty one. */
function pickModel(model: string): void {
  fireEvent.change(findModelSelect(), { target: { value: model } });
}

/** The editor's text field labelled `label`. */
function field(label: string): HTMLInputElement {
  return within(editor() as HTMLElement).getByLabelText(label) as HTMLInputElement;
}

/**
 * Highlight the row of the task `id`, selecting and activating the list: a click on it, after
 * `esc` leaves the list if it's active, as a click on the active list edits the row.
 */
function highlight(id: string): void {
  if (taskList().classList.contains("active")) {
    press("Escape");
  }
  act(() => {
    fireEvent.click(id === "+" ? newTaskRow() : row(id));
  });
}

/** The conversation's error entries' texts. */
function listErrorEntries(): string[] {
  return [...document.querySelectorAll(".notice.error")].map((entry) => entry.textContent ?? "");
}

test("a on draft 12 sends AcceptTask for 12; a on a task that isn't a draft sends nothing", () => {
  const socket = viewing();
  highlight("7");
  press("a");
  highlight("12");
  press("a");
  expect(listSent(socket, "accept_task").map((each) => each.payload)).toEqual([
    { type: "accept_task", task_id: "12" },
  ]);
});

test("a draft's Accept button sends what a sends, and only a draft's row has one", () => {
  const socket = viewing();
  highlight("12");
  press("a");
  const accept = within(row("12")).getByRole("button", { name: "Accept" });
  expect(accept.getAttribute("title")).toBe("Accept (a)");
  act(() => {
    fireEvent.click(accept);
  });
  const [byKey, byButton] = listSent(socket, "accept_task").map((each) => each.payload);
  expect(byButton).toEqual(byKey);
  expect(byKey).toEqual({ type: "accept_task", task_id: "12" });
  expect(within(row("7")).queryByRole("button", { name: "Accept" })).toBeNull();
});

test("x on task 7 sends RemoveTask for 7, with no confirm, and a refusal shows in the conversation", () => {
  const socket = viewing();
  highlight("7");
  press("x");
  const [removed] = listSent(socket, "remove_task");
  expect(removed?.payload).toEqual({ type: "remove_task", task_id: "7" });
  receive(
    socket,
    {
      type: "command_refused",
      command_id: removed?.command_id,
      code: "busy",
      message: "Task 7 is running.",
    },
    null,
  );
  expect(listErrorEntries()).toEqual(["Task 7 is running."]);
  expect(within(taskList()).queryByRole("status")).toBeNull();
});

test("the list ends with New task, which j reaches and enter opens a new task's editor on", () => {
  viewing();
  highlight("12");
  press("j");
  expect(newTaskRow().getAttribute("aria-current")).toBe("true");
  press("Enter");
  expect(screen.getByRole("dialog", { name: "New task" })).toBeTruthy();
});

test("a new task's editor starts with the planner's settings, effort unset, its title focused", () => {
  viewing();
  highlight("+");
  press("Enter");
  expect(document.activeElement).toBe(field("Title"));
  expect([field("Title").value, field("Prompt").value, field("Skills").value]).toEqual([
    "",
    "",
    "",
  ]);
  expect(checked("Role")).toBe("Coder · work");
  expect(readPickedModel()).toEqual(["opus  claude-opus-5-5", "opusclaude-opus-5-5"]);
  expect(checked("Tool access")).toBe("none");
  expect((field("Web access") as HTMLInputElement).checked).toBe(false);
  expect(checked("Effort")).toBe("unset");
  expect([...findModelSelect().options].map((option) => option.textContent)).toEqual([
    "default",
    "opus  claude-opus-5-5",
    "sonnet  claude-sonnet-5-5",
  ]);
});

test("picking the role reviewer brings its defaults, but a setting picked in this edit", () => {
  viewing();
  highlight("+");
  press("Enter");
  const box = editor() as HTMLElement;
  act(() => {
    fireEvent.click(within(box).getByLabelText("high"));
  });
  act(() => {
    fireEvent.click(within(box).getByLabelText("Reviewer · review"));
  });
  expect(checked("Role")).toBe("Reviewer · review");
  expect(readPickedModel()[0]).toBe("sonnet  claude-sonnet-5-5");
  expect(checked("Tool access")).toBe("read");
  expect((field("Web access") as HTMLInputElement).checked).toBe(true);
  act(() => {
    fireEvent.click(within(box).getByLabelText("low"));
  });
  act(() => {
    fireEvent.click(within(box).getByLabelText("Coder · work"));
  });
  expect(checked("Effort")).toBe("low");
  expect(readPickedModel()).toEqual(["default", "default"]);
  act(() => {
    pickModel("opus");
  });
  act(() => {
    pickModel("");
    fireEvent.click(within(box).getByLabelText("unset"));
  });
  expect([readPickedModel()[0], checked("Effort")]).toEqual(["default", "unset"]);
});

test("saving sends AddTask with the fields, and the editor closes once it's accepted", () => {
  const socket = viewing();
  highlight("+");
  press("Enter");
  const box = editor() as HTMLElement;
  act(() => {
    fireEvent.change(field("Title"), { target: { value: "Audit the parser" } });
    fireEvent.change(field("Prompt"), { target: { value: "Look for\ncommas." } });
    fireEvent.change(field("Skills"), { target: { value: "python, layers" } });
    pickModel("sonnet");
    fireEvent.click(within(box).getByLabelText("write"));
    fireEvent.click(field("Web access"));
    fireEvent.click(within(box).getByLabelText("medium"));
  });
  press("Enter", false, field("Prompt"));
  expect(listSent(socket, "add_task")).toEqual([]);
  press("Enter", false, field("Skills"));
  const save = within(box).getByRole("button", { name: "Save" });
  expect(save.getAttribute("aria-disabled")).toBe("true");
  press("Enter", false, field("Skills"));
  press("s", true);
  act(() => {
    fireEvent.click(save);
  });
  expect(listSent(socket, "add_task")).toHaveLength(1);
  const [added] = listSent(socket, "add_task");
  expect(added).toMatchObject({ workspace: "w1", session: "s1" });
  expect(added?.payload).toEqual({
    type: "add_task",
    task: {
      prompt: "Audit the parser\n\nLook for\ncommas.",
      role: "coder",
      settings: { model: "sonnet", workspace_level: "write", web: true, effort: "medium" },
      skills: ["python", "layers"],
    },
  });
  expect(editor()).not.toBeNull();
  receive(socket, { type: "command_accepted", command_id: added?.command_id }, null);
  expect(editor()).toBeNull();
});

test("a refused save keeps the editor open with the reason, and saving again clears it", () => {
  const socket = viewing();
  highlight("+");
  press("Enter");
  press("s", true);
  expect(within(editor() as HTMLElement).getByRole("alert").textContent).toBe(
    "A task needs a title.",
  );
  act(() => {
    fireEvent.change(field("Title"), { target: { value: "Go" } });
  });
  act(() => {
    fireEvent.click(within(editor() as HTMLElement).getByRole("button", { name: "Save" }));
  });
  expect(within(editor() as HTMLElement).queryByRole("alert")).toBeNull();
  const [added] = listSent(socket, "add_task");
  receive(
    socket,
    {
      type: "command_refused",
      command_id: added?.command_id,
      code: "invalid",
      message: "Task skills names pyton, which isn't a skill.",
    },
    null,
  );
  expect(within(editor() as HTMLElement).getByRole("alert").textContent).toBe(
    "Task skills names pyton, which isn't a skill.",
  );
  const save = within(editor() as HTMLElement).getByRole("button", { name: "Save" });
  expect(save.getAttribute("aria-disabled")).toBe("false");
  act(() => {
    fireEvent.click(save);
  });
  expect(listSent(socket, "add_task")).toHaveLength(2);
});

test("editing task 12 starts from it and sends EditTask for 12", () => {
  const socket = viewing();
  highlight("12");
  press("Enter");
  expect(screen.getByRole("dialog", { name: "Edit task 12" })).toBeTruthy();
  expect(within(editor() as HTMLElement).getByText("Draft")).toBeTruthy();
  expect([field("Title").value, field("Prompt").value, field("Skills").value]).toEqual([
    "Tidy the docs",
    "Every page.",
    "python",
  ]);
  press("Enter", false, field("Title"));
  expect(listSent(socket, "edit_task").map((each) => each.payload)).toEqual([
    {
      type: "edit_task",
      task_id: "12",
      task: {
        prompt: "Tidy the docs\n\nEvery page.",
        role: "coder",
        settings: { model: null, workspace_level: "read", web: true, effort: null },
        skills: ["python"],
      },
    },
  ]);
});

test("editing a task whose model isn't offered shows it picked, listed last, and keeps it", () => {
  const socket = viewing([
    task("14", "Port it", "draft", { task: { prompt: "Port it", settings: { model: "gone" } } }),
  ]);
  highlight("14");
  press("Enter");
  expect(readPickedModel()).toEqual(["gone", "gone"]);
  expect([...findModelSelect().options].at(-1)?.textContent).toBe("gone");
  press("s", true);
  const [edited] = listSent(socket, "edit_task");
  expect(edited?.payload).toMatchObject({ task: { settings: { model: "gone" } } });
});

test("the Skills field is described by its help line", () => {
  viewing();
  highlight("+");
  press("Enter");
  const described = field("Skills").getAttribute("aria-describedby") ?? "";
  expect(document.getElementById(described)?.textContent).toBe(TASK_SKILLS_HELP);
});

test("a running task's edit is refused with edits.py's message, sending nothing", () => {
  const socket = viewing();
  highlight("9");
  press("Enter");
  expect(editor()).toBeNull();
  expect(within(taskList()).getByRole("status").textContent).toBe(
    "Task '9' can't be edited while it runs.",
  );
  expect(listSent(socket, "edit_task")).toEqual([]);
});

test("a task that starts running while it's edited is refused on save, sending nothing", () => {
  const socket = viewing();
  highlight("12");
  press("Enter");
  receive(socket, { type: "task_changed", task: task("12", "Tidy the docs", "running") });
  press("s", true);
  expect(within(editor() as HTMLElement).getByRole("alert").textContent).toBe(
    "Task '12' can't be edited while it runs.",
  );
  expect(listSent(socket, "edit_task")).toEqual([]);
});

test("with the task editor open, ? opens nothing", () => {
  viewing();
  highlight("+");
  press("Enter");

  act(() => {
    fireEvent.keyDown(document.body, { key: "?", shiftKey: true });
  });

  expect(editor()).not.toBeNull();
  expect(screen.queryByRole("dialog", { name: "Keyboard shortcuts" })).toBeNull();
});

test("esc or Cancel closes the editor without sending", () => {
  const socket = viewing();
  highlight("+");
  press("Enter");
  press("Escape", false, field("Title"));
  expect(editor()).toBeNull();
  highlight("+");
  press("Enter");
  act(() => {
    fireEvent.click(within(editor() as HTMLElement).getByRole("button", { name: "Cancel" }));
  });
  expect(editor()).toBeNull();
  expect(listSent(socket, "add_task")).toEqual([]);
});

test("tab on Save wraps round to the title, and shift+tab on the title to Save", () => {
  viewing();
  highlight("+");
  press("Enter");
  const save = within(editor() as HTMLElement).getByRole("button", { name: "Save" });
  act(() => {
    fireEvent.keyDown(field("Title"), { key: "Tab", shiftKey: true });
  });
  expect(document.activeElement).toBe(save);
  act(() => {
    fireEvent.keyDown(save, { key: "Tab" });
  });
  expect(document.activeElement).toBe(field("Title"));
  const event = fireEvent.keyDown(field("Prompt"), { key: "Tab" });
  expect(event).toBe(true);
  press("Enter", false, save);
  press("x", false, field("Title"));
  expect(editor()).not.toBeNull();
});

test("while a save is pending, Save keeps focus and shift+tab on the title still wraps to it", () => {
  const socket = viewing();
  highlight("+");
  press("Enter");
  act(() => {
    fireEvent.change(field("Title"), { target: { value: "Go" } });
  });
  const save = within(editor() as HTMLElement).getByRole("button", { name: "Save" });
  act(() => {
    save.focus();
    fireEvent.click(save);
  });
  expect(save.getAttribute("aria-disabled")).toBe("true");
  expect(document.activeElement).toBe(save);
  act(() => {
    fireEvent.click(save);
  });
  press("Enter", false, save);
  expect(listSent(socket, "add_task")).toHaveLength(1);
  expect(document.activeElement).toBe(save);
  act(() => {
    field("Title").focus();
    fireEvent.keyDown(field("Title"), { key: "Tab", shiftKey: true });
  });
  expect(document.activeElement).toBe(save);
});

test("an enter an input method composes with doesn't save", () => {
  const socket = viewing();
  highlight("+");
  press("Enter");
  act(() => {
    fireEvent.change(field("Title"), { target: { value: "Go" } });
    fireEvent.keyDown(field("Title"), { key: "Enter", keyCode: 229 });
  });
  expect(listSent(socket, "add_task")).toEqual([]);
});

test("a click on a row of the active list edits it, and on the New task row a new task", () => {
  viewing();
  highlight("7");
  expect(editor()).toBeNull();
  act(() => {
    fireEvent.click(row("12"));
  });
  expect(screen.getByRole("dialog", { name: "Edit task 12" })).toBeTruthy();
  press("Escape");
  act(() => {
    fireEvent.click(newTaskRow());
  });
  expect(screen.getByRole("dialog", { name: "New task" })).toBeTruthy();
  press("Escape");
  act(() => {
    fireEvent.click(taskList().querySelector("h2") as HTMLElement);
  });
  expect(editor()).toBeNull();
});

test("each row's menu accepts, removes and edits its task, one menu open at a time", () => {
  const socket = viewing();
  const menu = (id: string) =>
    within(taskList()).getByRole("button", { name: `Actions for task ${id}` });
  act(() => {
    fireEvent.click(menu("7"));
  });
  expect(menu("7").getAttribute("aria-expanded")).toBe("true");
  const items = within(within(taskList()).getByRole("menu", { name: "Task 7" })).getAllByRole(
    "menuitem",
  );
  expect(items.map((item) => [item.textContent, (item as HTMLButtonElement).disabled])).toEqual([
    ["Accept", true],
    ["Remove", false],
    ["Edit", false],
  ]);
  act(() => {
    fireEvent.click(menu("12"));
  });
  expect(within(taskList()).queryByRole("menu", { name: "Task 7" })).toBeNull();
  act(() => {
    fireEvent.click(within(taskList()).getByRole("menuitem", { name: "Accept" }));
  });
  expect(within(taskList()).queryByRole("menu")).toBeNull();
  act(() => {
    fireEvent.click(menu("12"));
  });
  act(() => {
    fireEvent.click(menu("12"));
  });
  expect(within(taskList()).queryByRole("menu")).toBeNull();
  act(() => {
    fireEvent.click(menu("7"));
  });
  act(() => {
    fireEvent.click(within(taskList()).getByRole("menuitem", { name: "Remove" }));
  });
  act(() => {
    fireEvent.click(menu("12"));
  });
  act(() => {
    fireEvent.click(within(taskList()).getByRole("menuitem", { name: "Edit" }));
  });
  expect(screen.getByRole("dialog", { name: "Edit task 12" })).toBeTruthy();
  expect(listSent(socket, "accept_task").map((each) => each.payload)).toEqual([
    { type: "accept_task", task_id: "12" },
  ]);
  expect(listSent(socket, "remove_task").map((each) => each.payload)).toEqual([
    { type: "remove_task", task_id: "7" },
  ]);
});

test("a task added shows once the control plane sends it", () => {
  const socket = viewing([]);
  receive(socket, { type: "tasks_changed", tasks: [task("13", "Audit it", "pending")] });
  expect(row("13").textContent).toContain("13 Audit it");
});

/** The Tool access picker's radio group in the editor. */
function findToolAccess(): HTMLElement {
  return within(editor() as HTMLElement).getByRole("radiogroup", { name: "Tool access" });
}

test("tool access offers its short labels, the level picked described on the help line under it", () => {
  viewing();
  highlight("+");
  press("Enter");
  const group = findToolAccess();
  expect(
    within(group)
      .getAllByRole("radio")
      .map((radio) => radio.closest("label")?.textContent),
  ).toEqual(["none", "read", "write", "shell"]);
  const help = () => document.getElementById(group.getAttribute("aria-describedby") ?? "");
  expect(help()?.textContent).toBe("none: orbit's tools only");

  act(() => {
    fireEvent.click(within(group).getByLabelText("shell"));
  });

  expect(checked("Tool access")).toBe("shell");
  expect(help()?.textContent).toBe("shell: also run commands");
});

test("the editor's hint shows its keys as badges", () => {
  viewing();
  highlight("+");
  press("Enter");
  const hint = (editor() as HTMLElement).querySelector(".dialog-foot .hint") as HTMLElement;

  expect(hint.textContent).toBe(
    "tab/shift+tab move · arrows pick · enter/ctrl+s save · esc cancel",
  );
  expect([...hint.querySelectorAll("kbd")].map((key) => key.textContent)).toEqual([
    "tab",
    "shift+tab",
    "arrows",
    "enter",
    "ctrl+s",
    "esc",
  ]);
});
