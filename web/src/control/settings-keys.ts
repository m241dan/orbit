import type { AppEvent, AppState } from "../state/app";
import { decideSettingsPick } from "../state/settings";
import { PICKER_KEYS_BY_KIND, type PickerKind } from "../view/settings";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";
import { bindMoves } from "./moves";

/** `whileTyping` where the prompt doesn't take the key itself. */
export interface PickerKey {
  readonly picker: PickerKind;
  readonly key: string;
  readonly description: string;
  readonly whileTyping: boolean;
}

/**
 * While typing, `ctrl+y` is the prompt's redo and `ctrl+e` moves to the line's end, so they open
 * nothing there.
 */
export const PICKER_KEYS: readonly PickerKey[] = [
  { picker: "model", key: PICKER_KEYS_BY_KIND.model, description: "Model", whileTyping: true },
  { picker: "level", key: PICKER_KEYS_BY_KIND.level, description: "Tools", whileTyping: true },
  { picker: "effort", key: PICKER_KEYS_BY_KIND.effort, description: "Effort", whileTyping: false },
  { picker: "depth", key: PICKER_KEYS_BY_KIND.depth, description: "Depth", whileTyping: false },
];

export interface SettingsDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
  readonly read: () => AppState;
}

/**
 * What's picked shows once the control plane confirms it with `SettingsChanged` or
 * `PlannerDepthChanged`.
 */
export class SettingsControl {
  readonly #deps: SettingsDeps;

  constructor(deps: SettingsDeps) {
    this.#deps = deps;
  }

  readonly open = (picker: PickerKind): void => {
    this.#deps.dispatch({ kind: "settingsOpened", picker });
  };

  readonly close = (): void => {
    this.#deps.dispatch({ kind: "settingsClosed" });
  };

  readonly highlight = (index: number): void => {
    this.#deps.dispatch({ kind: "settingsHighlighted", index });
  };

  pick(index: number): void {
    const state = this.#deps.read();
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

  keys(): Binding[] {
    return PICKER_KEYS.map(({ picker, key, description, whileTyping }) => ({
      key,
      description,
      whileTyping,
      run: () => this.open(picker),
    }));
  }

  openKeys(): Binding[] {
    const picker = this.#deps.read().settingsPicker;
    const highlighted = picker.kind === "open" ? picker.highlighted : 0;
    return [
      ...bindMoves((by) => this.#deps.dispatch({ kind: "settingsMoved", by })),
      { key: "enter", run: () => this.pick(highlighted), description: "Pick" },
      { key: "esc", run: this.close, description: "Cancel" },
    ];
  }
}
