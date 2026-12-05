import type { LinkState } from "../link/state";
import type { EventEnvelope, WorkspaceEntry } from "../protocol";

/** A workspace the control plane serves, as the app lists it. */
export interface Workspace {
  readonly id: string;
  readonly label: string;
  /** Where it is on the control plane's host, if it has a place. */
  readonly path: string | null;
  /** Whether another orbit owns its repository. */
  readonly readOnly: boolean;
  /** Whether it's a clone orbit made, which purging it deletes. */
  readonly managed: boolean;
}

/** What the app asks of the user while the link is down: nothing, or whether to keep trying. */
export type Asking = "nothing" | "lost" | "stopped";

/** Which page shows: the app, or the one saying the user disconnected. */
export type Page = "live" | "disconnected";

/** What the app shows, made only of the events it's been told. */
export interface AppState {
  /** Counts the links started, so a reconnect starts a new one. */
  readonly generation: number;
  readonly page: Page;
  /** The control plane's version, once it welcomed the app. */
  readonly serverVersion: string | null;
  readonly workspaces: readonly Workspace[];
  /** How the link stands; `null` until it's first reported. */
  readonly link: LinkState | null;
  readonly asking: Asking;
}

/** Something that happened to the app. */
export type AppEvent =
  /** The link moved to `state`. */
  | { readonly kind: "linkChanged"; readonly state: LinkState }
  /** The control plane sent `envelope`. */
  | { readonly kind: "received"; readonly envelope: EventEnvelope }
  /** The link has been down long enough to ask whether to keep trying. */
  | { readonly kind: "lostDue" }
  /** The user chose to keep trying. */
  | { readonly kind: "keptTrying" }
  /** The user disconnected. */
  | { readonly kind: "disconnected" }
  /** The user asked to connect anew. */
  | { readonly kind: "reconnected" };

/** The app before any link started. */
export const INITIAL_STATE: AppState = {
  generation: 0,
  page: "live",
  serverVersion: null,
  workspaces: [],
  link: null,
  asking: "nothing",
};

/** `entry`, from a `Catalog`, as the app lists it. */
export function toWorkspace(entry: WorkspaceEntry): Workspace {
  const { id, label, path = null, read_only: readOnly = false, managed = false } = entry;
  return { id, label, path, readOnly, managed };
}

/**
 * What `state` asks once the link moves to `link`: nothing once connected or ended, whether to
 * keep trying at once when the control plane stopped, unless something's being asked, and
 * otherwise what it asked.
 */
function askAfter(state: AppState, link: LinkState): Asking {
  switch (link.kind) {
    case "reconnecting":
      return state.asking;
    case "stopped":
      return state.asking === "nothing" ? "stopped" : state.asking;
    default:
      return "nothing";
  }
}

/** `state` once the control plane sent `envelope`. */
function receive(state: AppState, envelope: EventEnvelope): AppState {
  const payload = envelope.payload;
  switch (payload.type) {
    case "welcome":
      return { ...state, serverVersion: payload.server_version };
    case "catalog":
      return { ...state, workspaces: payload.workspaces.map(toWorkspace) };
    default:
      return state;
  }
}

/** `state` once it's due to ask whether to keep trying, unless it's asking or the link is up. */
function askLost(state: AppState): AppState {
  const down = state.link?.kind === "reconnecting";
  return down && state.asking === "nothing" ? { ...state, asking: "lost" } : state;
}

type Handlers = {
  readonly [Kind in AppEvent["kind"]]: (
    state: AppState,
    event: Extract<AppEvent, { kind: Kind }>,
  ) => AppState;
};

const HANDLERS: Handlers = {
  linkChanged: (state, { state: link }) => ({ ...state, link, asking: askAfter(state, link) }),
  received: (state, { envelope }) => receive(state, envelope),
  lostDue: askLost,
  keptTrying: (state) => ({ ...state, asking: "nothing" }),
  disconnected: (state) => ({ ...state, page: "disconnected", asking: "nothing" }),
  reconnected: (state) => ({ ...INITIAL_STATE, generation: state.generation + 1 }),
};

/** The app's state once `event` happened to it in `state`. */
export function reduce(state: AppState, event: AppEvent): AppState {
  const handle = HANDLERS[event.kind] as (state: AppState, event: AppEvent) => AppState;
  return handle(state, event);
}

/** When the link in `state` went down, while it's down and the app is live; else `null`. */
export function lostSince(state: AppState): number | null {
  const link = state.link;
  return state.page === "live" && link?.kind === "reconnecting" ? link.since : null;
}
