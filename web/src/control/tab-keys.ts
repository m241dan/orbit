import type { AppEvent, WindowName } from "../state/app";
import type { Binding } from "./bindings";

export const CYCLE_CONVERSATIONS_KEY = "alt+t";

export function bindTabKeys(
  dispatch: (event: AppEvent) => void,
  active: WindowName | null,
): Binding[] {
  const cycling: Binding[] = [
    { key: "tab", run: () => dispatch({ kind: "tabCycled", by: 1 }), description: "Next tab" },
    { key: "shift+tab", run: () => dispatch({ kind: "tabCycled", by: -1 }) },
  ];
  const thinking: Binding = {
    key: "t",
    run: () => dispatch({ kind: "thinkingToggled" }),
    description: "Thinking",
  };
  return [
    ...(active === null ? cycling : []),
    {
      key: CYCLE_CONVERSATIONS_KEY,
      run: () => dispatch({ kind: "conversationsCycled" }),
      description: "Conversations",
    },
    ...(active === null || active === "conversation" ? [thinking] : []),
  ];
}
