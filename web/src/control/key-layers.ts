/** Which controllers' keys are live, and which comes first when two bind the same key. */

import {
  type AppEvent,
  type AppState,
  type Cover,
  findActiveWindow,
  findCover,
  findHeld,
  isPicking,
  isWorkspaceShown,
  type SessionsShown,
} from "../state/app";
import { bindAppKeys } from "./app-keys";
import type { Binding, Layers } from "./bindings";
import { findShownSessions } from "./sessions";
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
  readonly prompt: StateKeys & { offerKeys(state: AppState): readonly Binding[] };
  readonly tasks: StateKeys;
  readonly agents: StateKeys;
  readonly editor: StateKeys;
  readonly run: StateKeys & { confirmKeys(state: AppState): readonly Binding[] };
  readonly spending: StateKeys & { openKeys(): readonly Binding[] };
  readonly settings: StateKeys & { openKeys(state: AppState): readonly Binding[] };
  readonly triggers: StateKeys;
  readonly approvals: StateKeys;
  readonly halt: { keys(): readonly Binding[] };
  readonly takeover: { keys(): readonly Binding[] };
  readonly reports: StateKeys & { openKeys(state: AppState): readonly Binding[] };
  readonly shortcuts: { keys(): readonly Binding[] };
  readonly flow: StateKeys;
  readonly navRail: StateKeys;
}

/**
 * The keys bound in `state`, told to `dispatch`: none off the live page or while a modal asks
 * about the link; only the storage halt's modal's while it shows, the modal's asking about a
 * request held for approval while it shows (its card's keys, while the card shows alone, come
 * first among the page's), the offer of the repository's while it shows, the
 * confirmation's while it shows, the offer to make the session viewed the active one's while it
 * shows, the "why it ended" modal's while it shows, the task editor's while it's open, the
 * breakdown of usage by role's while it shows, a settings picker's while one is open, the
 * reports' while they're open, or the sheet of keyboard shortcuts' while it shows; else the open session picker's, through `controllers`, and the
 * app's; else the open workspace picker's and the app's; else the page's.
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
  if (isPicking(state)) {
    return [controllers.workspaces.keys(state), app];
  }
  return [...listPageLayers(state, dispatch, controllers), app];
}

/**
 * The page's keys in `state`, no picker open, told to `dispatch`: while a request is held for
 * approval, the keys of its card, over those sharing them; viewing a session, the centre's and
 * the sidebar's, as `listViewingLayers` has them; on a workspace showing the conversation, the
 * tabs', those the window active leaves; viewing a session with no window active, the
 * breakdown's and moving between windows; then running and stopping and firing triggers; and
 * viewing a session, the settings pickers' and opening the reports; and last the nav's toggle,
 * which no picker or modal leaves bound.
 */
function listPageLayers(
  state: AppState,
  dispatch: (event: AppEvent) => void,
  controllers: KeyControllers,
): Layers {
  const viewing = state.place.session !== null;
  const active = findActiveWindow(state);
  const tabs = isTabStripShown(state);
  return [
    ...(findHeld(state) === null ? [] : [controllers.approvals.keys(state)]),
    ...(viewing ? listViewingLayers(state, controllers) : []),
    ...(tabs ? [bindTabKeys(dispatch, active)] : []),
    ...(viewing && active === null
      ? [controllers.spending.keys(state), bindWindowKeys(state, dispatch)]
      : []),
    controllers.run.keys(state),
    controllers.triggers.keys(state),
    ...(viewing ? [controllers.settings.keys(state), controllers.reports.keys(state)] : []),
    controllers.navRail.keys(state),
  ];
}

/** Whether the conversation's strip of tabs shows in `state`: on a workspace, Flow not shown. */
function isTabStripShown(state: AppState): boolean {
  return isWorkspaceShown(state) && state.flow.view === "conversation";
}

/**
 * The keys of the session viewed in `state`, through `controllers`: showing the conversation, the
 * detail pane's, the conversation's, the task list's, the agents pane's, the prompt's and Flow's
 * switch; showing Flow, Flow's, the task list's and the agents pane's.
 */
function listViewingLayers(state: AppState, controllers: KeyControllers): Layers {
  if (state.flow.view === "flow") {
    return [
      controllers.flow.keys(state),
      controllers.tasks.keys(state),
      controllers.agents.keys(state),
    ];
  }
  return [
    controllers.detail.keys(state),
    controllers.browsing.keys(state),
    controllers.tasks.keys(state),
    controllers.agents.keys(state),
    controllers.prompt.keys(state),
    controllers.flow.keys(state),
  ];
}

/** The keys bound in a state under each cover, through the controllers. */
const COVER_LAYERS: Readonly<
  Record<Cover, (state: AppState, controllers: KeyControllers) => Layers>
> = {
  link: () => [],
  halt: (_state, controllers) => [controllers.halt.keys()],
  approval: (state, controllers) => [controllers.approvals.keys(state)],
  takeover: (_state, controllers) => [controllers.takeover.keys()],
  confirm: (state, controllers) => [controllers.run.confirmKeys(state)],
  activation: (state, controllers) => [controllers.prompt.offerKeys(state)],
  why: (state, controllers) => [controllers.tasks.keys(state)],
  editor: (state, controllers) => [controllers.editor.keys(state)],
  spending: (_state, controllers) => [controllers.spending.openKeys()],
  settings: (state, controllers) => [controllers.settings.openKeys(state)],
  reports: (state, controllers) => [controllers.reports.openKeys(state)],
  shortcuts: (_state, controllers) => [controllers.shortcuts.keys()],
};
