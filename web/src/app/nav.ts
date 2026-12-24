import { useMemo } from "react";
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
 * Each action calls `close` first, so a pick closes the nav's drawer; the actions stay the same while
 * `workspaces`, `sessions` and `close` do, so a transcript event or a streamed delta leaves the
 * nav's rows alone.
 */
export function useNavActions(
  workspaces: WorkspacePicking,
  sessions: SessionPicking,
  close: () => void,
): NavListActions {
  return useMemo(
    () => wrapClosingDrawer(bindNavLists(workspaces, sessions), close),
    [workspaces, sessions, close],
  );
}

function bindNavLists(workspaces: WorkspacePicking, sessions: SessionPicking): NavListActions {
  return {
    onSwitch: () => workspaces.open(),
    onNewSession: () => sessions.startNew(),
    onSearch: () => sessions.open(),
    onSession: (id) => sessions.pickListed(id),
    onRenameSession: (id) => sessions.renameListed(id),
    onDeleteSession: (id) => sessions.removeListed(id),
    onWorkspace: (id) => workspaces.pickWorkspace(id),
    onRemoveWorkspace: (id) => workspaces.removeWorkspace(id),
    onAdd: () => workspaces.add(),
    onBatch: (name) => workspaces.pickBatch(name),
  };
}

type NavAction = (...args: string[]) => void;

function wrapClosingDrawer(actions: NavListActions, close: () => void): NavListActions {
  return Object.fromEntries(
    Object.entries(actions).map(([name, act]: [string, NavAction]) => [
      name,
      (...args: string[]) => {
        close();
        act(...args);
      },
    ]),
  ) as Record<keyof NavListActions, NavAction>;
}
