/**
 * The conversation's tabs, ported from `orbit_tui.view.tabs` and `orbit_tui.view.tab_strip`:
 * which tabs the strip has, which tab each agent's entries and each task's notes go under, who
 * speaks in a trigger's tab, how tabs are named, grouped and marked, and how the user moves
 * between them.
 */

import type { AgentEntry, RunningAgent, TaskState, TriggerEntry } from "../protocol";
import { findRole } from "./tasks";
import { PLANNER } from "./transcript";
import { without } from "./turns";

/** The fixed first tab, showing every conversation. */
export const ALL_TAB_LABEL = "All";

/** The built-in roles, in strip order, that each have a pinned tab shared by all their agents. */
export const PINNED_ROLES: readonly string[] = [PLANNER, "experimenter", "coder", "reviewer"];

/** The lane the planner answers in until a catalog says otherwise. */
export const PLANNER_LANE = "planner";

/** Leads the key of a trigger's tab, so it can't be taken for an agent's id or a role's name. */
export const TRIGGER_TAB_PREFIX = "tab:";

/**
 * What the pinned tabs follow: the catalog's `triggers`, and the `agents` of the workspace the
 * app is on, whose conversational roles each have a tab.
 */
export interface Layout {
  readonly triggers: readonly TriggerEntry[];
  readonly agents: readonly AgentEntry[];
}

/** The tabs before any catalog: the built-in roles' alone. */
export const NO_LAYOUT: Layout = { triggers: [], agents: [] };

/**
 * A pinned tab, by `key` (a role's name, or a trigger's tab's), labelled by `role`, and, for a
 * conversational role's, the `lane` its role answers in.
 */
export interface PinnedTab {
  readonly key: string;
  readonly role: string;
  readonly lane: string | null;
}

/** An agent running, as the tabs place it: its id, role, and the tab its trigger names. */
export type Seated = Pick<RunningAgent, "agent_id" | "role" | "tab">;

/**
 * Which group of the strip a tab sits in: All and the roles', the triggers', or the temporary
 * tabs of agents writing into none of those.
 */
export type TabGroup = "role" | "trigger" | "temporary";

/** Whether a tab's role is at work. */
export type TabActivity = "running" | "idle";

/** Whether a tab has output not yet seen. */
export type TabSeen = "unread" | "seen";

/**
 * A tab of the strip, by `key` (`null` for All), its `name`, the `group` it sits in, whether it's
 * at work, its `activity`, and whether it has output not yet `seen`, and the `lane` of a
 * conversational role's.
 */
export interface Tab {
  readonly key: string | null;
  readonly name: string;
  readonly group: TabGroup;
  readonly activity: TabActivity;
  readonly seen: TabSeen;
  readonly lane: string | null;
}

/** The All tab. */
export const ALL_TAB: Tab = {
  key: null,
  name: ALL_TAB_LABEL,
  group: "role",
  activity: "idle",
  seen: "seen",
  lane: null,
};

/** The key of the trigger's tab named `tab`. */
export function triggerTabKey(tab: string): string {
  return `${TRIGGER_TAB_PREFIX}${tab}`;
}

/** Whether `key` is a trigger's tab's. */
export function isTriggerTab(key: string | null): boolean {
  return key?.startsWith(TRIGGER_TAB_PREFIX) === true;
}

/** The tabs `triggers` name, each once, in their order. */
export function triggerTabs(triggers: readonly TriggerEntry[]): string[] {
  return [...new Set(triggers.flatMap((trigger) => (trigger.tab ? [trigger.tab] : [])))];
}

/** The roles `triggers` queue tasks for. */
function queuedRoles(triggers: readonly TriggerEntry[]): Set<string> {
  return new Set(triggers.flatMap((trigger) => trigger.roles ?? []));
}

/**
 * The roles whose agents start only from the tabbed ones of `triggers`: those a trigger with a
 * tab queues and none without one does.
 */
export function tabbedRoles(triggers: readonly TriggerEntry[]): Set<string> {
  const untabbed = queuedRoles(triggers.filter((trigger) => !trigger.tab));
  const tabbed = queuedRoles(triggers.filter((trigger) => trigger.tab));
  return new Set([...tabbed].filter((role) => !untabbed.has(role)));
}

/**
 * The lane each conversational role among `agents` answers in, by role, in their order but the
 * planner's first, which answers in its own lane unless they say otherwise.
 */
