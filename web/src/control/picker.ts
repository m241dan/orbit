/**
 * The workspace picker's workflow, as `orbit.tui.view.workspace_picker.WorkspacePicker` runs it:
 * what picking a row does, the keys it binds, and watching the control-plane stream.
 */

import type { CommandRefused } from "../protocol";
import type { AppEvent, AppState } from "../state/app";
import { listWorkspaceRows } from "../view/workspaces";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";
import { ExplorerControl } from "./explorer";
import { bindMoves } from "./moves";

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
 * Picks workspaces through `deps`: picking a workspace's row opens its session picker, a clone's
 * does nothing, and `Add a path or URL…` opens the `explorer`; watching the control-plane stream
 * sends its `Watch`.
 */
export class WorkspacePicking {
  readonly #deps: PickerDeps;
  /** The explorer `Add a path or URL…` opens. */
  readonly explorer: ExplorerControl;

  constructor(deps: PickerDeps) {
    this.#deps = deps;
    this.explorer = new ExplorerControl(deps);
  }

  /**
   * Pick row `index` of those `state` lists: open its workspace's session picker, or the explorer
   * on `Add a path or URL…`; a clone's row, or one past the list, does nothing.
   */
  pick(state: AppState, index: number): void {
    const row = listWorkspaceRows(state.workspaces, state.cloning)[index];
    if (row?.kind === "workspace") {
      this.#deps.dispatch({ kind: "sessionsOpened", workspace: row.workspace.id });
    } else if (row?.kind === "add") {
      this.explorer.open();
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

  /** The keys the workspace picker binds in `state`: the explorer's while it's open; none while it's closed. */
  keys(state: AppState): Binding[] {
    const picker = state.picker;
    if (picker.kind === "closed") {
      return [];
    }
    if (picker.explorer.kind === "open") {
      return this.explorer.keys(state);
    }
    const dispatch = this.#deps.dispatch;
    return [
      ...bindMoves((by) => dispatch({ kind: "pickerMoved", by })),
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
