/**
 * The workspace picker's wording, ported from `orbit.tui.view.workspaces`: what each workspace's
 * row says, the picker's hints, and the conversation window's title.
 */

import type { Activity, AgentRef, SessionStateChanged, SessionSummary } from "../protocol";

export const WORKSPACES_TITLE = "Workspaces";
export const READ_ONLY_NOTE = "read-only";
/** The picker's hint while `esc` closes it. */
export const LIST_HINT = "j/k move · enter open · esc close";
/** The picker's hint while the app is on no workspace, so `esc` does nothing. */
export const MUST_PICK_HINT = "j/k move · enter open";
export const CONVERSATION_TITLE = "Conversation";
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
