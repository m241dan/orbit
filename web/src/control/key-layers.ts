/** Which controllers' keys are live, and which comes first when two bind the same key. */

import type { AppEvent, AppState } from "../state/app";
import { findLinkNotice } from "../state/link";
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
}

/**
 * The keys bound in `state`, told to `dispatch`: none off the live page or while a modal asks
 * about the link; only the confirmation's while it shows, the "why it ended" modal's while it
 * shows, or the task editor's while it's open; else the open session picker's,
 * through `controllers`, and the app's; else the workspace picker's, the detail pane's, the
 * conversation's, the task list's, the prompt's, the tabs', moving between windows, running and
 * stopping, then the app's.
 */
export function listKeyLayers(
  state: AppState,
  dispatch: (event: AppEvent) => void,
  controllers: KeyControllers,
): Layers {
  if (state.page !== "live" || findLinkNotice(state.link, state.asking) !== null) {
    return [];
  }
  if (state.confirm !== null) {
    return [controllers.run.confirmKeys(state)];
  }
  if (state.why !== null) {
    return [controllers.tasks.keys(state)];
  }
  if (state.editor !== null) {
    return [controllers.editor.keys(state)];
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
    bindWindowKeys(state, dispatch),
    controllers.run.keys(state),
    app,
  ];
}
