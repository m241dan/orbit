/**
 * The centre's view, Conversation or Flow, and how the user has the Flow view: its tab, its
 * filter and Orbital's landed spoke, if chosen, kept across Snapshots. The task selected in Flow is the task list's highlight, as
 * `findFlowSelection` in `app.ts` reads it.
 */

import type { LinkState } from "../link/state";
import type { FlowFilter, FlowTab } from "../view/flow/filters";
import type { Metro } from "../view/flow/metro";
import type { Orbital } from "../view/flow/orbital";
import type { Trace } from "../view/flow/trace";
import type { CentreView } from "../view/windows";

export type { CentreView } from "../view/windows";

/** How Orbital's landed spoke is chosen: `selected` in Flow, or `open`, its Landed card shown. */
export type FoldShow = "selected" | "open";

/**
 * Orbital's landed spoke chosen: how it `show`s, and the task list's highlight it was chosen
 * `over`. Selecting a task moves the highlight, so the spoke stays chosen only while the
 * highlight is still the one it was chosen over.
 */
export interface FoldChoice {
  readonly show: FoldShow;
  readonly over: string | null;
}

/**
 * The centre's `view`, and the Flow view as the user has it: its `tab`, its `filter`, and
 * Orbital's landed spoke, if chosen, `fold`.
 */
export interface Flow {
  readonly view: CentreView;
  readonly tab: FlowTab;
  readonly filter: FlowFilter;
  readonly fold: FoldChoice | null;
}

/** The centre as the app starts: the conversation, Flow on Metro, filtering nothing. */
export const NO_FLOW: Flow = { view: "conversation", tab: "metro", filter: "all", fold: null };

/** Whether `flow` has Orbital's landed spoke chosen, the task list's highlight `highlighted`. */
export function isFoldChosen(flow: Flow, highlighted: string | null): boolean {
  return flow.tab === "orbital" && flow.fold !== null && flow.fold.over === highlighted;
}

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

/** What Flow's drawing area draws: Orbital's spokes, Metro's map, or Trace's gates and waterfall. */
export type FlowDrawing =
  | { readonly tab: "orbital"; readonly orbital: Orbital }
  | { readonly tab: "metro"; readonly metro: Metro }
  | { readonly tab: "trace"; readonly trace: Trace };

/** How the Flow view's drawing looks: `live`, or `dimmed` while the link is down. */
export type FlowLook = "live" | "dimmed";

/** How the Flow view's drawing looks over `link`: dimmed while it's down, keeping its last state. */
export function findFlowLook(link: LinkState | null): FlowLook {
  return link === null || link.kind === "connected" ? "live" : "dimmed";
}
