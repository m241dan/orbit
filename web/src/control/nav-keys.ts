import type { Media } from "../link/media";
import type { Preferences } from "../link/preferences";
import type { AppEvent, AppState } from "../state/app";
import { NAV_RAIL_KEY, switchNavMode } from "../state/navRail";
import { COLLAPSE_NAV_LABEL, NARROWEST_QUERY } from "../view/nav";
import type { Binding } from "./bindings";

export const TOGGLE_NAV_KEY = "alt+b";

export interface NavRailDeps {
  readonly dispatch: (event: AppEvent) => void;
  readonly preferences: Preferences;
  readonly media: Media;
  readonly read: () => AppState;
}

export class NavRailControl {
  readonly #dispatch: (event: AppEvent) => void;
  readonly #preferences: Preferences;
  readonly #media: Media;
  readonly #read: () => AppState;

  constructor(deps: NavRailDeps) {
    this.#dispatch = deps.dispatch;
    this.#preferences = deps.preferences;
    this.#media = deps.media;
    this.#read = deps.read;
  }

  readonly toggle = (): void => {
    if (this.#media.matches(NARROWEST_QUERY)) {
      return;
    }
    const mode = switchNavMode(this.#read().navMode);
    this.#preferences.write(NAV_RAIL_KEY, mode);
    this.#dispatch({ kind: "navModeChosen", mode });
  };

  keys(): Binding[] {
    return [{ key: TOGGLE_NAV_KEY, run: this.toggle, description: COLLAPSE_NAV_LABEL }];
  }
}
