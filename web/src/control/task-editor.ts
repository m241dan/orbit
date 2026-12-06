/**
 * The task editor's workflow, as the TUI's `TaskEditorScreen` and `Frontend.edit_task` run it:
 * typing and picking in it, the keys it binds, and saving it, which sends `AddTask` or `EditTask`
 * unless it's refused first.
 */

import { type AppEvent, type AppState, decideEditorSave } from "../state/app";
import type { SettingPick, TextField } from "../state/taskEditor";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";

/** What the task editor reaches: the desk to send through, and the app's state. */
export interface EditorDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
}

/**
 * The task editor through `deps`: what's typed and picked in it, and saving it, which keeps it
 * open, saying why, when the save is refused here or by the control plane, and closes it once
 * the control plane accepts it.
 */
export class TaskEditing {
  readonly #deps: EditorDeps;

  constructor(deps: EditorDeps) {
    this.#deps = deps;
  }

  /** Have the editor's `field` hold `text`, as typing in it does. */
  readonly type = (field: TextField, text: string): void => {
    this.#deps.dispatch({ kind: "editorTyped", field, text });
  };

  /** Pick the role `role`, bringing its defaults but in the fields picked. */
  readonly pickRole = (role: string): void => {
    this.#deps.dispatch({ kind: "editorRolePicked", role });
  };

  /** Take `pick`, keeping its field from the roles picked after. */
  readonly pick = (pick: SettingPick): void => {
    this.#deps.dispatch({ kind: "editorSettingPicked", pick });
  };

  /** Close the editor, sending nothing. */
  readonly cancel = (): void => {
    this.#deps.dispatch({ kind: "editorClosed" });
  };

  /**
   * Save the editor in `state`, as `decideEditorSave` decides: saying why it's refused, or
   * sending its task, the editor saying why the control plane refused it, or closing once it's
   * accepted; nothing while it's closed or a save it sent awaits its answer.
   */
  save(state: AppState): void {
    const saving = decideEditorSave(state);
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
  }

  /** The keys the editor binds in `state`, even while typing: `ctrl+s` saves, `esc` cancels. */
  keys(state: AppState): Binding[] {
    if (state.editor === null) {
      return [];
    }
    return [
      { key: "ctrl+s", run: () => this.save(state), whileTyping: true, description: "Save" },
      { key: "esc", run: this.cancel, whileTyping: true, description: "Cancel" },
    ];
  }
}
