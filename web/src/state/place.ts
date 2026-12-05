/**
 * Where the app is, ported from `orbit.tui.view.place`'s rules for a connected frontend: the
 * workspace it's on and the session it views, from the `Catalog` and each `Snapshot`.
 */

import type { Attach, Snapshot } from "../protocol";

/** What the place reads of a workspace the `Catalog` lists. */
interface Served {
  readonly id: string;
  readonly sessions: readonly { readonly id: string; readonly name: string }[];
}

/**
 * Where the app is: on the workspace `workspace`, viewing the session `session`, named
 * `sessionName` as its `Snapshot` names it, with the `Attach` sent, `attaching`, until its
 * `Snapshot` or refusal answers it.
 */
export interface Place {
  readonly workspace: string | null;
  readonly session: string | null;
  readonly sessionName: string;
  readonly attaching: Attach | null;
}

/** On no workspace, viewing no session, as the app opens. */
export const NOWHERE: Place = { workspace: null, session: null, sessionName: "", attaching: null };

/** `place` once `attach` is sent, awaiting its answer. */
export function placeAttaching(place: Place, attach: Attach): Place {
  return { ...place, attaching: attach };
}

/** `place` once the `Attach` it sent is refused: where it was. */
export function placeRefused(place: Place): Place {
  return { ...place, attaching: null };
}

/**
 * `place` once `snapshot` comes, for `workspace` if its envelope says, else for the workspace of
 * the `Attach` sent, else the one the app is on: on that workspace, viewing its session.
 */
export function placeViewing(place: Place, snapshot: Snapshot, workspace: string | null): Place {
  return {
    workspace: workspace ?? place.attaching?.workspace ?? place.workspace,
    session: snapshot.session.id,
    sessionName: snapshot.session.name,
    attaching: null,
  };
}

/** `place` once the `Catalog` lists `workspaces`: on none once the one it's on isn't listed. */
export function placeServed(place: Place, workspaces: readonly Served[]): Place {
  const listed = workspaces.some((entry) => entry.id === place.workspace);
  return place.workspace === null || listed ? place : { ...NOWHERE, attaching: place.attaching };
}

/**
 * The name of the session `place` views, as the `Catalog`'s `workspaces` name it, renamed
 * perhaps, or else as its `Snapshot` did.
 */
export function viewedName(place: Place, workspaces: readonly Served[]): string {
  const entry = workspaces.find((each) => each.id === place.workspace);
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
