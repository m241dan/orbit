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
import { type Confirm, confirmDeleteBatch, confirmStopNow } from "../view/confirm";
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
  readonly read: () => AppState;
}

type BatchCommand = StopBatch | ResumeBatch | DeleteBatch;

export function changeBatch(
  deps: Pick<BatchDeps, "desk" | "dispatch">,
  command: BatchCommand,
): void {
  const dispatch = deps.dispatch;
  dispatch({ kind: "batchNoted", note: null });
  deps.desk.send(command, { why: (note) => dispatch({ kind: "batchNoted", note }) });
}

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

  pick(index: number): void {
    this.#pickShown(findShownBatch(this.#deps.read()), index);
  }

  #pickShown(shown: ShownBatch | null, index: number): void {
    const state = this.#deps.read();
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

  click(index: number): void {
    this.highlight(index);
    this.pick(index);
  }

  stop(): void {
    const name = this.#actOn("stop");
    if (name !== null) {
      this.#change({ type: "stop_batch", name, mode: "finish" });
    }
  }

  stopNow(): void {
    this.#ask("stop_now", confirmStopNow);
  }

  resume(): void {
    const name = this.#actOn("resume");
    if (name !== null) {
      this.#change({ type: "resume_batch", name });
    }
  }

  delete(): void {
    this.#ask("delete", (batch) => confirmDeleteBatch(batch.name));
  }

  act(act: BatchAction): void {
    switch (act) {
      case "stop":
        this.stop();
        return;
      case "stop_now":
        this.stopNow();
        return;
      case "resume":
        this.resume();
        return;
      case "delete":
        this.delete();
        return;
    }
  }

  keys(): Binding[] {
    const shown = findShownBatch(this.#deps.read());
    return shown === null ? [] : this.#listKeys(shown);
  }

  #listKeys(shown: ShownBatch): Binding[] {
    const dispatch = this.#deps.dispatch;
    const highlighted = shown.view.highlighted;
    return [
      ...bindMoves((by) => dispatch({ kind: "batchMoved", by })),
      { key: "enter", run: () => this.#pickShown(shown, highlighted), description: "Open" },
      { key: BATCH_ACT_KEYS.stop, run: () => this.stop(), description: "Stop" },
      { key: BATCH_ACT_KEYS.stop_now, run: () => this.stopNow(), description: "Stop now" },
      { key: BATCH_ACT_KEYS.resume, run: () => this.resume(), description: "Resume" },
      { key: BATCH_ACT_KEYS.delete, run: () => this.delete(), description: "Delete" },
      { key: BATCH_BACK_KEY, run: this.back, description: "Back" },
    ];
  }

  #actOn(act: BatchAction): string | null {
    const open = findOpenBatch(this.#deps.read());
    return open !== null && canAct(act, open.batch.state) ? open.batch.name : null;
  }

  #ask(act: BatchAction, confirm: (batch: BatchSummary) => Confirm): void {
    const open = findOpenBatch(this.#deps.read());
    if (open !== null && canAct(act, open.batch.state)) {
      this.#deps.dispatch({ kind: "confirmOpened", confirm: confirm(open.batch) });
    }
  }

  #change(command: BatchCommand): void {
    changeBatch(this.#deps, command);
  }
}
