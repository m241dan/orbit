import type {
  Activity,
  AddWorkspace,
  AgentRef,
  BatchSummary,
  RemoveWorkspace,
  SessionStateChanged,
  SessionSummary,
  WorkspaceCloning,
} from "../protocol";
import { countNoun, cutText } from "./wording";

export const WORKSPACES_TITLE = "Workspaces";
export const READ_ONLY_NOTE = "read-only";
export const NO_WORKSPACES_NOTE = "No workspaces are served.";
export const LIST_HINT = "j/k move · enter open · x remove · esc close";
export const MUST_PICK_HINT = "j/k move · enter open · x remove";
export const CONVERSATION_TITLE = "Conversation";
export const ADD_PATH_LABEL = "Add a path or URL…";
export const REMOVE_LABEL = "Remove";
export const REMOVE_MESSAGE =
  "Its sessions can be kept, for when it's added again, or deleted with it.";
export const KEEP_CHOICE = "Keep its sessions";
export const PURGE_CHOICE = "Delete its sessions too";
export const CANCEL_CHOICE = "Cancel";
export const SESSION_NAME_WIDTH = 30;
export const ROLE_ORDER: readonly string[] = ["coder", "reviewer", "planner"];

export interface Listed {
  readonly id: string;
  readonly label: string;
  readonly path: string | null;
  readonly readOnly: boolean;
  readonly sessions: readonly SessionSummary[];
}

export function workspaceLabel(entry: Listed, agents: readonly AgentRef[] = []): string {
  const place = entry.path === null ? [entry.label] : [entry.label, entry.path];
  const readOnly = entry.readOnly ? [READ_ONLY_NOTE] : [];
  return [...place, ...activityNotes(entry, agents), ...readOnly].join(" · ");
}

export function activityNotes(entry: Listed, agents: readonly AgentRef[]): string[] {
  const active = activeSession(entry.sessions);
  const state = active === null ? null : `${active.name}, ${active.state ?? "idle"}`;
  const running = agentsSummary(rolesIn(agents, entry.id));
  const wait = active === null ? null : waitNote(active.activity ?? []);
  return [state, running, wait].filter((note): note is string => Boolean(note));
}

export function activeSession(sessions: readonly SessionSummary[]): SessionSummary | null {
  return sessions.find((summary) => summary.active === true) ?? null;
}

export function rolesIn(agents: readonly AgentRef[], workspace: string): string[] {
  return agents.filter((agent) => agent.workspace === workspace).map((agent) => agent.role);
}

export function agentsSummary(roles: readonly string[]): string {
  const rank = (role: string) => {
    const index = ROLE_ORDER.indexOf(role);
    return index === -1 ? ROLE_ORDER.length : index;
  };
  const named = [...new Set(roles)].sort((one, other) => rank(one) - rank(other));
  return named
    .map((role) =>
      countNoun(roles.filter((each) => each === role).length, role.replaceAll("-", " ")),
    )
    .join(" · ");
}

export function waitNote(activity: readonly Activity[]): string | null {
  const wait = findWait(activity);
  if (wait === null) {
    return null;
  }
  if (wait.kind === "waiting_for_memory") {
    return "waiting: memory";
  }
  const place = coderPlace(wait.position ?? null);
  return place === null ? "waiting" : `waiting: ${place}`;
}

export function findWait(activity: readonly Activity[]): Activity | null {
  const order = ["waiting_for_coder", "waiting_for_checks", "waiting_for_memory"];
  const waits = order.flatMap((kind) => activity.filter((each) => each.kind === kind));
  return waits[0] ?? null;
}

export function coderPlace(position: number | null): string | null {
  if (position === null) {
    return null;
  }
  return position === 1 ? "next" : ordinal(position);
}

const ORDINAL_SUFFIXES: Readonly<Record<number, string>> = { 1: "st", 2: "nd", 3: "rd" };

export function ordinal(number: number): string {
  const teen = [11, 12, 13].includes(number % 100);
  const suffix = teen ? "th" : (ORDINAL_SUFFIXES[number % 10] ?? "th");
  return `${number}${suffix}`;
}

export function withState(summary: SessionSummary, changed: SessionStateChanged): SessionSummary {
  if (changed.session !== summary.id) {
    return summary;
  }
  const {
    active,
    state,
    viewers,
    activity = [],
    paused_until = null,
    paused_for = null,
    paused_runtime = null,
  } = changed;
  return { ...summary, active, state, viewers, activity, paused_until, paused_for, paused_runtime };
}

export function conversationTitle(
  name: string,
  readOnly = false,
  label: string | null = null,
  thinking: "shown" | "hidden" = "shown",
): string {
  const parts = [CONVERSATION_TITLE, ...(label === null ? [] : [label])];
  const head = [...parts, ...(thinking === "hidden" ? [THINKING_HIDDEN_NOTE] : [])].join(" · ");
  if (!name) {
    return head;
  }
  const title = `${head} — ${cutText(name, SESSION_NAME_WIDTH)}`;
  return readOnly ? `${title} · ${READ_ONLY_NOTE}` : title;
}

export const THINKING_HIDDEN_NOTE = "thinking hidden";

export type WorkspaceRow<Entry> =
  | { readonly kind: "workspace"; readonly workspace: Entry }
  | { readonly kind: "cloning"; readonly cloning: WorkspaceCloning }
  | { readonly kind: "batch"; readonly batch: BatchSummary }
  | { readonly kind: "start" }
  | { readonly kind: "add" };

export const START_ROW_KEY = "start batch";

