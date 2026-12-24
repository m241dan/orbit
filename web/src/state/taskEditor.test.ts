import type { AgentEntry, TaskState } from "../protocol";
import { attachTo, receive, reduceAll } from "../testing/state";
import type { TaskStatus } from "../view/tasks";
import { type AppEvent, type AppState, decideEditorSave, INITIAL_STATE } from "./app";
import { decideSave, openTaskEditor, type TaskEditor } from "./taskEditor";

const AGENTS: AgentEntry[] = [
  { name: "planner", label: "Planner", conversational: true, lane: "planner" },
  { name: "reporter", label: "Reporter", conversational: true, lane: "reporter" },
  { name: "helper", label: "Helper", conversational: true, lane: "helper" },
  { name: "coder", label: "Coder", conversational: false, workspace_level: "shell" },
  {
    name: "reviewer",
    label: "Reviewer",
    conversational: false,
    lane: "review",
    model: "opus",
    workspace_level: "read",
    web: false,
    effort: "high",
  },
];

function task(id: string, status: TaskStatus, extra: Partial<TaskState> = {}): TaskState {
  return { id, status, task: { prompt: `Task ${id}` }, ...extra };
}

const TASKS = [
  task("7", "running"),
  task("12", "draft", {
    task: {
      prompt: "Fix the parser\n\nIt drops commas.",
      role: "reviewer",
      skills: ["python", "layers"],
      settings: { model: "sonnet", workspace_level: "write", web: false, effort: "low" },
    },
  }),
  task("40", "pending", { queued_as: "review" }),
];

function attachSession(extra: object = {}): AppState {
  const catalog = {
    type: "catalog",
    agents: [],
    lanes: [],
    triggers: [],
    workspaces: [
      { id: "w1", label: "w1", agents: AGENTS, sessions: [{ id: "s1", name: "s1", active: true }] },
    ],
  };
  const snapshot = {
    type: "snapshot",
    session: { id: "s1", name: "s1" },
    tasks: TASKS,
    settings: { model: "opus", workspace_level: "shell", effort: "max" },
    role_settings: { reporter: { model: "fast" } },
    model_choices: ["opus", "sonnet"],
    model_ids: { opus: "claude-opus-5-5" },
    ...extra,
  };
  return reduceAll(
    INITIAL_STATE,
    ...attachTo(receive(snapshot), { catalog: receive(catalog, { session: null }) }),
  );
}

function editorIn(state: AppState): TaskEditor {
  if (state.editor === null) {
    throw new Error("No editor is open.");
  }
  return state.editor;
}

const NEW: AppEvent = { kind: "editorOpened", taskId: null };

test("a new task starts blank, as the coder, with the planner's settings but effort unset", () => {
  const state = reduceAll(attachSession(), NEW);
  expect(state.editor).toEqual({
    opening: 1,
    taskId: null,
    title: "",
    body: "",
    skills: "",
    role: "coder",
    settings: { model: "opus", workspace_level: "shell", web: true, effort: null },
    picked: [],
    note: null,
    stage: "editing",
  });
  expect([state.modelChoices, state.modelIds]).toEqual([
    ["opus", "sonnet"],
    { opus: "claude-opus-5-5" },
  ]);
});

test("a new task takes the settings of the conversational role whose tab is shown", () => {
  const state = reduceAll(attachSession(), { kind: "tabShown", key: "reporter" }, NEW);
  expect(editorIn(state).settings.model).toBe("fast");
});

test("a new task takes the planner's settings when the shown tab's role has none reported", () => {
  const state = reduceAll(attachSession(), { kind: "tabShown", key: "helper" }, NEW);
  expect(editorIn(state).settings.model).toBe("opus");
});

test("editing a task starts from its prompt, role, skills and settings", () => {
  const state = reduceAll(attachSession(), { kind: "editorOpened", taskId: "12" });
  expect(editorIn(state)).toMatchObject({
    taskId: "12",
    title: "Fix the parser",
    body: "It drops commas.",
    skills: "python, layers",
    role: "reviewer",
    settings: { model: "sonnet", workspace_level: "write", web: false, effort: "low" },
  });
  const plain = reduceAll(attachSession(), { kind: "editorOpened", taskId: "7" });
  expect(plain.editor).toBeNull();
});

test("a task left out of the list opens nothing", () => {
  const state = attachSession();
  expect(reduceAll(state, { kind: "editorOpened", taskId: "99" })).toBe(state);
});

