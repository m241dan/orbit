import { useMemo, useRef } from "react";
import type { WorkspacePicking } from "../control/picker";
import type { SessionPicking } from "../control/sessions";
import type { AppState } from "../state/app";
import type { NavListActions } from "../ui/NavLists";
import { describeNavLists, type NavLists, readNavSource } from "../view/nav";

/**
 * The lists stay the same while the slices they read are, so a transcript event or a streamed delta
 * leaves the nav's rows alone.
 */
export function useNavLists(state: AppState): NavLists {
  const { workspaces, batches, place, agents, picker, sessions, navNote, covered } =
    readNavSource(state);
  return useMemo(
    () =>
      describeNavLists({ workspaces, batches, place, agents, picker, sessions, navNote, covered }),
    [workspaces, batches, place, agents, picker, sessions, navNote, covered],
  );
}

/**
 * Each action calls `close` first, so a pick closes the nav's drawer, and acts on the state as it
 * is at the click; the actions stay the same while `workspaces`, `sessions` and `close` do, so a
 * transcript event or a streamed delta leaves the nav's rows alone.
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
