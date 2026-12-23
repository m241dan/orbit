import type { AgentEntry, Settings, TaskState } from "../protocol";
import { describeEdited, findStatus } from "./tasks";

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
export const TASK_SKILLS_HELP = "Comma-separated. The role's own skills are added.";
export interface HintPart {
  readonly keys: readonly string[];
  readonly does: string;
}

export const TASK_EDITOR_HINT: readonly HintPart[] = [
  { keys: ["tab", "shift+tab"], does: "move" },
  { keys: ["arrows"], does: "pick" },
  { keys: ["enter", "ctrl+s"], does: "save" },
  { keys: ["esc"], does: "cancel" },
];
export const NO_TITLE_NOTE = "A task needs a title.";
export { DEFAULT_ROLE } from "./tasks";
export const DEFAULT_MODEL_LABEL = "default";
export const UNSET_EFFORT = "unset";

export type Effort = NonNullable<Settings["effort"]>;

export type WorkspaceLevel = NonNullable<Settings["workspace_level"]>;

export const EFFORT_OPTIONS: readonly (Effort | null)[] = [
  null,
  "low",
  "medium",
  "high",
  "xhigh",
  "max",
];

export const LEVEL_OPTIONS: readonly WorkspaceLevel[] = ["none", "read", "write", "shell"];

export const LEVEL_DESCRIPTIONS: Readonly<Record<WorkspaceLevel, string>> = {
  none: "none: orbit's tools only",
  read: "read: read and search the workspace",
  write: "write: also edit files, but run no commands",
  shell: "shell: also run commands",
};

export interface TaskSettings {
  readonly model: string | null;
  readonly workspace_level: WorkspaceLevel;
  readonly web: boolean;
  readonly effort: Effort | null;
}

export type SettingField = keyof TaskSettings;

export interface ModelOption {
  readonly model: string | null;
  readonly label: string;
  readonly id: string | null;
}

export interface RoleOption {
  readonly name: string;
  readonly label: string;
}

export function titleEditor(taskId: string | null): string {
  return taskId === null ? NEW_TASK_TITLE : `${EDIT_TASK_TITLE} ${taskId}`;
}

export function wordEditorSubtitle(state: TaskState): string {
  const status = findStatus(state).replaceAll("_", " ");
  return `${status.charAt(0).toUpperCase()}${status.slice(1)}${describeEdited(state)}`;
}

export function readSettings(settings: Settings = {}): TaskSettings {
  const { model = null, workspace_level = "read", web = true, effort = null } = settings;
  return { model, workspace_level, web, effort };
}

/** Effort starts unset, as the session's effort is its conversational role's own. */
export function startNewSettings(settings: Settings | undefined): TaskSettings {
  return { ...readSettings(settings), effort: null };
}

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

export function splitPrompt(prompt: string): [string, string] {
  const [title = "", ...rest] = prompt.split("\n");
  return [title, trimBody(rest.join("\n"))];
}

export function joinPrompt(title: string, body: string): string {
  const trimmed = trimBody(body);
  return trimmed === "" ? title.trim() : `${title.trim()}\n\n${trimmed}`;
}

function trimBody(body: string): string {
  const lines = body.split("\n");
  const first = lines.findIndex((line) => line.trim() !== "");
  return first === -1 ? "" : lines.slice(first).join("\n").trimEnd();
}

export function joinSkills(skills: readonly string[]): string {
  return skills.join(", ");
}

export function readSkillNames(text: string): string[] {
  const names = text.split(",").map((name) => name.trim());
  return [...new Set(names.filter((name) => name !== ""))];
}

export function listTaskRoles(agents: readonly AgentEntry[]): AgentEntry[] {
  return agents.filter((agent) => !agent.conversational);
}

export function labelRole(role: AgentEntry): string {
  const label = `${role.label} · ${role.lane ?? "work"}`;
  return role.personal === true ? `${label} · personal` : label;
}

export function listRoleOptions(agents: readonly AgentEntry[], role: string): RoleOption[] {
  const offered = listTaskRoles(agents).map((agent) => ({
    name: agent.name,
    label: labelRole(agent),
  }));
  const shown = offered.some((option) => option.name === role);
  return shown ? offered : [...offered, { name: role, label: role }];
}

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

function findModelId(alias: string, ids: Readonly<Record<string, string>>): string | null {
  const id = ids[alias];
  return id === undefined || id === alias ? null : id;
}

export function labelModelOption(option: ModelOption): string {
  return option.id === null ? option.label : `${option.label}  ${option.id}`;
}

export function labelEffort(effort: Effort | null): string {
  return effort ?? UNSET_EFFORT;
}
