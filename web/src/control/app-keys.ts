/**
 * The app's own keys, bound whichever window or picker is shown, and when the app watches the
 * control-plane stream.
 */

import { type AppEvent, type AppState, isPicking } from "../state/app";
import type { Binding } from "./bindings";

/** The key opening the workspace picker. */
export const SWITCH_WORKSPACE_KEY = "alt+w";

/** The key opening the session picker. */
export const SEARCH_SESSIONS_KEY = "ctrl+p";

/** The key hiding the sidebar, or showing it again. */
export const TOGGLE_SIDEBAR_KEY = "ctrl+b";

/**
 * The app's own keys in `state`, told to `dispatch`: `alt+w` opens the workspace picker,
 * `ctrl+p` the session picker of the session viewed, once there's one, `ctrl+b` hides the
 * sidebar, or shows it again, and `?` opens the sheet of keyboard shortcuts.
 */
export function bindAppKeys(state: AppState, dispatch: (event: AppEvent) => void): Binding[] {
  const { workspace, session } = state.place;
  const sessions = () => {
    if (workspace !== null && session !== null) {
      dispatch({ kind: "sessionsOpened", workspace });
    }
  };
  return [
    {
      key: SWITCH_WORKSPACE_KEY,
      run: () => dispatch({ kind: "pickerOpened" }),
      description: "Workspaces",
    },
    { key: SEARCH_SESSIONS_KEY, run: sessions, description: "Sessions" },
    {
      key: TOGGLE_SIDEBAR_KEY,
      run: () => dispatch({ kind: "sidebarToggled" }),
      description: "Sidebar",
    },
    { key: "?", run: () => dispatch({ kind: "shortcutsOpened" }), description: "Shortcuts" },
  ];
}

/** Whether `state` watches the control-plane stream: while either picker is open. */
export function isWatching(state: AppState): boolean {
  return isPicking(state);
}
