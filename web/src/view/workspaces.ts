/**
 * The workspace picker's wording and rules, ported from `orbit.tui.view.workspaces`: the rows it
 * lists and what each says, the clones under way, what adding a path or URL sends, what removing
 * a workspace asks and sends, the picker's hints, and the conversation window's title.
 */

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

export const WORKSPACES_TITLE = "Workspaces";
export const READ_ONLY_NOTE = "read-only";
/** What the list of workspaces says while the control plane serves none. */
export const NO_WORKSPACES_NOTE = "No workspaces are served.";
/** The picker's hint while `esc` closes it. */
export const LIST_HINT = "j/k move · enter open · x remove · esc close";
/** The picker's hint while the app is on no workspace, so `esc` does nothing. */
export const MUST_PICK_HINT = "j/k move · enter open · x remove";
export const CONVERSATION_TITLE = "Conversation";
/** The row opening the explorer, last in the picker. */
export const ADD_PATH_LABEL = "Add a path or URL…";
/** What a workspace row's button for removing it says. */
export const REMOVE_LABEL = "Remove";
/** What asking whether to stop serving a workspace says. */
export const REMOVE_MESSAGE =
  "Its sessions can be kept, for when it's added again, or deleted with it.";
/** The choice removing a workspace and keeping its sessions, preselected. */
export const KEEP_CHOICE = "Keep its sessions";
/** The choice removing a workspace and deleting its sessions too. */
export const PURGE_CHOICE = "Delete its sessions too";
/** The choice removing nothing, which `esc` picks. */
export const CANCEL_CHOICE = "Cancel";
/** The most characters of the session's name the conversation window's title shows. */
export const SESSION_NAME_WIDTH = 30;
/** The order the agents summary counts the built-in roles in, before any others. */
export const ROLE_ORDER: readonly string[] = ["coder", "reviewer", "planner"];

/** What a workspace's row says, of the workspace the picker lists. */
export interface Listed {
  readonly id: string;
  readonly label: string;
  readonly path: string | null;
  readonly readOnly: boolean;
  readonly sessions: readonly SessionSummary[];
}

/**
 * A workspace's row: its label, its path, its active session's name and state, the agents among
 * `agents` running in it by role, where its active session waits for a coder, and `read-only`
 * while another orbit owns it: `orbit · /src/orbit · today, running · 2 coders · waiting: 2nd`.
 */
export function workspaceLabel(entry: Listed, agents: readonly AgentRef[] = []): string {
  const place = entry.path === null ? [entry.label] : [entry.label, entry.path];
  const readOnly = entry.readOnly ? [READ_ONLY_NOTE] : [];
  return [...place, ...activityNotes(entry, agents), ...readOnly].join(" · ");
}

/**
 * What's going on in `entry`'s workspace: its active session's name and state, the agents among
 * `agents` running in it by role, and where its active session waits for a coder, each only
 * while there's one.
 */
export function activityNotes(entry: Listed, agents: readonly AgentRef[]): string[] {
  const active = activeSession(entry.sessions);
  const state = active === null ? null : `${active.name}, ${active.state ?? "idle"}`;
  const running = agentsSummary(rolesIn(agents, entry.id));
  const wait = active === null ? null : waitNote(active.activity ?? []);
  return [state, running, wait].filter((note): note is string => Boolean(note));
}

/** The active session among `sessions`, if one is. */
export function activeSession(sessions: readonly SessionSummary[]): SessionSummary | null {
  return sessions.find((summary) => summary.active === true) ?? null;
}

/** The roles of the `agents` running in the workspace `workspace`, one per agent. */
export function rolesIn(agents: readonly AgentRef[], workspace: string): string[] {
  return agents.filter((agent) => agent.workspace === workspace).map((agent) => agent.role);
}

/**
 * How many agents run in each of `roles`, one per agent: the built-in roles in `ROLE_ORDER`,
 * then others as first named: `2 coders · 1 reviewer`; empty for none.
 */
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

/** `count` and its noun, `singular` and an s unless it's one: `1 coder`, `2 coders`. */
export function countNoun(count: number, singular: string): string {
  const noun = count === 1 ? singular : `${singular}s`;
  return `${count} ${noun}`;
}

/**
 * Where a session running `activity` waits in line for a coder, or for a check run's slot:
 * `waiting: 2nd`, `waiting: next` at 1, and just `waiting` without a position; `waiting: memory`
 * while a run waits for free memory; none while it doesn't wait.
 */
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

