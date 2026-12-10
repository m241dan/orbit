/**
 * The batch view's workflow, as `orbit.tui.view.batches.BatchList` runs it: opening a repository's
 * batch session, stopping, resuming and deleting the batch, and the keys it binds.
 */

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

/** The key doing each act on the batch, from its view's list. */
export const BATCH_ACT_KEYS: Readonly<Record<BatchAction, string>> = {
  stop: "s",
  stop_now: "S",
  resume: "r",
  delete: "x",
};

/** The key going back from the batch view's list. */
export const BATCH_BACK_KEY = "esc";

/** What the batch view reaches: the desk to send through, and the app's state to tell. */
export interface BatchDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
}

/** A command the batch view sends about its batch. */
type BatchCommand = StopBatch | ResumeBatch | DeleteBatch;

/**
 * What the batch view open in a state shows: the view, its batch, while it's kept, and the
 * batch's repositories its filter keeps, the `rows` of its table.
 */
export interface ShownBatch {
  readonly view: OpenBatchView;
  readonly batch: BatchSummary;
  readonly rows: readonly RepoProgress[];
}

/**
 * The view open in `state` and its batch, while it's kept, without filtering its repositories;
 * none while it's closed or its batch is gone.
 */
function findOpenBatch(state: AppState): Omit<ShownBatch, "rows"> | null {
  const picker = state.picker;
  if (picker.kind === "closed" || picker.batch.kind === "closed") {
    return null;
  }
  const view = picker.batch;
  const batch = findBatch(state.batches, view.name);
  return batch === null ? null : { view, batch };
}

/**
 * Whether the batch view of `state` shows, its batch kept: as `findShownBatch` finds it, without
 * filtering the batch's repositories.
 */
export function isBatchShown(state: AppState): boolean {
  return findOpenBatch(state) !== null;
}

/** What the batch view of `state` shows; none while it's closed or its batch is gone. */
export function findShownBatch(state: AppState): ShownBatch | null {
  const open = findOpenBatch(state);
  return open === null
    ? null
    : { ...open, rows: filterRepos(open.batch, open.view.filter, state.workspaces) };
}

/**
 * Shows a batch's repositories through `deps`: picking one attaches to its batch session, or says
 * it's not started yet; stopping, stopping now, resuming and deleting the batch send their
 * commands, stopping now and deleting once the user confirms, each only in the states it applies
 * to, a refusal showing under the list until the next change is sent.
 */
export class BatchControl {
  readonly #deps: BatchDeps;

  constructor(deps: BatchDeps) {
    this.#deps = deps;
  }

  /** Highlight row `index`, as a click or focus does. */
  readonly highlight = (index: number): void => {
    this.#deps.dispatch({ kind: "batchHighlighted", index });
  };

  /** Press the chip `chip`, showing the repositories in its states, as a click does. */
  readonly pressChip = (chip: RepoChip): void => {
    this.#deps.dispatch({ kind: "batchChipPressed", chip });
  };

  /** Show the repositories whose names hold `text`, as typing in the filter box does. */
  readonly filterByText = (text: string): void => {
    this.#deps.dispatch({ kind: "batchFilterTyped", text });
  };

  /** Go back to the workspace picker. */
  readonly back = (): void => {
    this.#deps.dispatch({ kind: "batchClosed" });
  };

  /**
   * Pick row `index` of those the batch view in `state` shows: attach to its repository's batch session,
   * closing the pickers, a refusal opening that workspace's session picker saying why; else say
   * it's not started yet.
   */
  pick(state: AppState, index: number): void {
    this.#pickShown(state, findShownBatch(state), index);
  }

  /** Pick row `index` of those `shown`, the batch view of `state`, as `pick` does. */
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

  /** Highlight row `index`, as a click does, and pick it. */
  click(state: AppState, index: number): void {
    this.highlight(index);
    this.pick(state, index);
  }

  /** Stop the running batch of `state`'s view, letting its running phases finish. */
  stop(state: AppState): void {
    const name = this.#actOn(state, "stop");
    if (name !== null) {
      this.#change({ type: "stop_batch", name, mode: "finish" });
    }
  }

  /** Ask whether to stop the batch of `state`'s view now, cancelling its running work. */
  stopNow(state: AppState): void {
    this.#ask(state, "stop_now");
  }

  /** Resume the stopped or finished batch of `state`'s view. */
  resume(state: AppState): void {
    const name = this.#actOn(state, "resume");
    if (name !== null) {
      this.#change({ type: "resume_batch", name });
    }
  }

  /** Ask whether to delete the batch of `state`'s view; a running one's refusal says why. */
  delete(state: AppState): void {
    this.#ask(state, "delete");
  }

  /** Do `act` to the batch of `state`'s view, as its key does, as a button does. */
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

  /** Answer what the batch view of `state` asks: stop the batch now or delete it if `confirmed`. */
  answer(state: AppState, confirmed: boolean): void {
    const shown = findOpenBatch(state);
    this.#deps.dispatch({ kind: "batchAsked", asking: "nothing" });
    if (!confirmed || shown === null || shown.view.asking === "nothing") {
      return;
    }
    const name = shown.batch.name;
    this.#change(
      shown.view.asking === "delete"
        ? { type: "delete_batch", name }
        : { type: "stop_batch", name, mode: "now" },
    );
  }

  /**
   * The keys the batch view of `state` binds: the confirmation's while it asks, else the list's;
   * none while it's closed.
   */
  keys(state: AppState): Binding[] {
    const shown = findShownBatch(state);
    if (shown === null) {
      return [];
    }
    return shown.view.asking === "nothing"
      ? this.#listKeys(state, shown)
      : this.#confirmKeys(state);
  }

  /**
   * The list's keys in `state`, its view `shown`: moving, opening the row highlighted, and acting
   * on the batch.
   */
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

  /** The confirmation's keys in `state`: `y` confirms, `n` and `esc` don't. */
  #confirmKeys(state: AppState): Binding[] {
    const no = () => this.answer(state, false);
    return [
      { key: "y", run: () => this.answer(state, true), description: "Confirm" },
      { key: "n", run: no, description: "Cancel" },
      { key: "esc", run: no },
    ];
  }

  /** The name of the batch of `state`'s view, if `act` applies to it as it stands. */
  #actOn(state: AppState, act: BatchAction): string | null {
    const open = findOpenBatch(state);
    return open !== null && canAct(act, open.batch.state) ? open.batch.name : null;
  }

  /** Ask whether to do `act` to the batch of `state`'s view, if it applies to it. */
  #ask(state: AppState, act: "stop_now" | "delete"): void {
    if (this.#actOn(state, act) !== null) {
      this.#deps.dispatch({ kind: "batchAsked", asking: act });
    }
  }

  /** Send `command`, clearing the note under the list, whose place a refusal takes. */
  #change(command: BatchCommand): void {
    const dispatch = this.#deps.dispatch;
    dispatch({ kind: "batchNoted", note: null });
    this.#deps.desk.send(command, { why: (note) => dispatch({ kind: "batchNoted", note }) });
  }
}
