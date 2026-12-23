import type { AddTask, AgentEntry, EditTask, Settings, TaskSpec, TaskState } from "../protocol";
import { findEditRefusal } from "../view/edits";
import {
  applyRoleDefaults,
  DEFAULT_ROLE,
  joinPrompt,
  joinSkills,
  listTaskRoles,
  NO_TITLE_NOTE,
  readSettings,
  readSkillNames,
  type SettingField,
  splitPrompt,
  startNewSettings,
  type TaskSettings,
} from "../view/taskEditor";
import { findById } from "./ids";

export interface TaskEditor {
  readonly opening: number;
  readonly taskId: string | null;
  readonly title: string;
  readonly body: string;
  readonly skills: string;
  readonly role: string;
  readonly settings: TaskSettings;
  readonly picked: readonly SettingField[];
  readonly note: string | null;
  readonly stage: EditorStage;
}

export type EditorStage = "editing" | "saving";

export type TextField = "title" | "body" | "skills";

export type SettingPick = {
  readonly [Field in SettingField]: { readonly field: Field; readonly value: TaskSettings[Field] };
}[SettingField];

export type Saving =
  | { readonly kind: "refused"; readonly opening: number; readonly note: string }
  | { readonly kind: "send"; readonly opening: number; readonly command: AddTask | EditTask };

export function openTaskEditor(
  opening: number,
  taskId: string | null,
  task: TaskSpec | null,
  settings: Settings | null,
): TaskEditor {
  if (task === null) {
    return startEditor(opening, taskId, { prompt: "" }, startNewSettings(settings ?? undefined));
  }
  return startEditor(opening, taskId, task, readSettings(task.settings));
}

function startEditor(
  opening: number,
  taskId: string | null,
  task: TaskSpec,
  settings: TaskSettings,
): TaskEditor {
  const { prompt, role = DEFAULT_ROLE, skills = [] } = task;
  const [title, body] = splitPrompt(prompt);
  return {
    opening,
    taskId,
    title,
    body,
    skills: joinSkills(skills),
    role,
    settings,
    picked: [],
    note: null,
    stage: "editing",
  };
}

export function typeInEditor(editor: TaskEditor, field: TextField, text: string): TaskEditor {
  return { ...editor, [field]: text };
}

export function pickEditorRole(
  editor: TaskEditor,
  agents: readonly AgentEntry[],
  name: string,
): TaskEditor {
  const role = listTaskRoles(agents).find((agent) => agent.name === name);
  if (role === undefined) {
    return editor;
  }
  const settings = applyRoleDefaults(editor.settings, role, editor.picked);
  return { ...editor, role: name, settings };
}

export function pickEditorSetting(editor: TaskEditor, pick: SettingPick): TaskEditor {
  const picked = editor.picked.includes(pick.field)
    ? editor.picked
    : [...editor.picked, pick.field];
  return { ...editor, settings: { ...editor.settings, [pick.field]: pick.value }, picked };
}

export function sendEditor(editor: TaskEditor): TaskEditor {
  return { ...editor, note: null, stage: "saving" };
}

export function noteEditor(editor: TaskEditor, note: string | null): TaskEditor {
  return { ...editor, note, stage: "editing" };
}

export function buildTaskSpec(editor: TaskEditor): TaskSpec | null {
  if (editor.title.trim() === "") {
    return null;
  }
  return {
    prompt: joinPrompt(editor.title, editor.body),
    role: editor.role,
    settings: editor.settings,
    skills: readSkillNames(editor.skills),
  };
}

export function decideSave(editor: TaskEditor, tasks: readonly TaskState[]): Saving {
  const { opening, taskId } = editor;
  const task = buildTaskSpec(editor);
  if (task === null) {
    return { kind: "refused", opening, note: NO_TITLE_NOTE };
  }
  if (taskId === null) {
    return { kind: "send", opening, command: { type: "add_task", task } };
  }
  const current = findById(tasks, taskId);
  const refusal = current === null ? null : findEditRefusal(current);
  if (refusal !== null) {
    return { kind: "refused", opening, note: refusal.message };
  }
  return { kind: "send", opening, command: { type: "edit_task", task_id: taskId, task } };
}
