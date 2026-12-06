/** The conversation's keys: moving between its tabs, and hiding agents' thinking. */

import { type AppEvent, type AppState, isPicking } from "../state/app";
import type { Binding } from "./bindings";

/**
 * The conversation's keys in `state`, told to `dispatch`, while it shows and no picker is open:
 * `tab` and `shift+tab` show the next tab and the one before, `alt+t` the next conversational
 * role's, and `t` hides agents' thinking, or shows it again.
 */
export function bindTabKeys(state: AppState, dispatch: (event: AppEvent) => void): Binding[] {
  if (isPicking(state) || state.place.workspace === null) {
    return [];
  }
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
