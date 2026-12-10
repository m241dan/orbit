/**
 * The task editor as the user has it, as the TUI's `TaskEditor` holds it: what's typed in its
 * text fields, the role and settings picked, which settings were picked in this edit, and what
 * saving it sends, or why it's refused.
 */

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
import { findTask } from "../view/tasks";

/**
 * The open editor: its `opening`, counting the editors opened, so an answer to an earlier one's
 * save doesn't close a later one, the id of the task it edits (`taskId`), `null` for a new one,
 * what's typed in its `title`, `body` and `skills`, the `role` and `settings` picked, the setting
 * fields `picked` in this edit, which a role picked after keeps, the `note` saying why a save
 * was refused, if one was, and its `stage`, whether a save awaits the control plane's answer.
 */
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

/**
 * Where the editor stands with saving: `editing` while no save is sent, or `saving` while one
 * awaits the control plane's answer, when it isn't saved again.
 */
export type EditorStage = "editing" | "saving";

/** A field of the editor typed in. */
export type TextField = "title" | "body" | "skills";

/** A setting picked: its `field`, and the `value` picked for it. */
export type SettingPick = {
  readonly [Field in SettingField]: { readonly field: Field; readonly value: TaskSettings[Field] };
}[SettingField];

/**
 * What saving the editor `opening` does: nothing is sent, as `note` says why, or `command` is
 * sent.
 */
export type Saving =
  | { readonly kind: "refused"; readonly opening: number; readonly note: string }
  | { readonly kind: "send"; readonly opening: number; readonly command: AddTask | EditTask };

/**
 * The editor `opening` of `task`, the task `taskId`, or of a new task for `null`, taking the
 * coder's role and `settings`' model, workspace level and web access, with effort unset.
 */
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

/** The editor `opening` of `task`, the task `taskId`, or a new task for `null`, with `settings`. */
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

/** `editor` with `text` typed in its `field`. */
export function typeInEditor(editor: TaskEditor, field: TextField, text: string): TaskEditor {
  return { ...editor, [field]: text };
}

/**
 * `editor` with the role `name` picked among those of `agents` a task can take, and its defaults,
 * but in the fields picked; the very same for a role not among them.
 */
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

/** `editor` with `pick` taken, its field kept from the roles picked after. */
export function pickEditorSetting(editor: TaskEditor, pick: SettingPick): TaskEditor {
  const picked = editor.picked.includes(pick.field)
    ? editor.picked
    : [...editor.picked, pick.field];
  return { ...editor, settings: { ...editor.settings, [pick.field]: pick.value }, picked };
}

/** `editor` with its save sent, awaiting the control plane's answer, its note cleared. */
export function sendEditor(editor: TaskEditor): TaskEditor {
  return { ...editor, note: null, stage: "saving" };
}

/** `editor` saying `note`, or nothing for `null`, and open to saving again. */
export function noteEditor(editor: TaskEditor, note: string | null): TaskEditor {
  return { ...editor, note, stage: "editing" };
}

/** The task `editor` saves, if it has a title; its body and skills may be empty. */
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

/**
 * What saving `editor` does, over the `tasks` listed: refused for a task without a title, or one
 * that can't be edited as the list has it now; else `AddTask`, or `EditTask` of its task.
 */
export function decideSave(editor: TaskEditor, tasks: readonly TaskState[]): Saving {
  const { opening, taskId } = editor;
  const task = buildTaskSpec(editor);
  if (task === null) {
    return { kind: "refused", opening, note: NO_TITLE_NOTE };
  }
  if (taskId === null) {
    return { kind: "send", opening, command: { type: "add_task", task } };
  }
  const current = findTask(tasks, taskId);
  const refusal = current === null ? null : findEditRefusal(current);
  if (refusal !== null) {
    return { kind: "refused", opening, note: refusal.message };
  }
  return { kind: "send", opening, command: { type: "edit_task", task_id: taskId, task } };
}