/**
 * The wait in `activity`: its task run's for a coder, else the first of its tasks' checks' for a
 * slot, else the first run's for free memory; none while none waits.
 */
export function findWait(activity: readonly Activity[]): Activity | null {
  const order = ["waiting_for_coder", "waiting_for_checks", "waiting_for_memory"];
  const waits = order.flatMap((kind) => activity.filter((each) => each.kind === kind));
  return waits[0] ?? null;
}

/** Where a run at `position` in line is: `next` at 1, else the ordinal; none without one. */
export function coderPlace(position: number | null): string | null {
  if (position === null) {
    return null;
  }
  return position === 1 ? "next" : ordinal(position);
}

const ORDINAL_SUFFIXES: Readonly<Record<number, string>> = { 1: "st", 2: "nd", 3: "rd" };

/** `number` as an ordinal: `1st`, `2nd`, `3rd`, `4th`, `11th`, `21st`. */
export function ordinal(number: number): string {
  const teen = [11, 12, 13].includes(number % 100);
  const suffix = teen ? "th" : (ORDINAL_SUFFIXES[number % 10] ?? "th");
  return `${number}${suffix}`;
}

/** `summary`, as active, running, viewed, doing and paused as `changed` says, if it's about it. */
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

/**
 * The conversation window's title: the tab's `label` after it unless All is shown (`null`), a
 * note while `thinking` is hidden, the session's `name`, cut to fit, at its end, and `read-only`
 * after it while the session is viewed `readOnly`.
 */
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
  const title = `${head} — ${cutName(name)}`;
  return readOnly ? `${title} · ${READ_ONLY_NOTE}` : title;
}

/** The note in the conversation window's title while agents' thinking is hidden. */
export const THINKING_HIDDEN_NOTE = "thinking hidden";

/** `name`, cut to `SESSION_NAME_WIDTH` characters, ending in `…` if it's cut. */
function cutName(name: string): string {
  const characters = [...name];
  if (characters.length <= SESSION_NAME_WIDTH) {
    return name;
  }
  return `${characters.slice(0, SESSION_NAME_WIDTH - 1).join("")}…`;
}

/**
 * A row of the workspace picker: a workspace served, a clone under way, a batch, starting a batch
 * from a file, or adding a path or URL.
 */
export type WorkspaceRow<Entry> =
  | { readonly kind: "workspace"; readonly workspace: Entry }
  | { readonly kind: "cloning"; readonly cloning: WorkspaceCloning }
  | { readonly kind: "batch"; readonly batch: BatchSummary }
  | { readonly kind: "start" }
  | { readonly kind: "add" };

/** The key of the row starting a batch from a file, which keeps the highlight on it. */
export const START_ROW_KEY = "start batch";

/**
 * The rows the picker lists, as `orbit.tui.view.workspaces.workspace_rows` orders them: the
 * `workspaces` served, then the clones `cloning`, then the `batches`, then starting a batch from a
 * file, then adding a path or URL. The web app runs in no repository, so `Add <path>` is never
 * offered.
 */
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

/**
 * The keys of the rows listing the workspaces `ids`, the clones `cloning`, the `batches` and
 * starting a batch from a file, which keep the highlight on its row as they change; `Add a path
 * or URL…`, last, has none.
 */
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

/**
 * A clone's row: the name the server gives it, else its URL, and how far through its phase git
 * is, or the phase while git doesn't say: `Cloning proj… 42%`.
 */
export function cloneLabel(cloning: WorkspaceCloning): string {
  const percent = cloning.percent ?? null;
  const progress = percent === null ? cloning.phase : `${percent}%`;
  return `Cloning ${cloning.name || cloning.url}… ${progress}`;
}

/**
 * The clones `cloning`, with `progress` in place of its URL's, or after them for a clone new
 * since; without its URL's once `progress` says it's served, as the workspace listed takes its
 * place.
 */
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

/** The clones `cloning` but that of `url`. */
export function dropClone(cloning: readonly WorkspaceCloning[], url: string): WorkspaceCloning[] {
  return cloning.filter((clone) => clone.url !== url);
}

const URL_PATTERN = /^(?:(?:https|ssh|file):\/\/\S+|[^@/:\s]+@[^@/:\s]+:\S+)$/;

