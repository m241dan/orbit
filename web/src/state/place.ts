/**
 * Where the app is, ported from `orbit.tui.view.place`'s rules for a connected frontend: the
 * workspace it's on and the session it views, from the `Catalog` and each `Snapshot`.
 */

import type { Attach, Snapshot } from "../protocol";
import { findWorkspace } from "./workspaces";

/** What the place reads of a workspace the `Catalog` lists. */
interface Served {
  readonly id: string;
  readonly sessions: readonly { readonly id: string; readonly name: string }[];
}

/**
 * Where the app is: on the workspace `workspace`, viewing the session `session`, named
 * `sessionName` as its `Snapshot` names it, with the `Attach` sent, `attaching`, and the
 * workspace a `NewSession` sent is starting a session on, `starting`, until a `Snapshot` or a
 * refusal answers them.
 */
export interface Place {
  readonly workspace: string | null;
  readonly session: string | null;
  readonly sessionName: string;
  readonly attaching: Attach | null;
  readonly starting: string | null;
}

/** On no workspace, viewing no session, as the app opens. */
export const NOWHERE: Place = {
  workspace: null,
  session: null,
  sessionName: "",
  attaching: null,
  starting: null,
};

/** `place` once `attach` is sent, awaiting its answer. */
export function placeAttaching(place: Place, attach: Attach): Place {
  return { ...place, attaching: attach };
}

/** `place` once a `NewSession` is sent to start a session on the workspace `workspace`. */
export function placeStarting(place: Place, workspace: string): Place {
  return { ...place, starting: workspace };
}

/** `place` once the `Attach` or `NewSession` it sent is refused: where it was. */
export function refusePlace(place: Place): Place {
  return { ...place, attaching: null, starting: null };
}

/**
 * `place` once the link leaves `connected`: no longer awaiting the `NewSession` sent, which the
 * link doesn't send again on reconnecting, unlike the `Attach` it holds, so nothing would answer
 * it.
 */
export function losePlace(place: Place): Place {
  return { ...place, starting: null };
}

/**
 * `place` once `snapshot` comes, for `workspace` if its envelope says, else for the workspace of
 * the `Attach` sent, else of the `NewSession` sent, else the one the app is on: on that
 * workspace, viewing its session, awaiting nothing.
 */
export function viewPlace(place: Place, snapshot: Snapshot, workspace: string | null): Place {
  return {
    workspace: workspace ?? awaitedWorkspace(place) ?? place.workspace,
    session: snapshot.session.id,
    sessionName: snapshot.session.name,
    attaching: null,
    starting: null,
  };
}

/** Whether `place` and `other` view the same session on the same workspace. */
export function isSamePlace(place: Place, other: Place): boolean {
  return place.workspace === other.workspace && place.session === other.session;
}

/**
 * `place` once the `Catalog` lists `workspaces`: on none once the one it's on isn't listed,
 * still awaiting what it awaited.
 */
export function servePlace(place: Place, workspaces: readonly Served[]): Place {
  const listed = workspaces.some((entry) => entry.id === place.workspace);
  if (place.workspace === null || listed) {
    return place;
  }
  return { ...NOWHERE, attaching: place.attaching, starting: place.starting };
}

/** The workspace of the `Attach` `place` awaits, else of the `NewSession`; none if neither. */
function awaitedWorkspace(place: Place): string | null {
  return place.attaching?.workspace ?? place.starting;
}

/** Whether `place` awaits the answer to an `Attach` or a `NewSession` it sent. */
export function isAwaiting(place: Place): boolean {
  return place.attaching !== null || place.starting !== null;
}

/**
 * The name of the session `place` views, as the `Catalog`'s `workspaces` name it, renamed
 * perhaps, or else as its `Snapshot` did.
 */
export function viewedName(place: Place, workspaces: readonly Served[]): string {
  const entry = findWorkspace(workspaces, place.workspace);
  const summary = entry?.sessions.find((each) => each.id === place.session);
  return summary?.name ?? place.sessionName;
}

/** Attaching to the active session of the workspace `workspace`; none if it has none. */
export function attachActive(workspace: {
  readonly id: string;
  readonly sessions: readonly { readonly id: string; readonly active?: boolean }[];
}): Attach | null {
  const active = workspace.sessions.find((summary) => summary.active === true);
  return active === undefined
    ? null
    : { type: "attach", workspace: workspace.id, session: active.id };
}
