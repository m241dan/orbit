/**
 * What the nav's lists show, worked out again only when what they show of the state changes, and
 * what they do: each opens what the pickers' rows and keys open.
 */

import { useMemo } from "react";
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

/** What the nav's lists do in `state`, through the pickers' controllers `workspaces` and `sessions`. */
export function bindNavLists(
  state: AppState,
  workspaces: WorkspacePicking,
  sessions: SessionPicking,
): NavListActions {
  return {
    onSwitch: () => workspaces.open(),
    onNewSession: () => sessions.startNew(state),
    onSearch: () => sessions.open(state),
    onSession: (id) => sessions.pickListed(state, id),
    onRenameSession: (id) => sessions.renameListed(state, id),
    onDeleteSession: (id) => sessions.removeListed(state, id),
    onWorkspace: (id) => workspaces.pickWorkspace(state, id),
    onRemoveWorkspace: (id) => workspaces.removeWorkspace(state, id),
    onAdd: () => workspaces.add(state),
    onBatch: (name) => workspaces.pickBatch(state, name),
  };
}
