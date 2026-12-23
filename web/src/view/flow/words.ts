import type { CentreView } from "../../state/flow";
import { countNoun, wordByCount } from "../wording";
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

export const WINDOWS_LABEL = "Window";

export const FLOW_WINDOWS: readonly {
  readonly window: FlowWindow;
  readonly label: string;
}[] = [
  { window: "live", label: "Live" },
  { window: "session", label: "Session" },
];
