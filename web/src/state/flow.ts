/**
 * The centre's view, Conversation or Flow, and how the user has the Flow view: its tab, its
 * filter, its window and the shown tab's summary of earlier work, if chosen, kept across Snapshots. The task selected in Flow is the task list's highlight, as
 * `findFlowSelection` in `app.ts` reads it; what Flow draws of it is in `flow-view.ts`.
 */

import type { LinkState } from "../link/state";
import type { WebGLSupport } from "../link/webgl";
import type { FlowFilter, FlowTab } from "../view/flow/filters";
import type { Metro } from "../view/flow/metro";
import type { Orbital } from "../view/flow/orbital";
import type { OrbitalStrips } from "../view/flow/orbital3d";
import type { Trace } from "../view/flow/trace";
import type { FlowWindow } from "../view/flow/window";
import type { CentreView } from "../view/windows";

export type { WebGLSupport } from "../link/webgl";
export type { FlowWindow } from "../view/flow/window";
export type { CentreView } from "../view/windows";

/**
 * How the shown tab's summary of earlier work, Orbital's landed spoke, is chosen: `selected` in
 * Flow, or `open`, its Landed card shown.
 */
export type FoldShow = "selected" | "open";

/** How Flow draws its tabs: flat, `2d`, in SVG, or `3d`, in WebGL. */
export type FlowDimension = "2d" | "3d";

/** The key the user's choice of 2D or 3D is kept under in the browser's storage. */
export const FLOW_3D_KEY = "orbit.flow3d";

/** The key the user's choice of Live or Session is kept under in the browser's storage. */
export const FLOW_WINDOW_KEY = "orbit.flowWindow";

/**
 * The centre's `view`, and the Flow view as the user has it: its `tab`, its `filter`, how the
 * shown tab's summary of earlier work shows, if chosen, `fold`, which moving the task list's
 * highlight, or the filter, or showing another tab or window clears, its `dimension`, whether the
 * browser has `webgl`, and its `window`, Live or Session.
 */
export interface Flow {
  readonly view: CentreView;
  readonly tab: FlowTab;
  readonly filter: FlowFilter;
  readonly fold: FoldShow | null;
  readonly dimension: FlowDimension;
  readonly webgl: WebGLSupport;
  readonly window: FlowWindow;
}

/** The centre as the app starts: the conversation, Flow on Metro in 2D and Live, filtering nothing. */
export const NO_FLOW: Flow = {
  view: "conversation",
  tab: "metro",
  filter: "all",
  fold: null,
  dimension: "2d",
  webgl: "missing",
  window: "live",
};

/**
 * Flow as the app starts, with the choice `stored` under `FLOW_3D_KEY` and `storedWindow` under
 * `FLOW_WINDOW_KEY`: in 3D when `3d` is stored and the browser has `webgl`, else in 2D; in Session
 * when `session` is stored, else Live.
 */
export function startFlow(
  stored: string | null,
  webgl: WebGLSupport,
  storedWindow: string | null,
): Flow {
  const dimension = stored === "3d" && webgl === "available" ? "3d" : "2d";
  const window = storedWindow === "session" ? "session" : "live";
  return { ...NO_FLOW, dimension, webgl, window };
}

/** The dimension `v` switches Flow to from `dimension`. */
export function switchDimension(dimension: FlowDimension): FlowDimension {
  return dimension === "2d" ? "3d" : "2d";
}

/** Whether `flow` has the shown tab's summary of earlier work chosen. */
export function isFoldChosen(flow: Flow): boolean {
  return flow.fold !== null;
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

/**
 * What Flow's drawing area draws: Orbital's spokes, with each spoke's lens strip for its 3D,
 * Metro's map, or Trace's gates and waterfall.
 */
export type FlowDrawing =
  | { readonly tab: "orbital"; readonly orbital: Orbital; readonly strips: OrbitalStrips }
  | { readonly tab: "metro"; readonly metro: Metro }
  | { readonly tab: "trace"; readonly trace: Trace };

/** How the Flow view's drawing looks: `live`, or `dimmed` while the link is down. */
export type FlowLook = "live" | "dimmed";

/** How the Flow view's drawing looks over `link`: dimmed while it's down, keeping its last state. */
export function findFlowLook(link: LinkState | null): FlowLook {
  return link === null || link.kind === "connected" ? "live" : "dimmed";
}