export function conversationLanes(agents: readonly AgentEntry[]): Record<string, string> {
  const listed = agents.filter((agent) => agent.conversational);
  return Object.fromEntries([
    [PLANNER, PLANNER_LANE],
    ...listed.map((agent) => [agent.name, agent.lane ?? "work"]),
  ]);
}

/**
 * The pinned tabs `layout` gives, in strip order: the built-in roles', but those of roles whose
 * agents start only from tabbed triggers unless they're conversational; then the triggers' tabs;
 * then the other conversational roles'.
 */
export function listPinnedTabs(layout: Layout): PinnedTab[] {
  const lanes = conversationLanes(layout.agents);
  const dropped = tabbedRoles(layout.triggers);
  const builtIn = PINNED_ROLES.map((role) => ({ key: role, role, lane: lanes[role] ?? null }));
  const shared = triggerTabs(layout.triggers).map((tab) => ({
    key: triggerTabKey(tab),
    role: tab,
    lane: null,
  }));
  const others = Object.entries(lanes)
    .filter(([role]) => !PINNED_ROLES.includes(role))
    .map(([role, lane]) => ({ key: role, role, lane }));
  return [
    ...builtIn.filter((tab) => tab.lane !== null || !dropped.has(tab.key)),
    ...shared,
    ...others,
  ];
}

/** The keys of the pinned tabs `layout` gives. */
export function pinnedKeys(layout: Layout): ReadonlySet<string> {
  return new Set(listPinnedTabs(layout).map((tab) => tab.key));
}

/**
 * The key of the pinned tab an agent in `role`, started by a trigger of the tab named `tab`,
 * writes into: that tab's, when it's among the `pinned` keys, else its role's, when that is;
 * `null` when it has a tab of its own.
 */
export function pinnedKey(
  role: string,
  tab: string | null | undefined,
  pinned: ReadonlySet<string>,
): string | null {
  const shared = tab ? triggerTabKey(tab) : null;
  if (shared !== null && pinned.has(shared)) {
    return shared;
  }
  return pinned.has(role) ? role : null;
}

/**
 * The key of the pinned tab the notes on the task `state` go under, as `layout` pins them: its
 * trigger's tab's, if the trigger its origin names queues its role, else its role's; `null`, for
 * All only, when it has neither or the task isn't listed.
 */
export function taskTabKey(state: TaskState | null, layout: Layout): string | null {
  if (state === null) {
    return null;
  }
  const role = findRole(state);
  const trigger = layout.triggers.find((each) => each.name === state.origin);
  const tab = trigger?.roles?.includes(role) === true ? trigger.tab : null;
  return pinnedKey(role, tab, pinnedKeys(layout));
}

/**
 * The names of the `keyed` items, each a key and its role, in order: the first of a key is
 * named by its role, and later ones of the same key numbered from 2, as `coder 2`.
 */
export function numberByRole(keyed: readonly (readonly [key: string, role: string])[]): string[] {
  const keys = keyed.map(([key]) => key);
  return keyed.map(([, role], index) => nameAmong(keys, index, role));
}

/**
 * The name of the item at `index` of those keyed `keys`, in `role`: the role for the first of its
 * key, numbered from 2 for later ones.
 */
function nameAmong(keys: readonly string[], index: number, role: string): string {
  const count = keys.slice(0, index + 1).filter((key) => key === keys[index]).length;
  return count === 1 ? role : `${role} ${count}`;
}

/**
 * The agents running and where they write: the `agents`, in the order they started, the pinned
 * tab each that has run writes into, `routes`, by agent id, and the `names` of those that wrote
 * into a trigger's tab, by agent id, the last each had, so a late entry keeps it.
 */
export interface Seating {
  readonly agents: readonly Seated[];
  readonly routes: Readonly<Record<string, string>>;
  readonly names: Readonly<Record<string, string>>;
}

/** No agent running or run. */
export const NO_SEATING: Seating = { agents: [], routes: {}, names: {} };

/**
 * The name of each of the `agents` at work in a trigger's tab among the `pinned`, by agent id:
 * its role, numbered from the second at work in that role in the same tab, as `bugs-reviewer 2`.
 */
