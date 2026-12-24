import { type AppEvent, type AppState, INITIAL_STATE, reduce } from "../state/app";
import { openTaskEditor } from "../state/taskEditor";
import type { Sent } from "../testing/control";
import type { Command, Sending } from "./desk";
import { TaskEditing } from "./task-editor";

function control(): {
  editing: TaskEditing;
  events: AppEvent[];
  sent: Sent[];
  show: (state: AppState) => void;
} {
  const events: AppEvent[] = [];
  const sent: Sent[] = [];
  const shown = { state: INITIAL_STATE };
  const desk = { send: (command: Command, sending?: Sending) => sent.push([command, sending]) > 0 };
  return {
    editing: new TaskEditing({
      desk,
      dispatch: (event) => events.push(event),
      read: () => shown.state,
    }),
    events,
    sent,
    show: (state) => {
      shown.state = state;
    },
  };
}

function editing(title: string): AppState {
  return { ...INITIAL_STATE, editor: { ...openTaskEditor(4, null, null, null), title } };
}

test("typing and picking tell the state", () => {
  const { editing: editor, events } = control();
  editor.type("title", "Go");
  editor.pickRole("reviewer");
  editor.pick({ field: "web", value: false });
  editor.cancel();
  expect(events).toEqual([
    { kind: "editorTyped", field: "title", text: "Go" },
    { kind: "editorRolePicked", role: "reviewer" },
    { kind: "editorSettingPicked", pick: { field: "web", value: false } },
    { kind: "editorClosed" },
  ]);
});

test("saving sends the task, closing the editor once accepted and noting a refusal", () => {
  const { editing: editor, events, sent, show } = control();
  show(editing("Go"));
  editor.save();
  expect(sent.map(([command]) => command)).toEqual([
    {
      type: "add_task",
      task: {
        prompt: "Go",
        role: "coder",
        settings: { model: null, workspace_level: "read", web: true, effort: null },
        skills: [],
      },
    },
  ]);
  const awaited = sent[0]?.[1];
  awaited?.why?.("No such skill.");
  awaited?.accepted?.({ type: "command_accepted", command_id: "c1" });
  expect(events).toEqual([
    { kind: "editorSent", opening: 4 },
    { kind: "editorNoted", opening: 4, note: "No such skill." },
    { kind: "editorSaved", opening: 4 },
  ]);
});

test("saving twice before the answer sends once, and again after a refusal", () => {
  const { editing: editor, events, sent, show } = control();
  const opened = editing("Go");
  show(opened);
  editor.save();
  show(events.reduce(reduce, opened));
  editor.save();
  expect(sent).toHaveLength(1);
  sent[0]?.[1]?.why?.("No such skill.");
  show(events.reduce(reduce, opened));
  editor.save();
  expect(sent.map(([command]) => command.type)).toEqual(["add_task", "add_task"]);
});

test("a save refused here sends nothing, and a closed editor saves nothing", () => {
  const { editing: editor, events, sent, show } = control();
  show(editing(" "));
  editor.save();
  show(INITIAL_STATE);
  editor.save();
  expect(sent).toEqual([]);
  expect(events).toEqual([{ kind: "editorNoted", opening: 4, note: "A task needs a title." }]);
});

test("the open editor binds ctrl+s and esc even while typing; a closed one, nothing", () => {
  const { editing: editor, events, sent, show } = control();
  show(editing("Go"));
  const keys = editor.keys();
  expect(keys.map(({ key, description, whileTyping }) => [key, description, whileTyping])).toEqual([
    ["ctrl+s", "Save", true],
    ["esc", "Cancel", true],
  ]);
  for (const binding of keys) {
    binding.run();
  }
  expect(sent).toHaveLength(1);
  expect(events.at(-1)).toEqual({ kind: "editorClosed" });
  show(INITIAL_STATE);
  expect(editor.keys()).toEqual([]);
});
