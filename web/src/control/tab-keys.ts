/** The conversation's keys: moving between its tabs, and hiding agents' thinking. */

import type { AppEvent } from "../state/app";
import type { Binding } from "./bindings";

/**
 * The conversation's keys, told to `dispatch`: `tab` and `shift+tab` show the next tab and the
 * one before, `alt+t` the next conversational role's, and `t` hides agents' thinking, or shows it again.
 */
export function bindTabKeys(dispatch: (event: AppEvent) => void): Binding[] {
  return [
    { key: "tab", run: () => dispatch({ kind: "tabCycled", by: 1 }), description: "Next tab" },
    { key: "shift+tab", run: () => dispatch({ kind: "tabCycled", by: -1 }) },
    {
      key: "alt+t",
      run: () => dispatch({ kind: "conversationsCycled" }),
      description: "Conversations",
    },
    { key: "t", run: () => dispatch({ kind: "thinkingToggled" }), description: "Thinking" },
  ];
}