/**
 * Whether `text` is an `https://`, `ssh://` or `file://` URL or a scp-style `user@host:path`,
 * rather than a path, as `orbit.protocol.clones.looks_like_url` tells them.
 */
export function isUrl(text: string): boolean {
  return URL_PATTERN.test(text);
}

/** What's added: the workspace at `path` on the server's host, or a clone of the repository at `url`. */
export type Added =
  | { readonly kind: "path"; readonly path: string }
  | { readonly kind: "url"; readonly url: string };

/** What adding what the user typed, `text`, adds: by its URL if it's a repository's URL, else by its path. */
export function readTyped(text: string): Added {
  return isUrl(text) ? { kind: "url", url: text } : { kind: "path", path: text };
}

/** The `AddWorkspace` adding `added`. */
export function addCommand(added: Added): AddWorkspace {
  return added.kind === "url"
    ? { type: "add_workspace", url: added.url, path: null }
    : { type: "add_workspace", path: added.path, url: null };
}

/** `name` joined to the directory `base`, as `posixpath.join` joins them: an absolute `name` alone. */
export function joinPath(base: string, name: string): string {
  if (name.startsWith("/")) {
    return name;
  }
  return base.endsWith("/") ? `${base}${name}` : `${base}/${name}`;
}

/**
 * `path` with `.` and `..` collapsed and repeated `/` made one, as `posixpath.normpath` does; `..`
 * at the root stays there.
 */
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

/** The components `kept` once `part` follows them, in an `absolute` path or a relative one. */
function stepPath(kept: readonly string[], part: string, absolute: boolean): string[] {
  if (part === "" || part === ".") {
    return [...kept];
  }
  return part === ".." ? stepUp(kept, absolute) : [...kept, part];
}

/** The components `kept` once `..` follows them: one fewer, else `..` kept in a relative path. */
function stepUp(kept: readonly string[], absolute: boolean): string[] {
  const last = kept.at(-1);
  if (last !== undefined && last !== "..") {
    return kept.slice(0, -1);
  }
  return absolute ? [...kept] : [...kept, ".."];
}

/**
 * The workspace among `workspaces` that adding `path` added: the deepest whose path is `path` or
 * contains it, as a server takes a path inside a repository for its top level; none if it isn't
 * listed yet. `..` and `.` in `path` are collapsed as the server resolves them, but symlinks
 * can't be resolved here.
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

/**
 * How many components the `workspace` path has if it's `path` or contains it, compared component
 * by component, so `/src/repoA/sub` is in `/src/repoA` but `/src/repoAB` isn't; else 0.
 */
function measureDepth(workspace: string | null, path: string): number {
  if (workspace === null) {
    return 0;
  }
  const parts = splitPath(workspace);
  const inside = splitPath(path);
  const contains = parts.every((part, index) => inside[index] === part);
  return contains ? parts.length : 0;
}

/** The components of `path`, the first `/` for an absolute one, as `PurePosixPath.parts`. */
function splitPath(path: string): string[] {
  const names = path.split("/").filter((name) => name !== "" && name !== ".");
  return path.startsWith("/") ? ["/", ...names] : names;
}

/** What removing a workspace reads of it: its id, its label, its path, and whether orbit cloned it. */
interface Removed {
  readonly id: string;
  readonly label: string;
  readonly path: string | null;
  readonly managed: boolean;
}

/** What removing `entry`'s workspace asks: `Stop serving orbit`. */
export function removeTitle(entry: Removed): string {
  return `Stop serving ${entry.label}`;
}

/**
 * What removing `entry`'s workspace offers: keeping its sessions, deleting them, naming its
 * directory if it's a clone orbit made, as that goes too, or cancelling.
 */
export function listRemoveChoices(entry: Removed): string[] {
  const purge = entry.managed
    ? `${PURGE_CHOICE}, and its clone directory ${entry.path}`
    : PURGE_CHOICE;
  return [KEEP_CHOICE, purge, CANCEL_CHOICE];
}

/**
 * The `RemoveWorkspace` removing `entry`'s workspace as `choice`, one of `listRemoveChoices`,
 * says: keeping its sessions, or deleting them too; none on cancelling, or a choice not offered.
 */
export function decideRemoval(entry: Removed, choice: string): RemoveWorkspace | null {
  const index = listRemoveChoices(entry).indexOf(choice);
  if (index !== 0 && index !== 1) {
    return null;
  }
  return { type: "remove_workspace", workspace: entry.id, purge: index === 1 };
}
