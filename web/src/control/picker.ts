import { type AppEvent, type AppState, listPickerRows, type Workspace } from "../state/app";
import { CANCEL_CHOICE, decideRemoval, type WorkspaceRow } from "../view/workspaces";
import { BatchControl } from "./batch";
import { BatchStarting } from "./batchStart";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";
import { ExplorerControl } from "./explorer";
import { bindMoves } from "./moves";

export interface PickerDeps {
  readonly desk: CommandDesk;
  readonly dispatch: (event: AppEvent) => void;
}

export class WorkspacePicking {
  readonly #deps: PickerDeps;
  readonly explorer: ExplorerControl;
  readonly batch: BatchControl;
  readonly starting: BatchStarting;

  constructor(deps: PickerDeps) {
    this.#deps = deps;
    this.explorer = new ExplorerControl(deps);
    this.batch = new BatchControl(deps);
    this.starting = new BatchStarting(deps);
  }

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

  open(): void {
    this.#deps.dispatch({ kind: "pickerOpened" });
  }

  pickWorkspace(state: AppState, workspace: string): void {
    this.#pickListed(state, (row) => row.kind === "workspace" && row.workspace.id === workspace);
  }

  pickBatch(state: AppState, name: string): void {
    this.#pickListed(state, (row) => row.kind === "batch" && row.batch.name === name);
  }

  add(state: AppState): void {
    this.#pickListed(state, (row) => row.kind === "add");
  }

  removeWorkspace(state: AppState, workspace: string): void {
    const index = listPickerRows(state).findIndex(
      (row) => row.kind === "workspace" && row.workspace.id === workspace,
    );
    if (index >= 0) {
      this.open();
      this.clickRemove(state, index);
    }
  }

  #pickListed(state: AppState, matches: (row: WorkspaceRow<Workspace>) => boolean): void {
    const index = listPickerRows(state).findIndex(matches);
    if (index >= 0) {
      this.open();
      this.click(state, index);
    }
  }

  highlight(index: number): void {
    this.#deps.dispatch({ kind: "pickerHighlighted", index });
  }

  click(state: AppState, index: number): void {
    this.highlight(index);
    this.pick(state, index);
  }

  remove(state: AppState, index: number): void {
    const row = listPickerRows(state)[index];
    if (row?.kind === "workspace") {
      this.#deps.dispatch({ kind: "removeAsked", workspace: row.workspace });
    }
  }

  clickRemove(state: AppState, index: number): void {
    this.highlight(index);
    this.remove(state, index);
  }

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

  /** What's returned stops watching. */
  watch(): () => void {
    const desk = this.#deps.desk;
    desk.send({ type: "watch", streams: ["control_plane"] });
    return () => {
      desk.send({ type: "watch", streams: [] });
    };
  }
}
