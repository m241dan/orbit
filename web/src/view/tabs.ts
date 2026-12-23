import type { AgentEntry, RunningAgent, TaskState, TriggerEntry } from "../protocol";
import { findRole } from "./tasks";
import { PLANNER } from "./transcript";
import { without } from "./turns";

export const ALL_TAB_LABEL = "All";

export const PINNED_ROLES: readonly string[] = [PLANNER, "experimenter", "coder", "reviewer"];

export const PLANNER_LANE = "planner";

export const TRIGGER_TAB_PREFIX = "tab:";

export interface Layout {
  readonly triggers: readonly TriggerEntry[];
  readonly agents: readonly AgentEntry[];
}

export const NO_LAYOUT: Layout = { triggers: [], agents: [] };

export interface PinnedTab {
  readonly key: string;
  readonly role: string;
  readonly lane: string | null;
}

export type Seated = Pick<RunningAgent, "agent_id" | "role" | "tab">;

export type TabGroup = "role" | "trigger" | "temporary";

export type TabActivity = "running" | "idle";

export type TabSeen = "unread" | "seen";

export interface Tab {
  readonly key: string | null;
  readonly name: string;
  readonly group: TabGroup;
  readonly activity: TabActivity;
  readonly seen: TabSeen;
  readonly lane: string | null;
}

export const ALL_TAB: Tab = {
  key: null,
  name: ALL_TAB_LABEL,
  group: "role",
  activity: "idle",
  seen: "seen",
  lane: null,
};

export function triggerTabKey(tab: string): string {
  return `${TRIGGER_TAB_PREFIX}${tab}`;
}

export function isTriggerTab(key: string | null): boolean {
  return key?.startsWith(TRIGGER_TAB_PREFIX) === true;
}

export function triggerTabs(triggers: readonly TriggerEntry[]): string[] {
  return [...new Set(triggers.flatMap((trigger) => (trigger.tab ? [trigger.tab] : [])))];
}

function queuedRoles(triggers: readonly TriggerEntry[]): Set<string> {
  return new Set(triggers.flatMap((trigger) => trigger.roles ?? []));
}

export function tabbedRoles(triggers: readonly TriggerEntry[]): Set<string> {
  const untabbed = queuedRoles(triggers.filter((trigger) => !trigger.tab));
  const tabbed = queuedRoles(triggers.filter((trigger) => trigger.tab));
  return new Set([...tabbed].filter((role) => !untabbed.has(role)));
}

export function conversationLanes(agents: readonly AgentEntry[]): Record<string, string> {
  const listed = agents.filter((agent) => agent.conversational);
  return Object.fromEntries([
    [PLANNER, PLANNER_LANE],
    ...listed.map((agent) => [agent.name, agent.lane ?? "work"]),
  ]);
}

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

export function pinnedKeys(layout: Layout): ReadonlySet<string> {
  return new Set(listPinnedTabs(layout).map((tab) => tab.key));
}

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

export function taskTabKey(state: TaskState | null, layout: Layout): string | null {
  if (state === null) {
    return null;
  }
  const role = findRole(state);
  const trigger = layout.triggers.find((each) => each.name === state.origin);
  const tab = trigger?.roles?.includes(role) === true ? trigger.tab : null;
  return pinnedKey(role, tab, pinnedKeys(layout));
}

export function numberByRole(keyed: readonly (readonly [key: string, role: string])[]): string[] {
  const keys = keyed.map(([key]) => key);
  return keyed.map(([, role], index) => nameAmong(keys, index, role));
}

function nameAmong(keys: readonly string[], index: number, role: string): string {
  const count = keys.slice(0, index + 1).filter((key) => key === keys[index]).length;
  return count === 1 ? role : `${role} ${count}`;
}

export interface Seating {
  readonly agents: readonly Seated[];
  readonly routes: Readonly<Record<string, string>>;
  readonly names: Readonly<Record<string, string>>;
}

export const NO_SEATING: Seating = { agents: [], routes: {}, names: {} };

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

function mapRoutes(agents: readonly Seated[], pinned: ReadonlySet<string>): Record<string, string> {
  return Object.fromEntries(
    agents.flatMap((agent) => {
      const key = pinnedKey(agent.role, agent.tab, pinned);
      return key === null ? [] : [[agent.agent_id, key]];
    }),
  );
}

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

export function unseatAgent(seating: Seating, id: string, pinned: ReadonlySet<string>): Seating {
  const agents = seating.agents.filter((each) => each.agent_id !== id);
  return { ...seating, agents, names: { ...seating.names, ...speakerNames(agents, pinned) } };
}

export function tabKey(agent: string | null, seating: Seating): string | null {
  return agent === null ? null : (seating.routes[agent] ?? agent);
}

interface Unnamed {
  readonly key: string;
  readonly role: string;
  readonly group: TabGroup;
  readonly lane: string | null;
  readonly activity: TabActivity;
}

function findPinnedGroup(key: string): TabGroup {
  return isTriggerTab(key) ? "trigger" : "role";
}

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

function isPinnedRunning(
  tab: PinnedTab,
  writing: readonly (string | null)[],
  busy: Readonly<Record<string, boolean>>,
): boolean {
  return tab.lane === null ? writing.includes(tab.key) : busy[tab.lane] === true;
}

export function isGroupStart(tabs: readonly Tab[], index: number): boolean {
  const before = tabs[index - 1];
  return before !== undefined && before.group !== tabs[index]?.group;
}

export function wordTabDots(tab: Tab): string | null {
  const words = [
    ...(tab.activity === "running" ? ["at work"] : []),
    ...(tab.seen === "unread" ? ["unread output"] : []),
  ];
  return words.length === 0 ? null : `${tab.name}: ${words.join(", ")}`;
}

export function findShownTab(tabs: readonly Tab[], active: string | null): Tab {
  return tabs.find((tab) => tab.key === active) ?? ALL_TAB;
}

export function stepTab(tabs: readonly Tab[], active: string | null, step: 1 | -1): string | null {
  const at = Math.max(
    0,
    tabs.findIndex((tab) => tab.key === active),
  );
  return tabs[(at + step + tabs.length) % tabs.length]?.key ?? null;
}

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

export type Thinking = "shown" | "hidden";

export type Scope = "all" | "tab";

export interface Filed {
  readonly tab: string | null;
  readonly turn: string | null;
  readonly scope: Scope;
}

/** Tab-scoped entries must lead `entries`; returns `entries` itself when it leaves none out. */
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

export const TABS_LABEL = "Tabs";