function speakerNames(
  agents: readonly Seated[],
  pinned: ReadonlySet<string>,
): Record<string, string> {
  const tabbed = agents.flatMap((agent) => {
    const key = pinnedKey(agent.role, agent.tab, pinned);
    return isTriggerTab(key) ? [{ agent, key: JSON.stringify([key, agent.role]) }] : [];
  });
  const keys = tabbed.map(({ key }) => key);
  return Object.fromEntries(
    tabbed.map(({ agent }, index) => [agent.agent_id, nameAmong(keys, index, agent.role)]),
  );
}

/** The pinned tab each of `agents` writes into among the `pinned`, by agent id, for those that do. */
function mapRoutes(agents: readonly Seated[], pinned: ReadonlySet<string>): Record<string, string> {
  return Object.fromEntries(
    agents.flatMap((agent) => {
      const key = pinnedKey(agent.role, agent.tab, pinned);
      return key === null ? [] : [[agent.agent_id, key]];
    }),
  );
}

/**
 * The seating with the `agents` running, among the `pinned` tabs, keeping the routes and names
 * of those `earlier` has.
 */
export function seatAgents(
  agents: readonly Seated[],
  pinned: ReadonlySet<string>,
  earlier: Seating,
): Seating {
  return {
    agents,
    routes: { ...earlier.routes, ...mapRoutes(agents, pinned) },
    names: { ...earlier.names, ...speakerNames(agents, pinned) },
  };
}

/**
 * `seating` once `agent` starts, among the `pinned` tabs: at work after the others, writing into
 * its pinned tab, if any, and named afresh if that's a trigger's tab.
 */
export function seatAgent(seating: Seating, agent: Seated, pinned: ReadonlySet<string>): Seating {
  const id = agent.agent_id;
  const agents = [...seating.agents.filter((each) => each.agent_id !== id), agent];
  const key = pinnedKey(agent.role, agent.tab, pinned);
  const routes = key === null ? seating.routes : { ...seating.routes, [id]: key };
  return {
    agents,
    routes,
    names: { ...without(seating.names, id), ...speakerNames(agents, pinned) },
  };
}

/**
 * `seating` once the agent `id` exits, among the `pinned` tabs: no longer at work, keeping its
 * name, the others in a trigger's tab named afresh.
 */
export function unseatAgent(seating: Seating, id: string, pinned: ReadonlySet<string>): Seating {
  const agents = seating.agents.filter((each) => each.agent_id !== id);
  return { ...seating, agents, names: { ...seating.names, ...speakerNames(agents, pinned) } };
}

/** Which tab `agent`'s entries go under: the pinned one `seating` routes it to, else its own. */
export function tabKey(agent: string | null, seating: Seating): string | null {
  return agent === null ? null : (seating.routes[agent] ?? agent);
}

/** A tab before it's named: its key, role, group and lane, and whether its role is at work. */
interface Unnamed {
  readonly key: string;
  readonly role: string;
  readonly group: TabGroup;
  readonly lane: string | null;
  readonly activity: TabActivity;
}

/** The group of the pinned tab keyed `key`: a trigger's tab's, or a role's. */
function findPinnedGroup(key: string): TabGroup {
  return isTriggerTab(key) ? "trigger" : "role";
}

/**
 * The tabs of the strip, in order: All, the pinned tabs `layout` gives, each running while one of
 * `seating`'s agents writes into it, a conversational role's while its lane is `busy`, then a
 * temporary tab for each agent writing into none, named by role and numbered (`checker 2`), each
 * marked while it's among the `unread`.
 */
export function layOutStrip(
  layout: Layout,
  seating: Seating,
  busy: Readonly<Record<string, boolean>>,
  unread: readonly string[],
): Tab[] {
  const pinned = listPinnedTabs(layout);
  const keys = new Set(pinned.map((tab) => tab.key));
  const writing = seating.agents.map((agent) => pinnedKey(agent.role, agent.tab, keys));
  const counted = pinned.map(
    (tab): Unnamed => ({
      ...tab,
      group: findPinnedGroup(tab.key),
      activity: isPinnedRunning(tab, writing, busy) ? "running" : "idle",
    }),
  );
  const own = seating.agents
    .filter((_, index) => writing[index] === null)
    .map(
      (agent): Unnamed => ({
        key: agent.agent_id,
        role: agent.role,
        group: "temporary",
        lane: null,
        activity: "idle",
      }),
    );
  const tabs = [...counted, ...own];
  const roles = tabs.map((tab) => tab.role);
  const seen = new Set(unread);
  const named = tabs.map(
    (tab, index): Tab => ({
      key: tab.key,
      name: nameAmong(roles, index, tab.role),
      group: tab.group,
      activity: tab.activity,
      seen: seen.has(tab.key) ? "unread" : "seen",
      lane: tab.lane,
    }),
  );
  return [ALL_TAB, ...named];
}

