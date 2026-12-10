/** What the Flow view and the top bar's switch call their parts, and what Flow says. */

import type { FlowDimension } from "../../state/flow";
import type { CentreView } from "../windows";
import { countNoun, wordByCount } from "../wording";
import type { Orbital3dState } from "./orbital3d";
import type { FlowWindow } from "./window";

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

/**
 * The earlier tasks left out past a drawing's limit, `count` of them, as `keeper`, which keeps the
 * latest `limit`, says it: none for none.
 */
export function wordEarlier(count: number, keeper: string, limit: number): string | null {
  if (count === 0) {
    return null;
  }
  const verb = wordByCount(count, "isn't", "aren't");
  return `${countNoun(count, "earlier task")} ${verb} shown; ${keeper} keeps the latest ${limit}.`;
}

/** How a tab's summary of the work that landed before Live's window reads: `3 landed earlier`. */
export function wordLandedEarlier(count: number): string {
  return `${count} landed earlier`;
}

/** The label of the tool row's switch between 2D and 3D. */
export const DIMENSIONS_LABEL = "Drawing";

/** The tool row's switch between 2D and 3D, each in order with its label. */
export const FLOW_DIMENSIONS: readonly {
  readonly dimension: FlowDimension;
  readonly label: string;
}[] = [
  { dimension: "2d", label: "2D" },
  { dimension: "3d", label: "3D" },
];

/** The label of the tool row's switch between Live and Session. */
export const WINDOWS_LABEL = "Window";

/** The tool row's switch between Live and Session, each in order with its label. */
export const FLOW_WINDOWS: readonly {
  readonly window: FlowWindow;
  readonly label: string;
}[] = [
  { window: "live", label: "Live" },
  { window: "session", label: "Session" },
];

/** What the 3D switch's tooltip says while the browser has no WebGL. */
export const NEEDS_WEBGL = "3D needs WebGL";

/** The label of Orbital's drawing in 3D. */
export const ORBITAL_SCENE_LABEL = "Orbital in 3D";

/** The spoke states Orbital's legend in 3D lists, in order, each with its label. */
export const ORBITAL_LEGEND_STATES: readonly {
  readonly state: Orbital3dState;
  readonly label: string;
}[] = [
  { state: "running", label: "running, pulsing" },
  { state: "landed", label: "landed" },
  { state: "failed", label: "failed a gate" },
  { state: "held", label: "held by a finding" },
];

/** How the selected task's card in Orbital's 3D names each state. */
export const STATE_WORDS: Readonly<Record<Orbital3dState, string>> = {
  waiting: "waiting",
  running: "running",
  landed: "landed",
  failed: "failed",
  held: "held",
};

/** What the selected task's card in Orbital's 3D says over its lens strip. */
export const TOWER_TITLE = "Lens tower, bottom to top";

/** The label of Metro's drawing in 3D. */
export const METRO_SCENE_LABEL = "Metro in 3D";

/** The title of Metro's legend in 3D, and what it says of the tunnel. */
export const METRO_LEGEND_TITLE = "Time runs left to right";
export const METRO_LEGEND_TEXT =
  "Each task leaves the trunk when its work starts, rides its own lane on the inner ring past its stations, and rejoins it when its work ends; its review rides the outer ring, so reviews never crowd the work. The plane at the right is now.";

/** The line kinds Metro's legend in 3D lists, each with the colour variable it's drawn in. */
export const METRO_LEGEND_KINDS: readonly { readonly token: string; readonly label: string }[] = [
  { token: "--role-2", label: "work, in its task's colour" },
  { token: "--role-4", label: "lens review" },
  { token: "--warn", label: "fix, branching from where it was filed" },
  { token: "--error", label: "failed" },
  { token: "--running", label: "an agent working now" },
];

/** The label of Trace's drawing in 3D. */
export const TRACE_SCENE_LABEL = "Trace in 3D";

/** The title of Trace's card in 3D, and what it says of the skyline. */
export const TRACE_CARD_TITLE = "Where the tokens went";
export const TRACE_CARD_TEXT = "Height is tokens, length is wall time.";

/** The label of the `now` plane in Trace's skyline. */
export const NOW_LABEL = "now";

/** The marker over the tasks merges wait on, in Trace's skyline, while merges are held. */
export const MERGES_HELD = "merges held";
