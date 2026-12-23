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

interface StateKeys {
  keys(state: AppState): readonly Binding[];
}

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

function isTabStripShown(state: AppState): boolean {
  return isWorkspaceShown(state) && state.flow.view === "conversation";
}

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
