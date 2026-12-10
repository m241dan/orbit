/**
 * What the nav's lists show, worked out again only when what they show of the state changes, and
 * what they do: each opens what the pickers' rows and keys open.
 */

import { useMemo, useRef } from "react";
import type { WorkspacePicking } from "../control/picker";
import type { SessionPicking } from "../control/sessions";
import { type AppState, isCovered } from "../state/app";
import type { NavListActions } from "../ui/NavLists";
import { describeNavLists, type NavLists } from "../view/nav";

/**
 * What the nav lists in `state`, the lists given before while the slices they read are the same,
 * so a transcript event or a streamed delta leaves its rows alone.
 */
export function useNavLists(state: AppState): NavLists {
  const { workspaces, batches, place, agents, picker, sessions, navNote } = state;
  const covered = isCovered(state);
  // biome-ignore lint/correctness/useExhaustiveDependencies: the lists read only these slices of the state.
  return useMemo(
    () => describeNavLists(state),
    [workspaces, batches, place, agents, picker, sessions, navNote, covered],
  );
}

/**
 * What the nav's lists do, through the pickers' controllers `workspaces` and `sessions`, each
 * calling `close` first, so a pick closes the nav's drawer, and acting on `state` as it is at the
 * click: the same actions while `workspaces`, `sessions` and `close` are, so a transcript event
 * or a streamed delta leaves the nav's rows alone.
 */
export function useNavActions(
  state: AppState,
  workspaces: WorkspacePicking,
  sessions: SessionPicking,
  close: () => void,
): NavListActions {
  const latest = useRef(state);
  latest.current = state;
  return useMemo(
    () =>
      wrapClosingDrawer(
        bindNavLists(() => latest.current, workspaces, sessions),
        close,
      ),
    [workspaces, sessions, close],
  );
}

/** What the nav's lists do in the state `read` gives, through the pickers' `workspaces` and `sessions`. */
function bindNavLists(
  read: () => AppState,
  workspaces: WorkspacePicking,
  sessions: SessionPicking,
): NavListActions {
  return {
    onSwitch: () => workspaces.open(),
    onNewSession: () => sessions.startNew(read()),
    onSearch: () => sessions.open(read()),
    onSession: (id) => sessions.pickListed(read(), id),
    onRenameSession: (id) => sessions.renameListed(read(), id),
    onDeleteSession: (id) => sessions.removeListed(read(), id),
    onWorkspace: (id) => workspaces.pickWorkspace(read(), id),
    onRemoveWorkspace: (id) => workspaces.removeWorkspace(read(), id),
    onAdd: () => workspaces.add(read()),
    onBatch: (name) => workspaces.pickBatch(read(), name),
  };
}

/** `actions`, each calling `close` first, so picking an item closes the nav's drawer. */
function wrapClosingDrawer(actions: NavListActions, close: () => void): NavListActions {
  const wrap =
    <Args extends unknown[]>(act: (...args: Args) => void) =>
    (...args: Args) => {
      close();
      act(...args);
    };
  return {
    onSwitch: wrap(actions.onSwitch),
    onNewSession: wrap(actions.onNewSession),
    onSearch: wrap(actions.onSearch),
    onSession: wrap(actions.onSession),
    onRenameSession: wrap(actions.onRenameSession),
    onDeleteSession: wrap(actions.onDeleteSession),
    onWorkspace: wrap(actions.onWorkspace),
    onRemoveWorkspace: wrap(actions.onRemoveWorkspace),
    onAdd: wrap(actions.onAdd),
    onBatch: wrap(actions.onBatch),
  };
}
