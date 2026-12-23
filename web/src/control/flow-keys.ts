import type { Preferences } from "../link/preferences";
import type { AppEvent, AppState } from "../state/app";
import type { CentreView, FlowDimension, FlowWindow } from "../state/flow";
import { FLOW_3D_KEY, FLOW_WINDOW_KEY, switchCentreView, switchDimension } from "../state/flow";
import { FLOW_TABS, type FlowFilter, type FlowTab } from "../view/flow/filters";
import type { Binding } from "./bindings";

export const SWITCH_VIEW_KEY = "alt+v";

export const SWITCH_DIMENSION_KEY = "v";

export interface FlowDeps {
  readonly dispatch: (event: AppEvent) => void;
  readonly preferences: Preferences;
}

/** Sends no commands, so it works the same read-only. */
export class FlowControl {
  readonly #dispatch: (event: AppEvent) => void;
  readonly #preferences: Preferences;

  constructor(deps: FlowDeps) {
    this.#dispatch = deps.dispatch;
    this.#preferences = deps.preferences;
  }

  readonly show = (view: CentreView): void => {
    this.#dispatch({ kind: "centreShown", view });
  };

  readonly pickTab = (tab: FlowTab): void => {
    this.#dispatch({ kind: "flowTabShown", tab });
  };

  readonly filter = (filter: FlowFilter): void => {
    this.#dispatch({ kind: "flowFiltered", filter });
  };

  readonly selectTask = (id: string): void => {
    this.#dispatch({ kind: "flowSelected", id });
  };

  readonly chooseDimension = (dimension: FlowDimension): void => {
    this.#preferences.write(FLOW_3D_KEY, dimension);
    this.#dispatch({ kind: "flowDimensionChosen", dimension });
  };

  readonly chooseWindow = (window: FlowWindow): void => {
    this.#preferences.write(FLOW_WINDOW_KEY, window);
    this.#dispatch({ kind: "flowWindowChosen", window });
  };

  /** The kept choice stays as it was. */
  readonly loseWebgl = (): void => {
    this.#dispatch({ kind: "flowWebglLost" });
  };

  readonly selectWindow = (): void => {
    this.#dispatch({ kind: "windowSelected", window: "flow" });
  };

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
