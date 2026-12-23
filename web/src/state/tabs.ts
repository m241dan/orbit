import type { EventEnvelope } from "../protocol";
import {
  findShownTab,
  markUnread,
  stepConversation,
  stepTab,
  type Tab,
  type Thinking,
} from "../view/tabs";
import type { Entry } from "./conversation";

export interface TabView {
  readonly active: string | null;
  readonly before: string | null;
  readonly unread: readonly string[];
  readonly thinking: Thinking;
}

export const NO_TAB_VIEW: TabView = { active: null, before: null, unread: [], thinking: "shown" };

export function showTab(view: TabView, key: string | null): TabView {
  return { ...view, active: key, unread: view.unread.filter((each) => each !== key) };
}

export function cycleTab(view: TabView, tabs: readonly Tab[], step: 1 | -1): TabView {
  return showTab(view, stepTab(tabs, findShownTab(tabs, view.active).key, step));
}

export function cycleConversations(view: TabView, tabs: readonly Tab[]): TabView {
  const { active, before } = stepConversation(
    tabs,
    findShownTab(tabs, view.active).key,
    view.before,
  );
  return { ...showTab(view, active), before };
}

export function toggleThinking(view: TabView): TabView {
  return { ...view, thinking: view.thinking === "shown" ? "hidden" : "shown" };
}

const QUIET: ReadonlySet<EventEnvelope["payload"]["type"]> = new Set([
  "message_sent",
  "agent_started",
  "agent_exited",
]);

export function markOutput(
  view: TabView,
  type: EventEnvelope["payload"]["type"],
  before: readonly Entry[],
  after: readonly Entry[],
): TabView {
  if (before === after || QUIET.has(type)) {
    return view;
  }
  const offset = Math.max(
    0,
    before.findIndex((entry) => entry.id === after[0]?.id),
  );
  const changed = after
    .filter((entry, index) => entry !== before[index + offset])
    .map((entry) => entry.tab);
  const unread = markUnread(view.unread, changed, view.active);
  return unread === view.unread ? view : { ...view, unread };
}
