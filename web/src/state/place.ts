import type { Attach, Snapshot } from "../protocol";
import { findById } from "./ids";

interface Served {
  readonly id: string;
  readonly sessions: readonly { readonly id: string; readonly name: string }[];
}

export interface Place {
  readonly workspace: string | null;
  readonly session: string | null;
  readonly sessionName: string;
  readonly attaching: Attach | null;
  readonly starting: string | null;
}

export const NOWHERE: Place = {
  workspace: null,
  session: null,
  sessionName: "",
  attaching: null,
  starting: null,
};

export function placeAttaching(place: Place, attach: Attach): Place {
  return { ...place, attaching: attach };
}

export function placeStarting(place: Place, workspace: string): Place {
  return { ...place, starting: workspace };
}

export function refusePlace(place: Place): Place {
  return { ...place, attaching: null, starting: null };
}

/** The link doesn't send a `NewSession` again on reconnecting, unlike an `Attach`, so nothing would answer it. */
export function losePlace(place: Place): Place {
  return { ...place, starting: null };
}

export function viewPlace(place: Place, snapshot: Snapshot, workspace: string | null): Place {
  return {
    workspace: workspace ?? awaitedWorkspace(place) ?? place.workspace,
    session: snapshot.session.id,
    sessionName: snapshot.session.name,
    attaching: null,
    starting: null,
  };
}

export function isSamePlace(place: Place, other: Place): boolean {
  return place.workspace === other.workspace && place.session === other.session;
}

export function servePlace(place: Place, workspaces: readonly Served[]): Place {
  if (place.workspace === null || findById(workspaces, place.workspace) !== null) {
    return place;
  }
  return { ...NOWHERE, attaching: place.attaching, starting: place.starting };
}

function awaitedWorkspace(place: Place): string | null {
  return place.attaching?.workspace ?? place.starting;
}

export function isAwaiting(place: Place): boolean {
  return place.attaching !== null || place.starting !== null;
}

export function viewedName(place: Place, workspaces: readonly Served[]): string {
  const workspace = findById(workspaces, place.workspace);
  const summary = workspace === null ? null : findById(workspace.sessions, place.session);
  return summary?.name ?? place.sessionName;
}

export function attachActive(workspace: {
  readonly id: string;
  readonly sessions: readonly { readonly id: string; readonly active?: boolean }[];
}): Attach | null {
  const active = workspace.sessions.find((summary) => summary.active === true);
  return active === undefined
    ? null
    : { type: "attach", workspace: workspace.id, session: active.id };
}
