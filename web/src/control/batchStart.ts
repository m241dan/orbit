import type { CommandAccepted } from "../protocol";
import type { AppEvent, AppState } from "../state/app";
import { readChosen, startCommand, wordUpdated } from "../view/batchStart";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";

export interface BatchStartDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
  readonly read: () => AppState;
}

export interface PickedFile {
  readonly name: string;
  readonly text: () => Promise<string>;
}

/** Holds the files chosen, so a repository list chosen after its batch file joins it. */
export class BatchStarting {
  readonly #deps: BatchStartDeps;

  constructor(deps: BatchStartDeps) {
    this.#deps = deps;
  }

  readonly open = (): void => {
    this.#deps.dispatch({ kind: "batchStartOpened" });
  };

  readonly back = (): void => {
    this.#deps.dispatch({ kind: "batchStartClosed" });
  };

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

  start(): void {
    const picker = this.#deps.read().picker;
    if (picker.kind === "closed" || picker.starting.kind === "closed") {
      return;
    }
    const chosen = readChosen(picker.starting.chosen);
    if (chosen.kind !== "ready") {
      return;
    }
    const dispatch = this.#deps.dispatch;
    const command = startCommand(chosen.spec);
    const name = command.spec.name;
    dispatch({ kind: "batchStartNoted", note: null });
    this.#deps.desk.send(command, {
      accepted: (accepted) => this.#started(name, accepted),
      why: (note) => dispatch({ kind: "batchStartNoted", note }),
    });
  }

  /** `enter` and `esc` work even with the file chooser focused, which takes no typing. */
  keys(): Binding[] {
    const picker = this.#deps.read().picker;
    if (picker.kind === "closed" || picker.starting.kind === "closed") {
      return [];
    }
    return [
      { key: "enter", run: () => this.start(), whileTyping: true, description: "Start" },
      { key: "esc", run: this.back, whileTyping: true, description: "Back" },
    ];
  }

  #started(name: string, accepted: CommandAccepted): void {
    const dispatch = this.#deps.dispatch;
    dispatch({ kind: "batchStartClosed" });
    const update = accepted.batch_update ?? null;
    if (update !== null) {
      dispatch({ kind: "pickerNoted", note: wordUpdated(name, update) });
    }
  }
}
