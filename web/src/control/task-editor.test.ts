/** The task editor's controller, apart from the app. */

import { type AppEvent, type AppState, INITIAL_STATE, reduce } from "../state/app";
import { openTaskEditor } from "../state/taskEditor";
import type { Command, Sending } from "./desk";
import { TaskEditing } from "./task-editor";

/** A command the controller sent, and what awaits its outcome. */
type Sent = [Command, Sending | undefined];

/** A controller recording what it dispatches and what it sends. */
function control(): { editing: TaskEditing; events: AppEvent[]; sent: Sent[] } {
  const events: AppEvent[] = [];
  const sent: Sent[] = [];
  const desk = { send: (command: Command, sending?: Sending) => sent.push([command, sending]) > 0 };
  return {
    editing: new TaskEditing({ desk, dispatch: (event) => events.push(event) }),
    events,
    sent,
  };
}

/** The app with a new task's editor open, its title holding `title`. */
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
  const { editing: editor, events, sent } = control();
  editor.save(editing("Go"));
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
  const { editing: editor, events, sent } = control();
  const opened = editing("Go");
  editor.save(opened);
  const awaiting = events.reduce(reduce, opened);
  editor.save(awaiting);
  expect(sent).toHaveLength(1);
  sent[0]?.[1]?.why?.("No such skill.");
  editor.save(events.reduce(reduce, opened));
  expect(sent.map(([command]) => command.type)).toEqual(["add_task", "add_task"]);
});

test("a save refused here sends nothing, and a closed editor saves nothing", () => {
  const { editing: editor, events, sent } = control();
  editor.save(editing(" "));
  editor.save(INITIAL_STATE);
  expect(sent).toEqual([]);
  expect(events).toEqual([{ kind: "editorNoted", opening: 4, note: "A task needs a title." }]);
});

test("the open editor binds ctrl+s and esc even while typing; a closed one, nothing", () => {
  const { editing: editor, events, sent } = control();
  const keys = editor.keys(editing("Go"));
  expect(keys.map(({ key, description, whileTyping }) => [key, description, whileTyping])).toEqual([
    ["ctrl+s", "Save", true],
    ["esc", "Cancel", true],
  ]);
  for (const binding of keys) {
    binding.run();
  }
  expect(sent).toHaveLength(1);
  expect(events.at(-1)).toEqual({ kind: "editorClosed" });
  expect(editor.keys(INITIAL_STATE)).toEqual([]);
});
