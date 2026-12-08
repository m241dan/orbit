/** The conversation's keys: moving between its tabs, and hiding agents' thinking. */

import type { AppEvent, WindowName } from "../state/app";
import type { Binding } from "./bindings";

/** The key showing the next conversational role's tab. */
export const CYCLE_CONVERSATIONS_KEY = "alt+t";

/**
 * The conversation's keys, told to `dispatch`, as the TUI binds them with the window `active`
 * active, if any: `alt+t` shows the next conversational role's tab; with no window active, `tab`
 * and `shift+tab` show the next tab and the one before; and with none or the conversation active,
 * `t` hides agents' thinking, or shows it again.
 */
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
