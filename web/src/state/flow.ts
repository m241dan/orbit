/**
 * The centre's view, Conversation or Flow, and how the user has the Flow view: its tab and its
 * filter, kept across Snapshots. The task selected in Flow is the task list's highlight, as
 * `findFlowSelection` in `app.ts` reads it.
 */

import type { LinkState } from "../link/state";
import type { TaskState } from "../protocol";
import {
  type FlowFilter,
  type FlowTab,
  type ListedFlowTab,
  orderFlowItems,
} from "../view/flow/filters";
import type { Metro } from "../view/flow/metro";
import type { CentreView } from "../view/windows";

export type { CentreView } from "../view/windows";

/** The centre's `view`, and the Flow view as the user has it: its `tab` and its `filter`. */
export interface Flow {
  readonly view: CentreView;
  readonly tab: FlowTab;
  readonly filter: FlowFilter;
}

/** The centre as the app starts: the conversation, Flow on Metro, filtering nothing. */
export const NO_FLOW: Flow = { view: "conversation", tab: "metro", filter: "all" };

/** The view `alt+v` switches the centre to from `view`. */
export function switchCentreView(view: CentreView): CentreView {
  return view === "conversation" ? "flow" : "conversation";
}

/**
 * The id of the item `by` steps from `selected` among `order`, kept within it: the first while
 * `selected` is none of them; none while there are none.
 */
export function stepFlowItem(
  order: readonly string[],
  selected: string | null,
  by: 1 | -1,
): string | null {
  const at = order.indexOf(selected ?? "");
  const index = at === -1 ? 0 : Math.max(0, Math.min(at + by, order.length - 1));
  return order[index] ?? null;
}

/**
 * What Flow's drawing area draws: Metro's map, or, on a tab that doesn't draw its own yet, the
 * `tasks` its filter keeps as a plain list.
 */
export type FlowDrawing =
  | { readonly tab: "metro"; readonly metro: Metro }
  | { readonly tab: ListedFlowTab; readonly tasks: readonly TaskState[] };

/** The ids of the items `drawing` shows, in the order `j`/`k` step through them. */
export function listFlowItems(drawing: FlowDrawing): readonly string[] {
  return drawing.tab === "metro" ? drawing.metro.items : orderFlowItems(drawing.tab, drawing.tasks);
}

/** How the Flow view's drawing looks: `live`, or `dimmed` while the link is down. */
export type FlowLook = "live" | "dimmed";

/** How the Flow view's drawing looks over `link`: dimmed while it's down, keeping its last state. */
export function findFlowLook(link: LinkState | null): FlowLook {
  return link === null || link.kind === "connected" ? "live" : "dimmed";
}
