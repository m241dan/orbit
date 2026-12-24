import { type AppEvent, type AppState, decideEditorSave } from "../state/app";
import type { SettingPick, TextField } from "../state/taskEditor";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";

export interface EditorDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
  readonly read: () => AppState;
}

export class TaskEditing {
  readonly #deps: EditorDeps;

  constructor(deps: EditorDeps) {
    this.#deps = deps;
  }

  readonly type = (field: TextField, text: string): void => {
    this.#deps.dispatch({ kind: "editorTyped", field, text });
  };

  /** Brings the role's defaults, except in the fields picked. */
  readonly pickRole = (role: string): void => {
    this.#deps.dispatch({ kind: "editorRolePicked", role });
  };

  /** Keeps its field from the roles picked after. */
  readonly pick = (pick: SettingPick): void => {
    this.#deps.dispatch({ kind: "editorSettingPicked", pick });
  };

  readonly cancel = (): void => {
    this.#deps.dispatch({ kind: "editorClosed" });
  };

  readonly save = (): void => {
    const saving = decideEditorSave(this.#deps.read());
    if (saving === null) {
      return;
    }
    const { dispatch, desk } = this.#deps;
    const opening = saving.opening;
    if (saving.kind === "refused") {
      dispatch({ kind: "editorNoted", opening, note: saving.note });
      return;
    }
    dispatch({ kind: "editorSent", opening });
    desk.send(saving.command, {
      accepted: () => dispatch({ kind: "editorSaved", opening }),
      why: (note) => dispatch({ kind: "editorNoted", opening, note }),
    });
  };

  keys(): Binding[] {
    if (this.#deps.read().editor === null) {
      return [];
    }
    return [
      { key: "ctrl+s", run: this.save, whileTyping: true, description: "Save" },
      { key: "esc", run: this.cancel, whileTyping: true, description: "Cancel" },
    ];
  }
}
