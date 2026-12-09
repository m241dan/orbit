/**
 * The Flow view: switching the centre to it and back, its tabs, filters and selection, and the
 * keys it binds while it's selected. It sends no commands, so it works the same read-only.
 */

import type { AppEvent, AppState } from "../state/app";
import type { CentreView } from "../state/flow";
import { switchCentreView } from "../state/flow";
import { FLOW_TABS, type FlowFilter, type FlowTab } from "../view/flow/filters";
import type { Binding } from "./bindings";

/** The key switching the centre between the conversation and Flow. */
export const SWITCH_VIEW_KEY = "alt+v";

/** What the Flow view's controller reaches: the app's state. */
export interface FlowDeps {
  readonly dispatch: (event: AppEvent) => void;
}

/**
 * The Flow view through `deps`: the top bar's switch and `alt+v`, its tool row's tabs and filter
 * chips, a task or Flow itself clicked, and its keys.
 */
export class FlowControl {
  readonly #dispatch: (event: AppEvent) => void;

  constructor(deps: FlowDeps) {
    this.#dispatch = deps.dispatch;
  }

  /** Show `view` in the centre, as the top bar's switch does. */
  readonly show = (view: CentreView): void => {
    this.#dispatch({ kind: "centreShown", view });
  };

  /** Show the Flow tab `tab`, as a click on it does. */
  readonly pickTab = (tab: FlowTab): void => {
    this.#dispatch({ kind: "flowTabShown", tab });
  };

  /** Filter Flow to `filter`, as a click on its chip does. */
  readonly filter = (filter: FlowFilter): void => {
    this.#dispatch({ kind: "flowFiltered", filter });
  };

  /** Select the task `id`, as a click on it does. */
  readonly selectTask = (id: string): void => {
    this.#dispatch({ kind: "flowSelected", id });
  };

  /** Select Flow as the window whose keys work, as a click on it does. */
  readonly selectWindow = (): void => {
    this.#dispatch({ kind: "windowSelected", window: "flow" });
  };

  /**
   * The keys bound in `state`, viewing a session: `alt+v` switches the centre between the
   * conversation and Flow; with Flow selected, `1`, `2` and `3` pick its tabs, `j`/`k` step its
   * selection and `enter` shows the selected task in the right panel. None works while typing.
   */
  keys(state: AppState): Binding[] {
    const dispatch = this.#dispatch;
    const switching: Binding = {
      key: SWITCH_VIEW_KEY,
      run: () => this.show(switchCentreView(state.flow.view)),
      description: "Conversation / Flow",
    };
    if (state.flow.view !== "flow" || state.selected !== "flow") {
      return [switching];
    }
    return [
      ...FLOW_TABS.map(({ tab, label, key }) => ({
        key,
        run: () => this.pickTab(tab),
        description: label,
      })),
      { key: "j", run: () => dispatch({ kind: "flowMoved", by: 1 }), description: "Next" },
      { key: "k", run: () => dispatch({ kind: "flowMoved", by: -1 }), description: "Previous" },
      { key: "enter", run: () => dispatch({ kind: "flowEntered" }), description: "Show" },
      switching,
    ];
  }
}
