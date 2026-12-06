/**
 * The workspace picker's workflow, as `orbit.tui.view.workspace_picker.WorkspacePicker` runs it:
 * what picking a row does, the keys it binds, and watching the control-plane stream.
 */

import type { CommandRefused } from "../protocol";
import type { AppEvent, AppState } from "../state/app";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";

/** What the workspace picker reaches: the desk to send through, and the app's state to tell. */
export interface PickerDeps {
  readonly desk: CommandDesk;
  readonly dispatch: (event: AppEvent) => void;
}

/** The event that shows `refused`, which nothing awaited, under the picker's list. */
export function noteRefused(refused: CommandRefused): AppEvent {
  return { kind: "pickerNoted", note: refused.message };
}

/**
 * Picks workspaces through `deps`: picking a row opens its session picker, and watching the
 * control-plane stream sends its `Watch`.
 */
export class WorkspacePicking {
  readonly #deps: PickerDeps;

  constructor(deps: PickerDeps) {
    this.#deps = deps;
  }

  /** Open the session picker of the workspace at `index` of those `state` lists, if there's one. */
  pick(state: AppState, index: number): void {
    const workspace = state.workspaces[index];
    if (workspace !== undefined) {
      this.#deps.dispatch({ kind: "sessionsOpened", workspace: workspace.id });
    }
  }

  /** Highlight row `index`, as a click or focus does. */
  highlight(index: number): void {
    this.#deps.dispatch({ kind: "pickerHighlighted", index });
  }

  /** Highlight row `index`, as a click or focus does, and pick it. */
  click(state: AppState, index: number): void {
    this.highlight(index);
    this.pick(state, index);
  }

  /** The keys the workspace picker binds in `state`; none while it's closed. */
  keys(state: AppState): Binding[] {
    const picker = state.picker;
    if (picker.kind === "closed") {
      return [];
    }
    const dispatch = this.#deps.dispatch;
    const move = (by: number) => () => dispatch({ kind: "pickerMoved", by });
    return [
      { key: "j", run: move(1) },
      { key: "down", run: move(1) },
      { key: "k", run: move(-1) },
      { key: "up", run: move(-1) },
      { key: "enter", run: () => this.pick(state, picker.highlighted) },
      { key: "esc", run: () => dispatch({ kind: "pickerClosed" }) },
    ];
  }

  /** Watch the control-plane stream; what stops watching it. */
  watch(): () => void {
    const desk = this.#deps.desk;
    desk.send({ type: "watch", streams: ["control_plane"] });
    return () => {
      desk.send({ type: "watch", streams: [] });
    };
  }
}
