/** Moving between the windows with `h`/`j`/`k`/`l`, as the TUI's `Windows` does. */

import { type AppEvent, type AppState, isPicking } from "../state/app";
import { neighbors } from "../view/windows";
import type { Binding } from "./bindings";

/**
 * The keys moving between windows in `state`, told to `dispatch`, viewing a session with no
 * picker open: each of `h`/`j`/`k`/`l` selects the window it reaches from the one selected.
 */
export function bindWindowKeys(state: AppState, dispatch: (event: AppEvent) => void): Binding[] {
  if (isPicking(state) || state.place.session === null) {
    return [];
  }
  const moves = neighbors(state.selected, state.detail.kind === "open", state.sidebar);
  return Object.entries(moves).map(([key, window]) => ({
    key,
    run: () => dispatch({ kind: "windowSelected", window }),
  }));
}
