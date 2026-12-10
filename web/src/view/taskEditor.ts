/**
 * The task editor's rules, ported from `orbit.tui.view.task_editor` and the parts of
 * `orbit.tui.view.settings` it uses: its title, splitting and joining a prompt, the skills field,
 * the roles a task can take, the options each picker offers, and the defaults a new task and a
 * picked role bring.
 */

import type { AgentEntry, Settings, TaskState } from "../protocol";
import { describeEdited, findStatus } from "./tasks";

/** The labels of the editor's buttons. */
export const CANCEL_LABEL = "Cancel";
export const SAVE_LABEL = "Save";
export const NEW_TASK_TITLE = "New task";
export const EDIT_TASK_TITLE = "Edit task";
export const TASK_TITLE_TITLE = "Title";
export const TASK_PROMPT_TITLE = "Prompt";
export const ROLE_TITLE = "Role";
export const TASK_SKILLS_TITLE = "Skills";
export const MODEL_TITLE = "Model";
export const TOOL_ACCESS_TITLE = "Tool access";
export const WEB_TITLE = "Web access";
export const EFFORT_TITLE = "Effort";
/** The help line under the skills field, saying how it's read and what the agent gets besides. */
export const TASK_SKILLS_HELP = "Comma-separated. The role's own skills are added.";
/** A part of the editor's hint: the `keys` doing something, as badges, and what they `do`. */
export interface HintPart {
  readonly keys: readonly string[];
  readonly does: string;
}

/** The editor's hint, saying which keys do what in it: `tab`/`shift+tab` move, … `esc` cancel. */
export const TASK_EDITOR_HINT: readonly HintPart[] = [
  { keys: ["tab", "shift+tab"], does: "move" },
  { keys: ["arrows"], does: "pick" },
  { keys: ["enter", "ctrl+s"], does: "save" },
  { keys: ["esc"], does: "cancel" },
];
/** What saving a task without a title says. */
export const NO_TITLE_NOTE = "A task needs a title.";
/** The role a new task takes: the one a task takes when it names none. */
export { DEFAULT_ROLE } from "./tasks";
/** How the model picker shows the default model, none picked. */
export const DEFAULT_MODEL_LABEL = "default";
/** How the effort picker shows effort unset. */
export const UNSET_EFFORT = "unset";

/** How hard a task's agent thinks, from `low` to `max`. */
export type Effort = NonNullable<Settings["effort"]>;

/** The workspace level a task's agent works at. */
export type WorkspaceLevel = NonNullable<Settings["workspace_level"]>;

/** The efforts the effort picker offers, unset (`null`) first. */
export const EFFORT_OPTIONS: readonly (Effort | null)[] = [
  null,
  "low",
  "medium",
  "high",
  "xhigh",
  "max",
];

/** The workspace levels the tool access picker offers, in order. */
export const LEVEL_OPTIONS: readonly WorkspaceLevel[] = ["none", "read", "write", "shell"];

/** What each workspace level allows, the tool access picker's help line while it's picked. */
export const LEVEL_DESCRIPTIONS: Readonly<Record<WorkspaceLevel, string>> = {
  none: "none: orbit's tools only",
  read: "read: read and search the workspace",
  write: "write: also edit files, but run no commands",
  shell: "shell: also run commands",
};

/**
 * A task's settings as the editor holds them, each field given: its `model`, `null` for the
 * default, the `workspace_level` it works at, whether it has `web` access, and its `effort`,
 * `null` for unset.
 */
export interface TaskSettings {
  readonly model: string | null;
  readonly workspace_level: WorkspaceLevel;
  readonly web: boolean;
  readonly effort: Effort | null;
}

/** A field of a task's settings the user can pick, which a role picked after keeps. */
export type SettingField = keyof TaskSettings;

/** An option of the model picker: the `model` it picks, `null` for the default, and its `id`. */
export interface ModelOption {
  readonly model: string | null;
  readonly label: string;
  /** The id the model resolves to, shown muted beside it; none if it's the alias or unknown. */
  readonly id: string | null;
}

/** An option of the role picker: the role's `name`, and how it shows. */
export interface RoleOption {
  readonly name: string;
  readonly label: string;
}

/** The editor's title, `Edit task <id>` for the task `taskId` being edited, or a new one's for `null`. */
export function titleEditor(taskId: string | null): string {
  return taskId === null ? NEW_TASK_TITLE : `${EDIT_TASK_TITLE} ${taskId}`;
}

/**
 * The line under the editor's title for the task `state` being edited: its status, capitalised,
 * and the role that edited it, by the task list's rule (`Draft · edited by planner`).
 */
export function wordEditorSubtitle(state: TaskState): string {
  const status = findStatus(state).replaceAll("_", " ");
  return `${status.charAt(0).toUpperCase()}${status.slice(1)}${describeEdited(state)}`;
}

