/** What the nav's lists do: each opens what the pickers' rows and keys open. */

import type { WorkspacePicking } from "../control/picker";
import type { SessionPicking } from "../control/sessions";
import type { AppState } from "../state/app";
import type { NavListActions } from "../ui/NavLists";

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