test("a running task or a review orbit queued isn't edited, the list saying why", () => {
  const running = reduceAll(attachSession(), { kind: "editorOpened", taskId: "7" });
  expect(running.editor).toBeNull();
  expect(running.taskList.note).toBe("Task '7' can't be edited while it runs.");
  const review = reduceAll(attachSession(), { kind: "editorOpened", taskId: "40" });
  expect(review.taskList.note).toBe("Reviews can't be edited; remove it instead.");
  expect(reduceAll(running, NEW).taskList.note).toBeNull();
});

test("a task with no role, settings or skills edits as the coder's defaults", () => {
  const editor = openTaskEditor(3, "1", { prompt: "Go" }, null);
  expect(editor).toMatchObject({ role: "coder", skills: "", title: "Go", body: "" });
  expect(editor.settings).toEqual({
    model: null,
    workspace_level: "read",
    web: true,
    effort: null,
  });
});

test("typing fills the title, the prompt's body and the skills", () => {
  const state = reduceAll(
    attachSession(),
    NEW,
    { kind: "editorTyped", field: "title", text: "Audit it " },
    { kind: "editorTyped", field: "body", text: "\n\nCarefully.\n" },
    { kind: "editorTyped", field: "skills", text: "python, python , layers" },
  );
  expect(decideSave(editorIn(state), [])).toMatchObject({
    kind: "send",
    command: {
      type: "add_task",
      task: {
        prompt: "Audit it\n\nCarefully.",
        role: "coder",
        settings: { model: "opus", workspace_level: "shell", web: true, effort: null },
        skills: ["python", "layers"],
      },
    },
  });
});

test("picking a role brings its defaults, but those picked in this edit", () => {
  const reviewer = reduceAll(attachSession(), NEW, { kind: "editorRolePicked", role: "reviewer" });
  expect(editorIn(reviewer)).toMatchObject({
    role: "reviewer",
    settings: { model: "opus", workspace_level: "read", web: false, effort: "high" },
  });
  const picked = reduceAll(
    attachSession(),
    NEW,
    { kind: "editorSettingPicked", pick: { field: "model", value: "sonnet" } },
    { kind: "editorSettingPicked", pick: { field: "effort", value: "low" } },
    { kind: "editorSettingPicked", pick: { field: "model", value: null } },
    { kind: "editorRolePicked", role: "reviewer" },
  );
  expect(editorIn(picked)).toMatchObject({
    picked: ["model", "effort"],
    settings: { model: null, workspace_level: "read", web: false, effort: "low" },
  });
});

test("a refusal for a closed editor shows under the task list", () => {
  const sent = reduceAll(attachSession(), NEW, { kind: "editorSent", opening: 1 });
  const closed = reduceAll(sent, "editorClosed");
  const refused = reduceAll(closed, { kind: "editorNoted", opening: 1, note: "No such skill." });
  expect(refused.taskList.note).toBe("No such skill.");
  expect(refused.editor).toBeNull();
});

test("a refusal for an editor a snapshot closed shows under the task list", () => {
  const sent = reduceAll(attachSession(), NEW, { kind: "editorSent", opening: 1 });
  const snapped = reduceAll(
    sent,
    receive({ type: "snapshot", session: { id: "s1", name: "s1" }, tasks: TASKS }),
  );
  expect(snapped.editor).toBeNull();
  const refused = reduceAll(snapped, { kind: "editorNoted", opening: 1, note: "Busy." });
  expect(refused.taskList.note).toBe("Busy.");
});

test("an older opening's refusal leaves a newer editor's note alone and shows under the task list", () => {
  const second = reduceAll(
    attachSession(),
    NEW,
    { kind: "editorSent", opening: 1 },
    "editorClosed",
    NEW,
  );
  const refused = reduceAll(second, { kind: "editorNoted", opening: 1, note: "No such skill." });
  expect(editorIn(refused)).toBe(editorIn(second));
  expect(refused.taskList.note).toBe("No such skill.");
});

test("clearing the note of a closed editor changes nothing", () => {
  const closed = reduceAll(attachSession(), NEW, "editorClosed");
  expect(reduceAll(closed, { kind: "editorNoted", opening: 1, note: null })).toBe(closed);
});

test("a conversational role or one not listed isn't picked", () => {
  const state = reduceAll(attachSession(), NEW);
  expect(reduceAll(state, { kind: "editorRolePicked", role: "planner" })).toEqual(state);
  expect(reduceAll(state, { kind: "editorRolePicked", role: "ghost" })).toEqual(state);
});

