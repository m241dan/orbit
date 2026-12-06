/** Which controllers' keys are live, and which comes first when two bind the same key. */

import { type AppEvent, type AppState, type Cover, findCover } from "../state/app";
import { bindAppKeys } from "./app-keys";
import type { Binding, Layers } from "./bindings";
import { findShownSessions, type SessionsShown } from "./sessions";
import { bindTabKeys } from "./tab-keys";
import { bindWindowKeys } from "./window-keys";

/** A controller binding keys in the app's state. */
interface StateKeys {
  keys(state: AppState): readonly Binding[];
}

/** The controllers whose keys the app binds. */
export interface KeyControllers {
  readonly workspaces: StateKeys;
  readonly sessions: { keys(shown: SessionsShown): readonly Binding[] };
  readonly browsing: StateKeys;
  readonly detail: StateKeys;
  readonly prompt: StateKeys;
  readonly tasks: StateKeys;
  readonly editor: StateKeys;
  readonly run: StateKeys & { confirmKeys(state: AppState): readonly Binding[] };
  readonly spending: StateKeys & { openKeys(): readonly Binding[] };
  readonly settings: StateKeys & { openKeys(state: AppState): readonly Binding[] };
  readonly triggers: StateKeys;
}

/**
 * The keys bound in `state`, told to `dispatch`: none off the live page or while a modal asks
 * about the link; only the confirmation's while it shows, the "why it ended" modal's while it
 * shows, the task editor's while it's open, the breakdown of usage by role's while it shows, or
 * a settings picker's while one is open; else the open session picker's, through `controllers`,
 * and the app's; else the workspace picker's, the detail pane's, the conversation's, the task
 * list's, the prompt's, the tabs', the breakdown's, moving between windows, running and stopping,
 * firing triggers, the settings pickers', then the app's.
 */
export function listKeyLayers(
  state: AppState,
  dispatch: (event: AppEvent) => void,
  controllers: KeyControllers,
): Layers {
  const cover = findCover(state);
  if (cover !== null) {
    return COVER_LAYERS[cover](state, controllers);
  }
  const app = bindAppKeys(state, dispatch);
  const shown = findShownSessions(state);
  if (shown !== null) {
    return [controllers.sessions.keys(shown), app];
  }
  return [
    controllers.workspaces.keys(state),
    controllers.detail.keys(state),
    controllers.browsing.keys(state),
    controllers.tasks.keys(state),
    controllers.prompt.keys(state),
    bindTabKeys(state, dispatch),
    controllers.spending.keys(state),
    bindWindowKeys(state, dispatch),
    controllers.run.keys(state),
    controllers.triggers.keys(state),
    controllers.settings.keys(state),
    app,
  ];
}

/** The keys bound in a state under each cover, through the controllers. */
const COVER_LAYERS: Readonly<
  Record<Cover, (state: AppState, controllers: KeyControllers) => Layers>
> = {
  link: () => [],
  confirm: (state, controllers) => [controllers.run.confirmKeys(state)],
  why: (state, controllers) => [controllers.tasks.keys(state)],
  editor: (state, controllers) => [controllers.editor.keys(state)],
  spending: (_state, controllers) => [controllers.spending.openKeys()],
  settings: (state, controllers) => [controllers.settings.openKeys(state)],
};
