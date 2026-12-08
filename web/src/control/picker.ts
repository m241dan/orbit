/**
 * The workspace picker's workflow, as `orbit.tui.view.workspace_picker.WorkspacePicker` runs it:
 * what picking or removing a row does, the keys it binds, and watching the control-plane stream.
 */

import { type AppEvent, type AppState, listPickerRows, type Workspace } from "../state/app";
import { CANCEL_CHOICE, decideRemoval, type WorkspaceRow } from "../view/workspaces";
import { BatchControl } from "./batch";
import { BatchStarting } from "./batchStart";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";
import { ExplorerControl } from "./explorer";
import { bindMoves } from "./moves";

/** What the workspace picker reaches: the desk to send through, and the app's state to tell. */
export interface PickerDeps {
  readonly desk: CommandDesk;
  readonly dispatch: (event: AppEvent) => void;
}

/**
 * Picks workspaces through `deps`: picking a workspace's row opens its session picker, a clone's
 * does nothing, a batch's opens its `batch` view, `Start a batch from a file…` opens the dialog
 * `starting` one, and `Add a path or URL…` opens the `explorer`.
 * Removing a workspace's row asks
 * whether to keep its sessions or delete them too, then sends `RemoveWorkspace`, a refusal showing
 * under the list. Watching the control-plane stream sends its `Watch`.
 */
export class WorkspacePicking {
  readonly #deps: PickerDeps;
  /** The explorer `Add a path or URL…` opens. */
  readonly explorer: ExplorerControl;
  /** The batch view a batch's row opens. */
  readonly batch: BatchControl;
  /** The dialog starting a batch from files, which `Start a batch from a file…` opens. */
  readonly starting: BatchStarting;

  constructor(deps: PickerDeps) {
    this.#deps = deps;
    this.explorer = new ExplorerControl(deps);
    this.batch = new BatchControl(deps);
    this.starting = new BatchStarting(deps);
  }

  /**
   * Pick row `index` of those `state` lists: open its workspace's session picker, its batch's
   * view, the dialog starting a batch on `Start a batch from a file…`, or the explorer on `Add a
   * path or URL…`; a clone's row, or one past the list, does nothing.
   */
  pick(state: AppState, index: number): void {
    const row = listPickerRows(state)[index];
    if (row?.kind === "workspace") {
      this.#deps.dispatch({ kind: "sessionsOpened", workspace: row.workspace.id });
    } else if (row?.kind === "batch") {
      this.#deps.dispatch({ kind: "batchOpened", name: row.batch.name });
    } else if (row?.kind === "start") {
      this.starting.open();
    } else if (row?.kind === "add") {
      this.explorer.open();
    }
  }

  /** Open the workspace picker, as `alt+w` does. */
  open(): void {
    this.#deps.dispatch({ kind: "pickerOpened" });
  }

  /** Open the session picker of the workspace `workspace`, as picking its row does. */
  pickWorkspace(state: AppState, workspace: string): void {
    this.#pickListed(state, (row) => row.kind === "workspace" && row.workspace.id === workspace);
  }

  /** Open the view of the batch `name` over the workspace picker, as picking its row does. */
  pickBatch(state: AppState, name: string): void {
    this.#pickListed(state, (row) => row.kind === "batch" && row.batch.name === name);
  }

  /** Open the explorer over the workspace picker, as picking `Add a path or URL…` does. */
  add(state: AppState): void {
    this.#pickListed(state, (row) => row.kind === "add");
  }

  /**
   * Open the workspace picker asking whether to stop serving the workspace `workspace`, as its
   * row's Remove does.
   */
  removeWorkspace(state: AppState, workspace: string): void {
    const index = listPickerRows(state).findIndex(
      (row) => row.kind === "workspace" && row.workspace.id === workspace,
    );
    if (index >= 0) {
      this.open();
      this.clickRemove(state, index);
    }
  }

  /** Open the workspace picker and pick the first of its rows in `state` that `matches`. */
  #pickListed(state: AppState, matches: (row: WorkspaceRow<Workspace>) => boolean): void {
    const index = listPickerRows(state).findIndex(matches);
    if (index >= 0) {
      this.open();
      this.click(state, index);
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

  /**
   * Ask whether to stop serving the workspace on row `index` of those `state` lists; other rows,
   * or one past the list, remove nothing.
   */
  remove(state: AppState, index: number): void {
    const row = listPickerRows(state)[index];
    if (row?.kind === "workspace") {
      this.#deps.dispatch({ kind: "removeAsked", workspace: row.workspace });
    }
  }

  /** Highlight row `index`, as a click does, and ask whether to stop serving its workspace. */
  clickRemove(state: AppState, index: number): void {
    this.highlight(index);
    this.remove(state, index);
  }

  /**
   * Answer `choice` to whether to stop serving the workspace `state`'s picker asks of: send
   * removing it, keeping its sessions or deleting them too, clearing the note under the list,
   * whose place a refusal takes; cancelling removes nothing.
   */
  answer(state: AppState, choice: string): void {
    const picker = state.picker;
    const dispatch = this.#deps.dispatch;
    dispatch({ kind: "removeAnswered" });
    if (picker.kind === "closed" || picker.removing.kind === "nothing") {
      return;
    }
    const removal = decideRemoval(picker.removing.workspace, choice);
    if (removal !== null) {
      dispatch({ kind: "pickerNoted", note: null });
      this.#deps.desk.send(removal, { why: (note) => dispatch({ kind: "pickerNoted", note }) });
    }
  }

  /**
   * The keys the workspace picker binds in `state`: the explorer's while it's open, the batch
   * view's or the dialog starting a batch's while one's open, `esc` cancelling while it asks whether to remove a workspace; none
   * while it's closed.
   */
  keys(state: AppState): Binding[] {
    const picker = state.picker;
    if (picker.kind === "closed") {
      return [];
    }
    if (picker.explorer.kind === "open") {
      return this.explorer.keys(state);
    }
    if (picker.batch.kind === "open") {
      return this.batch.keys(state);
    }
    if (picker.starting.kind === "open") {
      return this.starting.keys(state);
    }
    if (picker.removing.kind === "asking") {
      return [{ key: "esc", run: () => this.answer(state, CANCEL_CHOICE) }];
    }
    const dispatch = this.#deps.dispatch;
    return [
      ...bindMoves((by) => dispatch({ kind: "pickerMoved", by })),
      { key: "enter", run: () => this.pick(state, picker.highlighted) },
      { key: "x", run: () => this.remove(state, picker.highlighted) },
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
