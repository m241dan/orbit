/** The nav's toggle between full and its rail of icons, and the key it binds. */

import type { Media } from "../link/media";
import type { Preferences } from "../link/preferences";
import type { AppEvent, AppState } from "../state/app";
import { NAV_RAIL_KEY, switchNavMode } from "../state/navRail";
import { COLLAPSE_NAV_LABEL, NARROWEST_QUERY } from "../view/nav";
import type { Binding } from "./bindings";

/** The key collapsing the nav to its rail, or showing it in full again. */
export const TOGGLE_NAV_KEY = "alt+b";

/** What the nav's controller reaches: the app's state, the preferences kept, and the window's width. */
export interface NavRailDeps {
  readonly dispatch: (event: AppEvent) => void;
  readonly preferences: Preferences;
  readonly media: Media;
}

/**
 * The nav's mode through `deps`: its toggle and `alt+b` collapse it to a rail or show it in full,
 * keeping the choice for the next visit, but not while the window is so narrow the nav is a drawer.
 */
export class NavRailControl {
  readonly #dispatch: (event: AppEvent) => void;
  readonly #preferences: Preferences;
  readonly #media: Media;

  constructor(deps: NavRailDeps) {
    this.#dispatch = deps.dispatch;
    this.#preferences = deps.preferences;
    this.#media = deps.media;
  }

  /**
   * Switch the nav in `state` between full and its rail, keeping the choice, as its toggle does;
   * nothing while the window is narrow, the nav a drawer.
   */
  readonly toggle = (state: AppState): void => {
    if (this.#media.matches(NARROWEST_QUERY)) {
      return;
    }
    const mode = switchNavMode(state.navMode);
    this.#preferences.write(NAV_RAIL_KEY, mode);
    this.#dispatch({ kind: "navModeChosen", mode });
  };

  /** The keys bound in `state`, no picker or modal open: `alt+b` toggles the nav, not while typing. */
  keys(state: AppState): Binding[] {
    return [
      { key: TOGGLE_NAV_KEY, run: () => this.toggle(state), description: COLLAPSE_NAV_LABEL },
    ];
  }
}
