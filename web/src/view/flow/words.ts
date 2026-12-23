import type { FlowDimension } from "../../state/flow";
import type { CentreView } from "../windows";
import { countNoun, wordByCount } from "../wording";
import type { Orbital3dState } from "./orbital3d";
import type { FlowWindow } from "./window";

export const FLOW_LABEL = "Flow";

export const FLOW_TABS_LABEL = "Flow tabs";

export const FLOW_FILTERS_LABEL = "Filters";

export const NO_FLOW_TASKS = "No tasks yet. Ask the planner for some.";

export const VIEWS_LABEL = "View";

export const CENTRE_VIEWS: readonly { readonly view: CentreView; readonly label: string }[] = [
  { view: "conversation", label: "Conversation" },
  { view: "flow", label: FLOW_LABEL },
];

export function wordFlowItem(id: string, title: string): string {
  return `#${id} ${title}`;
}

export function wordLeftOut(count: number, keeper: string, limit: number): string | null {
  if (count === 0) {
    return null;
  }
  const verb = wordByCount(count, "isn't", "aren't");
  return `${countNoun(count, "earlier task")} ${verb} shown; ${keeper} keeps the latest ${limit}.`;
}

export function wordLandedEarlier(count: number): string {
  return `${count} landed earlier`;
}

export const DIMENSIONS_LABEL = "Drawing";

export const FLOW_DIMENSIONS: readonly {
  readonly dimension: FlowDimension;
  readonly label: string;
}[] = [
  { dimension: "2d", label: "2D" },
  { dimension: "3d", label: "3D" },
];

export const WINDOWS_LABEL = "Window";

export const FLOW_WINDOWS: readonly {
  readonly window: FlowWindow;
  readonly label: string;
}[] = [
  { window: "live", label: "Live" },
  { window: "session", label: "Session" },
];

export const NEEDS_WEBGL = "3D needs WebGL";

export const ORBITAL_SCENE_LABEL = "Orbital in 3D";

export const ORBITAL_LEGEND_STATES: readonly {
  readonly state: Orbital3dState;
  readonly label: string;
}[] = [
  { state: "running", label: "running, pulsing" },
  { state: "landed", label: "landed" },
  { state: "failed", label: "failed a gate" },
  { state: "held", label: "held by a finding" },
];

export const STATE_WORDS: Readonly<Record<Orbital3dState, string>> = {
  waiting: "waiting",
  running: "running",
  landed: "landed",
  failed: "failed",
  held: "held",
};

export const TOWER_TITLE = "Lens tower, bottom to top";

export const METRO_SCENE_LABEL = "Metro in 3D";

export const METRO_LEGEND_TITLE = "Time runs left to right";
export const METRO_LEGEND_TEXT =
  "Each task leaves the trunk when its work starts, rides its own lane on the inner ring past its stations, and rejoins it when its work ends; its review rides the outer ring, so reviews never crowd the work. The plane at the right is now.";

export const METRO_LEGEND_KINDS: readonly { readonly token: string; readonly label: string }[] = [
  { token: "--role-2", label: "work, in its task's colour" },
  { token: "--role-4", label: "lens review" },
  { token: "--warn", label: "fix, branching from where it was filed" },
  { token: "--error", label: "failed" },
  { token: "--running", label: "an agent working now" },
];

export const TRACE_SCENE_LABEL = "Trace in 3D";

export const TRACE_CARD_TITLE = "Where the tokens went";
export const TRACE_CARD_TEXT = "Height is tokens, length is wall time.";

export const NOW_LABEL = "now";

export const MERGES_HELD = "merges held";
