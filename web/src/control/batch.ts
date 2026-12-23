import type { BatchSummary, DeleteBatch, RepoProgress, ResumeBatch, StopBatch } from "../protocol";
import type { AppEvent, AppState } from "../state/app";
import type { OpenBatchView } from "../state/batches";
import {
  type BatchAction,
  canAct,
  filterRepos,
  findBatch,
  findBatchSession,
  NOT_STARTED,
  type RepoChip,
} from "../view/batches";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";
import { bindMoves } from "./moves";

export const BATCH_ACT_KEYS: Readonly<Record<BatchAction, string>> = {
  stop: "s",
  stop_now: "S",
  resume: "r",
  delete: "x",
};

export const BATCH_BACK_KEY = "esc";

export interface BatchDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
}

type BatchCommand = StopBatch | ResumeBatch | DeleteBatch;

export interface ShownBatch {
  readonly view: OpenBatchView;
  readonly batch: BatchSummary;
  readonly rows: readonly RepoProgress[];
}

function findOpenBatch(state: AppState): Omit<ShownBatch, "rows"> | null {
  const picker = state.picker;
  if (picker.kind === "closed" || picker.batch.kind === "closed") {
    return null;
  }
  const view = picker.batch;
  const batch = findBatch(state.batches, view.name);
  return batch === null ? null : { view, batch };
}

export function isBatchShown(state: AppState): boolean {
  return findOpenBatch(state) !== null;
}

export function findShownBatch(state: AppState): ShownBatch | null {
  const open = findOpenBatch(state);
  return open === null
    ? null
    : { ...open, rows: filterRepos(open.batch, open.view.filter, state.workspaces) };
}

export class BatchControl {
  readonly #deps: BatchDeps;

  constructor(deps: BatchDeps) {
    this.#deps = deps;
  }

  readonly highlight = (index: number): void => {
    this.#deps.dispatch({ kind: "batchHighlighted", index });
  };

  readonly pressChip = (chip: RepoChip): void => {
    this.#deps.dispatch({ kind: "batchChipPressed", chip });
  };

  readonly filterByText = (text: string): void => {
    this.#deps.dispatch({ kind: "batchFilterTyped", text });
  };

  readonly back = (): void => {
    this.#deps.dispatch({ kind: "batchClosed" });
  };

  pick(state: AppState, index: number): void {
    this.#pickShown(state, findShownBatch(state), index);
  }

  #pickShown(state: AppState, shown: ShownBatch | null, index: number): void {
    const progress = shown?.rows[index];
    if (shown === null || progress === undefined) {
      return;
    }
    const attach = findBatchSession(progress, shown.batch.name, state.workspaces);
    const dispatch = this.#deps.dispatch;
    if (attach === null) {
      dispatch({ kind: "batchNoted", note: NOT_STARTED });
      return;
    }
    const startup = state.place.session === null;
    const workspace = attach.workspace;
    dispatch({ kind: "batchAttached", attach });
    this.#deps.desk.send(attach, {
      why: (why) => dispatch({ kind: "pickRefused", workspace, startup, why }),
      supersedes: true,
    });
  }

  click(state: AppState, index: number): void {
    this.highlight(index);
    this.pick(state, index);
  }

  stop(state: AppState): void {
    const name = this.#actOn(state, "stop");
    if (name !== null) {
      this.#change({ type: "stop_batch", name, mode: "finish" });
    }
  }

  stopNow(state: AppState): void {
    this.#ask(state, "stop_now");
  }

  resume(state: AppState): void {
    const name = this.#actOn(state, "resume");
    if (name !== null) {
      this.#change({ type: "resume_batch", name });
    }
  }

  delete(state: AppState): void {
    this.#ask(state, "delete");
  }

  act(state: AppState, act: BatchAction): void {
    switch (act) {
      case "stop":
        this.stop(state);
        return;
      case "stop_now":
        this.stopNow(state);
        return;
      case "resume":
        this.resume(state);
        return;
      case "delete":
        this.delete(state);
        return;
    }
  }

  answer(state: AppState, confirmed: boolean): void {
    const open = findOpenBatch(state);
    this.#deps.dispatch({ kind: "batchAsked", asking: "nothing" });
    if (!confirmed || open === null || open.view.asking === "nothing") {
      return;
    }
    const name = open.batch.name;
    this.#change(
      open.view.asking === "delete"
        ? { type: "delete_batch", name }
        : { type: "stop_batch", name, mode: "now" },
    );
  }

  keys(state: AppState): Binding[] {
    const shown = findShownBatch(state);
    if (shown === null) {
      return [];
    }
    return shown.view.asking === "nothing"
      ? this.#listKeys(state, shown)
      : this.#confirmKeys(state);
  }

  #listKeys(state: AppState, shown: ShownBatch): Binding[] {
    const dispatch = this.#deps.dispatch;
    const highlighted = shown.view.highlighted;
    return [
      ...bindMoves((by) => dispatch({ kind: "batchMoved", by })),
      { key: "enter", run: () => this.#pickShown(state, shown, highlighted), description: "Open" },
      { key: BATCH_ACT_KEYS.stop, run: () => this.stop(state), description: "Stop" },
      { key: BATCH_ACT_KEYS.stop_now, run: () => this.stopNow(state), description: "Stop now" },
      { key: BATCH_ACT_KEYS.resume, run: () => this.resume(state), description: "Resume" },
      { key: BATCH_ACT_KEYS.delete, run: () => this.delete(state), description: "Delete" },
      { key: BATCH_BACK_KEY, run: this.back, description: "Back" },
    ];
  }

  #confirmKeys(state: AppState): Binding[] {
    const no = () => this.answer(state, false);
    return [
      { key: "y", run: () => this.answer(state, true), description: "Confirm" },
      { key: "n", run: no, description: "Cancel" },
      { key: "esc", run: no },
    ];
  }

  #actOn(state: AppState, act: BatchAction): string | null {
    const open = findOpenBatch(state);
    return open !== null && canAct(act, open.batch.state) ? open.batch.name : null;
  }

  #ask(state: AppState, act: "stop_now" | "delete"): void {
    if (this.#actOn(state, act) !== null) {
      this.#deps.dispatch({ kind: "batchAsked", asking: act });
    }
  }

  #change(command: BatchCommand): void {
    const dispatch = this.#deps.dispatch;
    dispatch({ kind: "batchNoted", note: null });
    this.#deps.desk.send(command, { why: (note) => dispatch({ kind: "batchNoted", note }) });
  }
}
