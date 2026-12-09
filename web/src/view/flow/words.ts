/** What the Flow view and the top bar's switch call their parts, and what Flow says. */

import type { CentreView } from "../windows";

/** The label of Flow's drawing area. */
export const FLOW_LABEL = "Flow";

/** The label of Flow's tablist of tabs. */
export const FLOW_TABS_LABEL = "Flow tabs";

/** The label of Flow's group of filter chips. */
export const FLOW_FILTERS_LABEL = "Filters";

/** What Flow's drawing area says while the session has no tasks. */
export const NO_FLOW_TASKS = "No tasks yet. Ask the planner for some.";

/** The label of the top bar's switch between the conversation and Flow. */
export const VIEWS_LABEL = "View";

/** The top bar's switch, each view in order with its label. */
export const CENTRE_VIEWS: readonly { readonly view: CentreView; readonly label: string }[] = [
  { view: "conversation", label: "Conversation" },
  { view: "flow", label: FLOW_LABEL },
];

/** How a task's item reads in Flow until its tab draws it: `#8 Fix the parser`. */
export function wordFlowItem(id: string, title: string): string {
  return `#${id} ${title}`;
}