/**
 * Whether the pinned `tab` is at work: a conversational role's while its lane is `busy`, else
 * while one of the agents writes into it, as `writing` says by the keys they write into.
 */
function isPinnedRunning(
  tab: PinnedTab,
  writing: readonly (string | null)[],
  busy: Readonly<Record<string, boolean>>,
): boolean {
  return tab.lane === null ? writing.includes(tab.key) : busy[tab.lane] === true;
}

/** Whether the tab at `index` of `tabs` starts a group of the strip, after a tab of another. */
export function isGroupStart(tabs: readonly Tab[], index: number): boolean {
  const before = tabs[index - 1];
  return before !== undefined && before.group !== tabs[index]?.group;
}

/** What `tab`'s dots say, in words, as `coder: at work, unread output`; `null` while it has none. */
export function wordTabDots(tab: Tab): string | null {
  const words = [
    ...(tab.activity === "running" ? ["at work"] : []),
    ...(tab.seen === "unread" ? ["unread output"] : []),
  ];
  return words.length === 0 ? null : `${tab.name}: ${words.join(", ")}`;
}

/** The tab of `tabs` keyed `active`, or All once there's none. */
export function findShownTab(tabs: readonly Tab[], active: string | null): Tab {
  return tabs.find((tab) => tab.key === active) ?? ALL_TAB;
}

/** The key of the tab `step` along from the one shown, `active`, among `tabs`, wrapping round. */
export function stepTab(tabs: readonly Tab[], active: string | null, step: 1 | -1): string | null {
  const at = Math.max(
    0,
    tabs.findIndex((tab) => tab.key === active),
  );
  return tabs[(at + step + tabs.length) % tabs.length]?.key ?? null;
}

/**
 * Where jumping between the conversational roles' tabs goes from the tab shown, `active`: the
 * first conversational role's (the planner's), from there each next one, and from the last, the
 * tab shown before the first, `before`, or All once it's gone; with the `before` to go back to.
 */
export function stepConversation(
  tabs: readonly Tab[],
  active: string | null,
  before: string | null,
): { readonly active: string | null; readonly before: string | null } {
  const keys = tabs.filter((tab) => tab.lane !== null).map((tab) => tab.key);
  const at = keys.indexOf(active);
  if (at === -1) {
    return { active: keys[0] ?? active, before: active };
  }
  const next = keys[at + 1];
  if (next !== undefined) {
    return { active: next, before };
  }
  return { active: findShownTab(tabs, before).key, before };
}

/** `unread` with the `keys` added, but All's (`null`) and the one shown, `active`. */
export function markUnread(
  unread: readonly string[],
  keys: readonly (string | null)[],
  active: string | null,
): readonly string[] {
  const added = keys.filter(
    (key): key is string => key !== null && key !== active && !unread.includes(key),
  );
  return added.length === 0 ? unread : [...unread, ...new Set(added)];
}

/** Whether agents' dim messages, still thinking out loud, show. */
export type Thinking = "shown" | "hidden";

/**
 * Where an entry shows: under its tab and All, or, brought by a page of its role's own events,
 * under its tab alone.
 */
export type Scope = "all" | "tab";

/**
 * What filtering reads of an entry: the tab it goes under, the turn it's thinking in, and where
 * it shows, its `scope`.
 */
export interface Filed {
  readonly tab: string | null;
  readonly turn: string | null;
  readonly scope: Scope;
}

/**
 * The `entries` the tab keyed `key` shows, All (`null`) every one but those confined to their
 * tab, leaving out the messages still thinking out loud while `thinking` is hidden; `entries`
 * themselves when it leaves none out.
 */
export function filterTabEntries<Entry extends Filed>(
  entries: readonly Entry[],
  key: string | null,
  thinking: Thinking,
): readonly Entry[] {
  if (key === null && thinking === "shown" && entries[0]?.scope !== "tab") {
    return entries;
  }
  return entries.filter(
    (entry) =>
      (key === null ? entry.scope === "all" : entry.tab === key) &&
      (thinking === "shown" || entry.turn === null),
  );
}

/** The accessible name of the strip of tabs. */
export const TABS_LABEL = "Tabs";
