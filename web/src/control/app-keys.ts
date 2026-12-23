import { type AppEvent, type AppState, isPicking } from "../state/app";
import type { Binding } from "./bindings";

export const SWITCH_WORKSPACE_KEY = "alt+w";

export const SEARCH_SESSIONS_KEY = "ctrl+p";

export const TOGGLE_SIDEBAR_KEY = "ctrl+b";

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

export function isWatching(state: AppState): boolean {
  return isPicking(state);
}
