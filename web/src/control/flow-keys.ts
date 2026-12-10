/**
 * The Flow view: switching the centre to it and back, its tabs, filters and selection, and the
 * keys it binds while it's selected. It sends no commands, so it works the same read-only.
 */

import type { Preferences } from "../link/preferences";
import type { AppEvent, AppState } from "../state/app";
import type { CentreView, FlowDimension, FlowWindow } from "../state/flow";
import { FLOW_3D_KEY, FLOW_WINDOW_KEY, switchCentreView, switchDimension } from "../state/flow";
import { FLOW_TABS, type FlowFilter, type FlowTab } from "../view/flow/filters";
import type { Binding } from "./bindings";

/** The key switching the centre between the conversation and Flow. */
export const SWITCH_VIEW_KEY = "alt+v";

/** The key switching Flow between 2D and 3D. */
export const SWITCH_DIMENSION_KEY = "v";

/** What the Flow view's controller reaches: the app's state, and the preferences kept. */
export interface FlowDeps {
  readonly dispatch: (event: AppEvent) => void;
  readonly preferences: Preferences;
}

/**
 * The Flow view through `deps`: the top bar's switch and `alt+v`, its tool row's tabs, filter
 * chips and switches between 2D and 3D and between Live and Session, a task or Flow itself clicked, WebGL lost, and its keys.
 */
export class FlowControl {
  readonly #dispatch: (event: AppEvent) => void;
  readonly #preferences: Preferences;

  constructor(deps: FlowDeps) {
    this.#dispatch = deps.dispatch;
    this.#preferences = deps.preferences;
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

  /** Draw Flow in `dimension`, keeping the choice for the next visit, as its switch does. */
  readonly chooseDimension = (dimension: FlowDimension): void => {
    this.#preferences.write(FLOW_3D_KEY, dimension);
    this.#dispatch({ kind: "flowDimensionChosen", dimension });
  };

  /** Show `window` in Flow, keeping the choice for the next visit, as its switch does. */
  readonly chooseWindow = (window: FlowWindow): void => {
    this.#preferences.write(FLOW_WINDOW_KEY, window);
    this.#dispatch({ kind: "flowWindowChosen", window });
  };

  /** Draw Flow in 2D again, the choice kept as it was, once the browser lost WebGL. */
  readonly loseWebgl = (): void => {
    this.#dispatch({ kind: "flowWebglLost" });
  };

  /** Select Flow as the window whose keys work, as a click on it does. */
  readonly selectWindow = (): void => {
    this.#dispatch({ kind: "windowSelected", window: "flow" });
  };

  /**
   * The keys bound in `state`, viewing a session: `alt+v` switches the centre between the
   * conversation and Flow; with Flow selected, `1`, `2` and `3` pick its tabs, `j`/`k` step its
   * selection, `enter` shows the selected task in the right panel and, while the browser has
   * WebGL, `v` switches between 2D and 3D. None works while typing.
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
      ...(state.flow.webgl === "available"
        ? [
            {
              key: SWITCH_DIMENSION_KEY,
              run: () => this.chooseDimension(switchDimension(state.flow.dimension)),
              description: "2D / 3D",
            },
          ]
        : []),
      switching,
    ];
  }
}
