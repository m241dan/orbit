import type { LinkState } from "../link/state";
import type { FlowFilter, FlowTab } from "../view/flow/filters";
import type { Metro } from "../view/flow/metro";
import type { Orbital } from "../view/flow/orbital";
import type { Trace } from "../view/flow/trace";
import type { FlowWindow } from "../view/flow/window";
import type { CentreView } from "../view/windows";

export type { FlowWindow } from "../view/flow/window";
export type { CentreView } from "../view/windows";

export type FoldShow = "selected" | "open";

export const FLOW_WINDOW_KEY = "orbit.flowWindow";

export interface Flow {
  readonly view: CentreView;
  readonly tab: FlowTab;
  readonly filter: FlowFilter;
  readonly fold: FoldShow | null;
  readonly window: FlowWindow;
}

export const NO_FLOW: Flow = {
  view: "conversation",
  tab: "metro",
  filter: "all",
  fold: null,
  window: "live",
};

export function startFlow(storedWindow: string | null): Flow {
  const window = storedWindow === "session" ? "session" : "live";
  return { ...NO_FLOW, window };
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
  | { readonly tab: "orbital"; readonly orbital: Orbital }
  | { readonly tab: "metro"; readonly metro: Metro }
  | { readonly tab: "trace"; readonly trace: Trace };

export type FlowLook = "live" | "dimmed";

export function findFlowLook(link: LinkState | null): FlowLook {
  return link === null || link.kind === "connected" ? "live" : "dimmed";
}