test("the editor notes and closes only for its own opening, and esc closes it", () => {
  const first = reduceAll(attachSession(), NEW);
  const second = reduceAll(first, "editorClosed", NEW);
  expect(editorIn(second).opening).toBe(2);
  expect(reduceAll(second, { kind: "editorSaved", opening: 1 })).toBe(second);
  expect(reduceAll(second, { kind: "editorNoted", opening: 1, note: null })).toBe(second);
  expect(editorIn(reduceAll(second, { kind: "editorNoted", opening: 2, note: "no" })).note).toBe(
    "no",
  );
  expect(reduceAll(second, { kind: "editorSaved", opening: 2 }).editor).toBeNull();
  expect(
    reduceAll(attachSession(), "editorClosed", { kind: "editorTyped", field: "title", text: "x" })
      .editor,
  ).toBeNull();
});

test("a new Snapshot closes the editor", () => {
  const state = reduceAll(
    attachSession(),
    NEW,
    receive({ type: "snapshot", session: { id: "s1", name: "s1" }, settings: {} }),
  );
  expect(state.editor).toBeNull();
});

test("SettingsChanged of the session viewed changes a role's settings and the model choices", () => {
  const changed = reduceAll(
    attachSession(),
    receive({
      type: "settings_changed",
      settings: { model: "sonnet" },
      model_choices: ["sonnet"],
    }),
    NEW,
  );
  expect([editorIn(changed).settings.model, changed.modelChoices, changed.modelIds]).toEqual([
    "sonnet",
    ["sonnet"],
    {},
  ]);
  const reporter = reduceAll(
    attachSession(),
    receive({ type: "settings_changed", role: "reporter", settings: {}, model_ids: { a: "b" } }),
  );
  expect([reporter.roleSettings.reporter, reporter.modelChoices, reporter.modelIds]).toEqual([
    {},
    [],
    { a: "b" },
  ]);
  const state = attachSession();
  const elsewhere = { type: "settings_changed", settings: { model: "x" } };
  expect(reduceAll(state, receive(elsewhere, { session: "s2" }))).toBe(state);
  expect(reduceAll(state, receive(elsewhere, { workspace: "w2" }))).toBe(state);
});

test("saving a task without a title is refused, sending nothing", () => {
  expect(decideEditorSave(reduceAll(attachSession(), NEW))).toEqual({
    kind: "refused",
    opening: 1,
    note: "A task needs a title.",
  });
  expect(decideEditorSave(attachSession())).toBeNull();
});

test("saving a new task adds it, and an edited one edits its task", () => {
  const added = reduceAll(attachSession(), NEW, {
    kind: "editorTyped",
    field: "title",
    text: "Go",
  });
  expect(decideEditorSave(added)).toMatchObject({
    kind: "send",
    command: { type: "add_task", task: { prompt: "Go" } },
  });
  const edited = reduceAll(attachSession(), { kind: "editorOpened", taskId: "12" });
  expect(decideEditorSave(edited)).toMatchObject({
    kind: "send",
    command: {
      type: "edit_task",
      task_id: "12",
      task: { prompt: "Fix the parser\n\nIt drops commas." },
    },
  });
});

test("an edit awaiting its answer saves nothing more, until a refusal opens it again", () => {
  const edited = reduceAll(attachSession(), { kind: "editorOpened", taskId: "12" });
  const noted = reduceAll(edited, { kind: "editorNoted", opening: 1, note: "no" });
  const sent = reduceAll(noted, { kind: "editorSent", opening: 1 });
  expect(editorIn(sent)).toMatchObject({ stage: "saving", note: null });
  expect(decideEditorSave(sent)).toBeNull();
  expect(reduceAll(sent, { kind: "editorSent", opening: 2 })).toBe(sent);
  const refused = reduceAll(sent, { kind: "editorNoted", opening: 1, note: "Busy." });
  expect(editorIn(refused)).toMatchObject({ stage: "editing", note: "Busy." });
  expect(decideEditorSave(refused)).toMatchObject({ kind: "send", command: { type: "edit_task" } });
});

test("saving a task that started running meanwhile is refused as edits.py refuses it", () => {
  const edited = reduceAll(attachSession(), { kind: "editorOpened", taskId: "12" });
  const running = reduceAll(edited, receive({ type: "task_changed", task: task("12", "running") }));
  expect(decideEditorSave(running)).toEqual({
    kind: "refused",
    opening: 1,
    note: "Task '12' can't be edited while it runs.",
  });
});

test("saving a task that left the list sends it, for the backend to refuse", () => {
  const editor = openTaskEditor(1, "99", { prompt: "Gone" }, null);
  expect(decideSave(editor, []).kind).toBe("send");
});