/** `settings`, as the wire may leave its fields out, with each given, as a peer reads them. */
export function readSettings(settings: Settings = {}): TaskSettings {
  const { model = null, workspace_level = "read", web = true, effort = null } = settings;
  return { model, workspace_level, web, effort };
}

/**
 * The settings a new task starts with: `settings`' model, workspace level and web access, with
 * effort unset, as the session's effort is its conversational role's own.
 */
export function startNewSettings(settings: Settings | undefined): TaskSettings {
  return { ...readSettings(settings), effort: null };
}

/**
 * `settings` with `role`'s model, workspace level, web access and effort, but in the fields
 * `picked`, which keep their own.
 */
export function applyRoleDefaults(
  settings: TaskSettings,
  role: AgentEntry,
  picked: readonly SettingField[],
): TaskSettings {
  const defaults = readSettings(role);
  const keep = <Field extends SettingField>(field: Field): TaskSettings[Field] =>
    picked.includes(field) ? settings[field] : defaults[field];
  return {
    model: keep("model"),
    workspace_level: keep("workspace_level"),
    web: keep("web"),
    effort: keep("effort"),
  };
}

/**
 * The first line of `prompt` as the title, and the rest as the body, without the blank lines
 * around it or its last line's trailing whitespace.
 */
export function splitPrompt(prompt: string): [string, string] {
  const [title = "", ...rest] = prompt.split("\n");
  return [title, trimBody(rest.join("\n"))];
}

/** The prompt the editor saves: `title` trimmed, a blank line, then `body` trimmed, if any. */
export function joinPrompt(title: string, body: string): string {
  const trimmed = trimBody(body);
  return trimmed === "" ? title.trim() : `${title.trim()}\n\n${trimmed}`;
}

/** `body` without the blank lines before it or its trailing whitespace, keeping its indentation. */
function trimBody(body: string): string {
  const lines = body.split("\n");
  const first = lines.findIndex((line) => line.trim() !== "");
  return first === -1 ? "" : lines.slice(first).join("\n").trimEnd();
}

/** `skills`, by name, in their order, as `python, application`; empty for none. */
export function joinSkills(skills: readonly string[]): string {
  return skills.join(", ");
}

/**
 * The skills the skills field holding `text` names: its comma-separated names, trimmed, each
 * once, where first named; none for an empty or blank field.
 */
export function readSkillNames(text: string): string[] {
  const names = text.split(",").map((name) => name.trim());
  return [...new Set(names.filter((name) => name !== ""))];
}

/** The roles among `agents` a task can take: those that aren't conversational. */
export function listTaskRoles(agents: readonly AgentEntry[]): AgentEntry[] {
  return agents.filter((agent) => !agent.conversational);
}

/** How `role` shows among the roles a task can take: `Coder · work`, then `personal` if it's one. */
export function labelRole(role: AgentEntry): string {
  const label = `${role.label} · ${role.lane ?? "work"}`;
  return role.personal === true ? `${label} · personal` : label;
}

/**
 * The role picker's options: the roles among `agents` a task can take, then the task's `role`
 * by its name, if it isn't one of them, so it shows and stays.
 */
export function listRoleOptions(agents: readonly AgentEntry[], role: string): RoleOption[] {
  const offered = listTaskRoles(agents).map((agent) => ({
    name: agent.name,
    label: labelRole(agent),
  }));
  const shown = offered.some((option) => option.name === role);
  return shown ? offered : [...offered, { name: role, label: role }];
}

/**
 * The model picker's options: the default first, then each of `choices` with the id `ids` say it
 * resolves to, then the task's `model`, if it isn't one of them, so it shows and stays.
 */
export function listModelOptions(
  choices: readonly string[],
  ids: Readonly<Record<string, string>>,
  model: string | null,
): ModelOption[] {
  const known = model === null || choices.includes(model) ? [] : [model];
  const options = [...choices, ...known].map((alias) => ({
    model: alias,
    label: alias,
    id: findModelId(alias, ids),
  }));
  return [{ model: null, label: DEFAULT_MODEL_LABEL, id: null }, ...options];
}

/** The id `alias` resolves to, as `ids` say; none if they don't, or it's the alias itself. */
function findModelId(alias: string, ids: Readonly<Record<string, string>>): string | null {
  const id = ids[alias];
  return id === undefined || id === alias ? null : id;
}

/** How the model select lists `option`: its alias, then the id it resolves to, if any. */
export function labelModelOption(option: ModelOption): string {
  return option.id === null ? option.label : `${option.label}  ${option.id}`;
}

/** How `effort` shows: its level, or `unset` for none. */
export function labelEffort(effort: Effort | null): string {
  return effort ?? UNSET_EFFORT;
}
