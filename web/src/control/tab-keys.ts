import type { AppEvent } from "../state/app";
import type { Binding } from "./bindings";

export const CYCLE_CONVERSATIONS_KEY = "alt+t";

export function bindTabKeys(dispatch: (event: AppEvent) => void): Binding[] {
  return [
    { key: "tab", run: () => dispatch({ kind: "tabCycled", by: 1 }), description: "Next tab" },
    { key: "shift+tab", run: () => dispatch({ kind: "tabCycled", by: -1 }) },
    {
      key: CYCLE_CONVERSATIONS_KEY,
      run: () => dispatch({ kind: "conversationsCycled" }),
      description: "Conversations",
    },
    { key: "t", run: () => dispatch({ kind: "thinkingToggled" }), description: "Thinking" },
  ];
}
