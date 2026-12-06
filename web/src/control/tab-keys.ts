/** The conversation's keys: moving between its tabs, and hiding agents' thinking. */

import type { AppEvent, AppState } from "../state/app";
import type { Binding } from "./bindings";

/**
 * The conversation's keys in `state`, told to `dispatch`, while it shows and no picker is open:
 * `tab` and `shift+tab` show the next tab and the one before, `alt+t` the next conversational
 * role's, and `t` hides agents' thinking, or shows it again.
 */
export function tabKeys(state: AppState, dispatch: (event: AppEvent) => void): Binding[] {
  const picking = state.picker.kind === "open" || state.sessions.kind === "open";
  if (picking || state.place.workspace === null) {
    return [];
  }
  return [
    { key: "tab", run: () => dispatch({ kind: "tabCycled", by: 1 }) },
    { key: "shift+tab", run: () => dispatch({ kind: "tabCycled", by: -1 }) },
    { key: "alt+t", run: () => dispatch({ kind: "conversationsCycled" }) },
    { key: "t", run: () => dispatch({ kind: "thinkingToggled" }) },
  ];
}
