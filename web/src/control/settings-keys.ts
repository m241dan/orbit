/**
 * The settings pickers, as the TUI's `ctrl+o`, `ctrl+l`, `ctrl+y` and `ctrl+e` open them in
 * `orbit.tui.view.frontend`: the keys opening them, their own keys, and the command a pick sends.
 */

import { type AppEvent, type AppState, isPicking } from "../state/app";
import { decideSettingsPick } from "../state/settings";
import type { PickerKind } from "../view/settings";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";

/**
 * A picker's key, named as the TUI names it, the `description` the footer shows it by, and
 * whether it works while typing in the prompt, as the TUI's does where its prompt doesn't take
 * the key itself.
 */
export interface PickerKey {
  readonly picker: PickerKind;
  readonly key: string;
  readonly description: string;
  readonly whileTyping: boolean;
}

/**
 * The pickers' keys, in the TUI's order; while typing, `ctrl+y` is the prompt's redo and `ctrl+e`
 * moves to the line's end, so they open nothing there.
 */
export const PICKER_KEYS: readonly PickerKey[] = [
  { picker: "model", key: "ctrl+o", description: "Model", whileTyping: true },
  { picker: "level", key: "ctrl+l", description: "Tools", whileTyping: true },
  { picker: "effort", key: "ctrl+y", description: "Effort", whileTyping: false },
  { picker: "depth", key: "ctrl+e", description: "Depth", whileTyping: false },
];

/** What the pickers reach: the desk to send through, and the app's state to tell. */
export interface SettingsDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
}

/**
 * Opens the settings pickers and sends what's picked through `deps`; the line under the prompt
 * changes once the control plane confirms with `SettingsChanged` or `PlannerDepthChanged`, and a
 * refusal shows in the conversation, as the TUI's does.
 */
export class SettingsControl {
  readonly #deps: SettingsDeps;

  constructor(deps: SettingsDeps) {
    this.#deps = deps;
  }

  /** Open the picker `picker`, as its key or a click on its part of the settings line does. */
  readonly open = (picker: PickerKind): void => {
    this.#deps.dispatch({ kind: "settingsOpened", picker });
  };

  /** Close the open picker, picking nothing. */
  readonly close = (): void => {
    this.#deps.dispatch({ kind: "settingsClosed" });
  };

  /** Highlight option `index`, as focusing it does. */
  readonly highlight = (index: number): void => {
    this.#deps.dispatch({ kind: "settingsHighlighted", index });
  };

  /**
   * Pick option `index` of the picker open in `state`, closing it and sending what it changes,
   * over the settings as they are now; nothing while none is open.
   */
  pick(state: AppState, index: number): void {
    const picker = state.settingsPicker;
    if (picker.kind === "closed") {
      return;
    }
    const { dispatch, desk } = this.#deps;
    dispatch({ kind: "settingsClosed" });
    desk.send(decideSettingsPick(state, picker, index), {
      why: (message) => dispatch({ kind: "refusalShown", message }),
    });
  }

  /** The keys opening the pickers in `state`, while it views a session with no picker open. */
  keys(state: AppState): Binding[] {
    if (state.place.session === null || isPicking(state)) {
      return [];
    }
    return PICKER_KEYS.map(({ picker, key, description, whileTyping }) => ({
      key,
      description,
      whileTyping,
      run: () => this.open(picker),
    }));
  }

  /**
   * The open picker's keys in `state`: `j`/`k` and the arrows move, `enter` picks the option
   * highlighted, and `esc` cancels.
   */
  openKeys(state: AppState): Binding[] {
    const picker = state.settingsPicker;
    const highlighted = picker.kind === "open" ? picker.highlighted : 0;
    const move = (by: number) => () => this.#deps.dispatch({ kind: "settingsMoved", by });
    return [
      { key: "j", run: move(1) },
      { key: "down", run: move(1) },
      { key: "k", run: move(-1) },
      { key: "up", run: move(-1) },
      { key: "enter", run: () => this.pick(state, highlighted), description: "Pick" },
      { key: "esc", run: this.close, description: "Cancel" },
    ];
  }
}