/** The web app runs in no repository, so no row offers to add the directory it runs in. */
export function listWorkspaceRows<Entry>(
  workspaces: readonly Entry[],
  cloning: readonly WorkspaceCloning[],
  batches: readonly BatchSummary[] = [],
): WorkspaceRow<Entry>[] {
  return [
    ...workspaces.map((workspace) => ({ kind: "workspace" as const, workspace })),
    ...cloning.map((clone) => ({ kind: "cloning" as const, cloning: clone })),
    ...batches.map((batch) => ({ kind: "batch" as const, batch })),
    { kind: "start" },
    { kind: "add" },
  ];
}

/** In `listWorkspaceRows` order; the last row, adding a path or URL, has no key. */
export function listRowKeys(
  ids: readonly string[],
  cloning: readonly WorkspaceCloning[],
  batches: readonly BatchSummary[] = [],
): string[] {
  return [
    ...ids,
    ...cloning.map((clone) => `cloning ${clone.url}`),
    ...batches.map((batch) => `batch ${batch.name}`),
    START_ROW_KEY,
  ];
}

export function cloneLabel(cloning: WorkspaceCloning): string {
  const percent = cloning.percent ?? null;
  const progress = percent === null ? cloning.phase : `${percent}%`;
  return `Cloning ${cloning.name || cloning.url}… ${progress}`;
}

export function followClone(
  cloning: readonly WorkspaceCloning[],
  progress: WorkspaceCloning,
): WorkspaceCloning[] {
  if ((progress.workspace ?? null) !== null) {
    return dropClone(cloning, progress.url);
  }
  if (cloning.every((clone) => clone.url !== progress.url)) {
    return [...cloning, progress];
  }
  return cloning.map((clone) => (clone.url === progress.url ? progress : clone));
}

export function dropClone(cloning: readonly WorkspaceCloning[], url: string): WorkspaceCloning[] {
  return cloning.filter((clone) => clone.url !== url);
}

const URL_PATTERN = /^(?:(?:https|ssh|file):\/\/\S+|[^@/:\s]+@[^@/:\s]+:\S+)$/;

/** Must tell URLs from paths as `orbit.protocol.clones.looks_like_url` does. */
export function isUrl(text: string): boolean {
  return URL_PATTERN.test(text);
}

export type Added =
  | { readonly kind: "path"; readonly path: string }
  | { readonly kind: "url"; readonly url: string };

export function readTyped(text: string): Added {
  return isUrl(text) ? { kind: "url", url: text } : { kind: "path", path: text };
}

export function addCommand(added: Added): AddWorkspace {
  return added.kind === "url"
    ? { type: "add_workspace", url: added.url, path: null }
    : { type: "add_workspace", path: added.path, url: null };
}

export function joinPath(base: string, name: string): string {
  if (name.startsWith("/")) {
    return name;
  }
  return base.endsWith("/") ? `${base}${name}` : `${base}/${name}`;
}

export function simplifyPath(path: string): string {
  const absolute = path.startsWith("/");
  const parts = path
    .split("/")
    .reduce<string[]>((kept, part) => stepPath(kept, part, absolute), []);
  const joined = parts.join("/");
  if (absolute) {
    return `/${joined}`;
  }
  return joined === "" ? "." : joined;
}

function stepPath(kept: readonly string[], part: string, absolute: boolean): string[] {
  if (part === "" || part === ".") {
    return [...kept];
  }
  return part === ".." ? stepUp(kept, absolute) : [...kept, part];
}

function stepUp(kept: readonly string[], absolute: boolean): string[] {
  const last = kept.at(-1);
  if (last !== undefined && last !== "..") {
    return kept.slice(0, -1);
  }
  return absolute ? [...kept] : [...kept, ".."];
}

/**
 * The deepest workspace that is `path` or contains it, as the server takes a path inside a
 * repository for its top level. Symlinks can't be resolved here.
 */
export function findAddedWorkspace<Entry extends { readonly path: string | null }>(
  workspaces: readonly Entry[],
  path: string,
): Entry | null {
  const normal = simplifyPath(path);
  const deepest = workspaces.reduce<{ readonly entry: Entry | null; readonly depth: number }>(
    (found, entry) => {
      const depth = measureDepth(entry.path, normal);
      return depth > found.depth ? { entry, depth } : found;
    },
    { entry: null, depth: 0 },
  );
  return deepest.entry;
}

function measureDepth(workspace: string | null, path: string): number {
  if (workspace === null) {
    return 0;
  }
  const parts = splitPath(workspace);
  const inside = splitPath(path);
  const contains = parts.every((part, index) => inside[index] === part);
  return contains ? parts.length : 0;
}

function splitPath(path: string): string[] {
  const names = path.split("/").filter((name) => name !== "" && name !== ".");
  return path.startsWith("/") ? ["/", ...names] : names;
}

interface Removed {
  readonly id: string;
  readonly label: string;
  readonly path: string | null;
  readonly managed: boolean;
}

export function removeTitle(entry: Removed): string {
  return `Stop serving ${entry.label}`;
}

export function listRemoveChoices(entry: Removed): string[] {
  const purge = entry.managed
    ? `${PURGE_CHOICE}, and its clone directory ${entry.path}`
    : PURGE_CHOICE;
  return [KEEP_CHOICE, purge, CANCEL_CHOICE];
}

export function decideRemoval(entry: Removed, choice: string): RemoveWorkspace | null {
  const index = listRemoveChoices(entry).indexOf(choice);
  if (index !== 0 && index !== 1) {
    return null;
  }
  return { type: "remove_workspace", workspace: entry.id, purge: index === 1 };
}
