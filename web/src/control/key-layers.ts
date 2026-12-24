import {
  type AppEvent,
  type AppState,
  type Cover,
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

interface Keys {
  keys(): readonly Binding[];
}

interface OpenKeys {
  openKeys(): readonly Binding[];
}

export interface KeyControllers {
  readonly workspaces: Keys;
  readonly sessions: { keys(shown: SessionsShown): readonly Binding[] };
  readonly browsing: Keys;
  readonly detail: Keys;
  readonly prompt: Keys & { offerKeys(): readonly Binding[] };
  readonly tasks: Keys;
  readonly agents: Keys;
  readonly editor: Keys;
  readonly run: Keys & { confirmKeys(): readonly Binding[] };
  readonly spending: Keys & OpenKeys;
  readonly settings: Keys & OpenKeys;
  readonly triggers: Keys;
  readonly approvals: Keys;
  readonly halt: Keys;
  readonly takeover: Keys;
  readonly reports: Keys & OpenKeys;
  readonly shortcuts: Keys;
  readonly flow: Keys;
  readonly navRail: Keys;
}

export function listKeyLayers(
  state: AppState,
  dispatch: (event: AppEvent) => void,
  controllers: KeyControllers,
): Layers {
  const cover = findCover(state);
  if (cover !== null) {
    return COVER_LAYERS[cover](controllers);
  }
  const app = bindAppKeys(state, dispatch);
  const shown = findShownSessions(state);
  if (shown !== null) {
    return [controllers.sessions.keys(shown), app];
  }
  if (isPicking(state)) {
    return [controllers.workspaces.keys(), app];
  }
  return [...listPageLayers(state, dispatch, controllers), app];
}

function listPageLayers(
  state: AppState,
  dispatch: (event: AppEvent) => void,
  controllers: KeyControllers,
): Layers {
  const viewing = state.place.session !== null;
  const tabs = isTabStripShown(state);
  return [
    ...(findHeld(state) === null ? [] : [controllers.approvals.keys()]),
    ...(viewing ? listViewingLayers(state, controllers) : []),
    ...(tabs ? [bindTabKeys(dispatch)] : []),
    ...(viewing ? [controllers.spending.keys()] : []),
    controllers.run.keys(),
    controllers.triggers.keys(),
    ...(viewing ? [controllers.settings.keys(), controllers.reports.keys()] : []),
    controllers.navRail.keys(),
  ];
}

function isTabStripShown(state: AppState): boolean {
  return isWorkspaceShown(state) && state.flow.view === "conversation";
}

function listViewingLayers(state: AppState, controllers: KeyControllers): Layers {
  if (state.flow.view === "flow") {
    return [controllers.flow.keys(), controllers.tasks.keys(), controllers.agents.keys()];
  }
  return [
    controllers.detail.keys(),
    controllers.tasks.keys(),
    controllers.agents.keys(),
    controllers.browsing.keys(),
    controllers.prompt.keys(),
    controllers.flow.keys(),
  ];
}

const COVER_LAYERS: Readonly<Record<Cover, (controllers: KeyControllers) => Layers>> = {
  link: () => [],
  halt: (controllers) => [controllers.halt.keys()],
  approval: (controllers) => [controllers.approvals.keys()],
  takeover: (controllers) => [controllers.takeover.keys()],
  confirm: (controllers) => [controllers.run.confirmKeys()],
  activation: (controllers) => [controllers.prompt.offerKeys()],
  why: (controllers) => [controllers.tasks.keys()],
  editor: (controllers) => [controllers.editor.keys()],
  spending: (controllers) => [controllers.spending.openKeys()],
  settings: (controllers) => [controllers.settings.openKeys()],
  reports: (controllers) => [controllers.reports.openKeys()],
  shortcuts: (controllers) => [controllers.shortcuts.keys()],
};
