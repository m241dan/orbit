/** What the nav's lists show of the app's state: the workspace open, its sessions, the workspaces and the batches. */

import type { WorkspacePicking } from "../control/picker";
import { findListedSessions, type SessionPicking } from "../control/sessions";
import type { BatchSummary } from "../protocol";
import { type AppState, isCovered, isPicking, listUnbatched, type Workspace } from "../state/app";
import type {
  NavBatch,
  NavCurrent,
  NavListActions,
  NavLists,
  NavSession,
  NavSessions,
  NavWorkspace,
} from "../ui/NavLists";
import { countBatch, findHue, findInitials, listBatchParts } from "../view/nav";
import { canOpen, findDeleteRefusal, findRenameRefusal, type PickerRow } from "../view/sessions";
import { rolesIn } from "../view/workspaces";

/** What the nav lists in `state`. */
export function describeNavLists(state: AppState): NavLists {
  return {
    current: describeCurrent(state),
    sessions: describeSessions(state),
    workspaces: listUnbatched(state).map((workspace) => describeWorkspace(workspace, state)),
    batches: state.batches.map(describeBatch),
    covered: isPicking(state) || isCovered(state),
  };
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

/** The workspace `state` is on, as the switcher shows it; none before one is open. */
function describeCurrent(state: AppState): NavCurrent | null {
  const workspace = state.workspaces.find((entry) => entry.id === state.place.workspace);
  if (workspace === undefined) {
    return null;
  }
  return { label: workspace.label, path: workspace.path, initials: findInitials(workspace.label) };
}

/** The sessions of the workspace `state` is on, in the session picker's order; none before one is open. */
function describeSessions(state: AppState): NavSessions | null {
  const listed = findListedSessions(state);
  if (listed === null) {
    return null;
  }
  const viewed = state.place.session;
  return {
    rows: listed.rows.flatMap((row) => describeSession(row, viewed)),
    note: listed.picker.note,
    searchable: viewed !== null,
  };
}

/** The session `row` of the session picker as the nav lists it, `viewed` the one viewed; none for `New session`. */
function describeSession(row: PickerRow, viewed: string | null): NavSession[] {
  if (row.kind === "new") {
    return [];
  }
  const { summary, attached } = row;
  return [
    {
      id: summary.id,
      name: summary.name,
      active: summary.active === true,
      viewed: summary.id === viewed,
      openable: canOpen(summary),
      renamable: findRenameRefusal(summary) === null,
      deletable: findDeleteRefusal(summary, attached) === null,
    },
  ];
}

/** The `workspace` as the nav lists it, running while `state`'s agents run there. */
function describeWorkspace(workspace: Workspace, state: AppState): NavWorkspace {
  return {
    id: workspace.id,
    label: workspace.label,
    initials: findInitials(workspace.label),
    hue: findHue(workspace.label),
    running: rolesIn(state.agents, workspace.id).length > 0,
  };
}

/** The `batch` as the nav lists it. */
function describeBatch(batch: BatchSummary): NavBatch {
  return { name: batch.name, count: countBatch(batch), parts: listBatchParts(batch) };
}
