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

export type FoldShow = "selected" | "open";

export type FlowDimension = "2d" | "3d";

export const FLOW_3D_KEY = "orbit.flow3d";

export const FLOW_WINDOW_KEY = "orbit.flowWindow";

export interface Flow {
  readonly view: CentreView;
  readonly tab: FlowTab;
  readonly filter: FlowFilter;
  readonly fold: FoldShow | null;
  readonly dimension: FlowDimension;
  readonly webgl: WebGLSupport;
  readonly window: FlowWindow;
}

export const NO_FLOW: Flow = {
  view: "conversation",
  tab: "metro",
  filter: "all",
  fold: null,
  dimension: "2d",
  webgl: "missing",
  window: "live",
};

export function startFlow(
  stored: string | null,
  webgl: WebGLSupport,
  storedWindow: string | null,
): Flow {
  const dimension = stored === "3d" && webgl === "available" ? "3d" : "2d";
  const window = storedWindow === "session" ? "session" : "live";
  return { ...NO_FLOW, dimension, webgl, window };
}

export function switchDimension(dimension: FlowDimension): FlowDimension {
  return dimension === "2d" ? "3d" : "2d";
}

export function isFoldChosen(flow: Flow): boolean {
  return flow.fold !== null;
}

export function switchCentreView(view: CentreView): CentreView {
  return view === "conversation" ? "flow" : "conversation";
}

export function stepFlowItem(
  order: readonly string[],
  selected: string | null,
  by: 1 | -1,
): string | null {
  const at = order.indexOf(selected ?? "");
  const index = at === -1 ? 0 : Math.max(0, Math.min(at + by, order.length - 1));
  return order[index] ?? null;
}

export type FlowDrawing =
  | { readonly tab: "orbital"; readonly orbital: Orbital; readonly strips: OrbitalStrips }
  | { readonly tab: "metro"; readonly metro: Metro }
  | { readonly tab: "trace"; readonly trace: Trace };

export type FlowLook = "live" | "dimmed";

export function findFlowLook(link: LinkState | null): FlowLook {
  return link === null || link.kind === "connected" ? "live" : "dimmed";
}
