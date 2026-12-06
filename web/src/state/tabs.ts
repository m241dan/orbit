/**
 * How the user views the conversation's tabs: the tab shown, where jumping between the
 * conversational roles' tabs goes back to, the tabs with output not yet seen, and whether
 * agents' thinking shows.
 */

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

/**
 * The tabs as the user views them: the key of the one `active` (`null` for All), the tab shown
 * `before` jumping to the conversational roles' tabs, the keys of those with output not yet
 * seen, `unread`, and whether agents' `thinking` shows.
 */
export interface TabView {
  readonly active: string | null;
  readonly before: string | null;
  readonly unread: readonly string[];
  readonly thinking: Thinking;
}

/** All shown, nothing unread, and thinking shown. */
export const NO_TAB_VIEW: TabView = { active: null, before: null, unread: [], thinking: "shown" };

/** `view` showing the tab keyed `key`, its output seen. */
export function showTab(view: TabView, key: string | null): TabView {
  return { ...view, active: key, unread: view.unread.filter((each) => each !== key) };
}

/** `view` showing the tab `step` along from the one shown among `tabs`, wrapping round. */
export function cycleTab(view: TabView, tabs: readonly Tab[], step: 1 | -1): TabView {
  return showTab(view, stepTab(tabs, findShownTab(tabs, view.active).key, step));
}

/**
 * `view` showing the next conversational role's tab among `tabs`, the planner's first, and from
 * the last, the tab shown before.
 */
export function cycleConversations(view: TabView, tabs: readonly Tab[]): TabView {
  const { active, before } = stepConversation(
    tabs,
    findShownTab(tabs, view.active).key,
    view.before,
  );
  return { ...showTab(view, active), before };
}

/** `view` with agents' thinking hidden if it showed, else shown. */
export function toggleThinking(view: TabView): TabView {
  return { ...view, thinking: view.thinking === "shown" ? "hidden" : "shown" };
}

/** Events whose entries aren't new output: the user's prompts, and agents starting and exiting. */
const QUIET: ReadonlySet<EventEnvelope["payload"]["type"]> = new Set([
  "message_sent",
  "agent_started",
  "agent_exited",
]);

/**
 * `view` once a live event of type `type` turned the entries `before` into `after`: the tabs of
 * the entries it added or changed unread, but the one shown and those of quiet events. Entries
 * dropped from the front of `before` don't count, nor shift those that follow them.
 */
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
