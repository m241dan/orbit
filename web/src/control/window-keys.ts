/** Moving between the windows with `h`/`j`/`k`/`l`, as the TUI's `Windows` does. */

import type { AppEvent, AppState } from "../state/app";
import { listPanelWindows } from "../view/panels";
import { neighbors } from "../view/windows";
import type { Binding } from "./bindings";

/**
 * The keys moving between windows in `state`, told to `dispatch`: each of `h`/`j`/`k`/`l`
 * selects the window it reaches from the one selected, past those the right panel's tab doesn't
 * show, Flow standing in for the conversation and the prompt while it shows.
 */
export function bindWindowKeys(state: AppState, dispatch: (event: AppEvent) => void): Binding[] {
  const moves = neighbors(
    state.selected,
    state.detail.kind === "open",
    state.sidebar,
    listPanelWindows(state.panelView),
    state.flow.view,
  );
  return Object.entries(moves).map(([key, window]) => ({
    key,
    run: () => dispatch({ kind: "windowSelected", window }),
  }));
}
