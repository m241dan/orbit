import type { AppEvent, AppState } from "../state/app";
import { listPanelWindows } from "../view/panels";
import { neighbors } from "../view/windows";
import type { Binding } from "./bindings";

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
