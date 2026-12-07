/**
 * The dialog starting a batch from files chosen in the browser, as the TUI's `Start a batch from a
 * file…` starts one from a path: reading the files chosen, sending `StartBatch`, and the keys it
 * binds.
 */

import type { CommandAccepted } from "../protocol";
import type { AppEvent, AppState } from "../state/app";
import { readChosen, startCommand, wordUpdated } from "../view/batchStart";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";

/** What the dialog reaches: the desk to send through, and the app's state to tell. */
export interface BatchStartDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
}

/** A file chosen in the browser, as a `File` is: its name, and a way to read its text. */
export interface PickedFile {
  readonly name: string;
  readonly text: () => Promise<string>;
}

/**
 * Starts batches from files through `deps`: the files chosen are read, as text, and held, so a
 * repository list chosen after its batch file joins it; starting sends `StartBatch` with the batch
 * they give, a refusal showing in the dialog, which stays open, and acceptance closing it, the
 * picker saying what an update did to a batch of the same name.
 */
export class BatchStarting {
  readonly #deps: BatchStartDeps;

  constructor(deps: BatchStartDeps) {
    this.#deps = deps;
  }

  /** Open the dialog over the workspace picker. */
  readonly open = (): void => {
    this.#deps.dispatch({ kind: "batchStartOpened" });
  };

  /** Go back to the workspace picker. */
  readonly back = (): void => {
    this.#deps.dispatch({ kind: "batchStartClosed" });
  };

  /** Read the `files` chosen and hold them; one that can't be read says why in the dialog. */
  readonly choose = async (files: readonly PickedFile[]): Promise<void> => {
    const dispatch = this.#deps.dispatch;
    try {
      const chosen = await Promise.all(
        files.map(async (file) => ({ name: file.name, text: await file.text() })),
      );
      dispatch({ kind: "batchFilesChosen", chosen });
    } catch (error) {
      dispatch({ kind: "batchStartNoted", note: `Can't read the files chosen: ${String(error)}` });
    }
  };

  /** Send `StartBatch` with the batch the files `state`'s dialog holds give, if they give one. */
  start(state: AppState): void {
    const picker = state.picker;
    if (picker.kind === "closed" || picker.starting.kind === "closed") {
      return;
    }
    const chosen = readChosen(picker.starting.chosen);
    if (chosen.kind !== "ready") {
      return;
    }
    const dispatch = this.#deps.dispatch;
    const name = chosen.spec.name;
    dispatch({ kind: "batchStartNoted", note: null });
    this.#deps.desk.send(startCommand(chosen.spec), {
      accepted: (accepted) => this.#started(name, accepted),
      why: (note) => dispatch({ kind: "batchStartNoted", note }),
    });
  }

  /**
   * The keys the dialog binds in `state`: `enter` starts the batch and `esc` goes back, even with
   * the file chooser focused, which takes no typing; none while it's closed.
   */
  keys(state: AppState): Binding[] {
    const picker = state.picker;
    if (picker.kind === "closed" || picker.starting.kind === "closed") {
      return [];
    }
    return [
      { key: "enter", run: () => this.start(state), whileTyping: true, description: "Start" },
      { key: "esc", run: this.back, whileTyping: true, description: "Back" },
    ];
  }

  /** Close the dialog now the batch `name` is started, saying what `accepted` counts it updated. */
  #started(name: string, accepted: CommandAccepted): void {
    const dispatch = this.#deps.dispatch;
    dispatch({ kind: "batchStartClosed" });
    const update = accepted.batch_update ?? null;
    if (update !== null) {
      dispatch({ kind: "pickerNoted", note: wordUpdated(name, update) });
    }
  }
}
