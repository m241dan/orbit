/**
 * What the nav's lists show of the app's state: the workspace open, its sessions, the workspaces
 * and the batches, with a workspace's initials and the hue of its avatar, and a batch's count of
 * repositories done and the parts of its progress bar; and what each row of the workspace picker
 * shows.
 */

import type { AgentRef, BatchSummary } from "../protocol";
import {
  type AppState,
  findListedSessions,
  isCovered,
  isPicking,
  listUnbatched,
  type Workspace,
} from "../state/app";
import { findById } from "../state/ids";
import { countDone, countRepos, listToneStates, wordBatch } from "./batches";
import { START_BATCH_LABEL } from "./batchStart";
import { pickRoleHue } from "./roles";
import { canOpen, findDeleteRefusal, findRenameRefusal, type PickerRow } from "./sessions";
import {
  ADD_PATH_LABEL,
  cloneLabel,
  rolesIn,
  type WorkspaceRow,
  workspaceLabel,
} from "./workspaces";

/** What the workspace switcher says before a workspace is open. */
export const CHOOSE_WORKSPACE = "Choose a workspace";
/** What the workspace switcher does, which its title names with its key. */
export const SWITCH_LABEL = "Switch workspace";
/** The label of the button searching the sessions, as `ctrl+p` does. */
export const SEARCH_LABEL = "Search sessions";
/** The title of the nav's batches. */
export const BATCHES_TITLE = "Batches";
/** What the nav's Batches say while there are none. */
export const NO_BATCHES = "No batches yet.";
/** What the status dot of a workspace with agents running in it says. */
export const RUNNING_LABEL = "Agents running";
/** What the pill marking the workspace's active session says. */
export const ACTIVE_LABEL = "active";
/** The label of the nav, holding the workspaces and sessions. */
export const NAV_LABEL = "Workspaces and sessions";
/** What collapsing the nav to its rail of icons does, as its toggle and the shortcut sheet say. */
export const COLLAPSE_NAV_LABEL = "Collapse nav";
/** What the rail's toggle does: show the nav in full again. */
export const EXPAND_NAV_LABEL = "Expand nav";
/** The label of the rail's button opening the session picker. */
export const SESSIONS_RAIL_LABEL = "Sessions";
/** The windows below 760px wide, where the nav is a drawer, opened by the menu button, never a rail. */
export const NARROWEST_QUERY = "(width < 760px)";

/** The label of the `⋯` button opening the menu of the row named `name`. */
export function wordActionsFor(name: string): string {
  return `Actions for ${name}`;
}

/** What a part of a batch's progress bar shows: its repositories done, running, held or failed. */
export type BatchTone = "ok" | "running" | "warn" | "error";

/** A part of a batch's progress bar: its `tone`, and the `share` of the batch's repositories, in percent. */
export interface BatchPart {
  readonly tone: BatchTone;
  readonly share: number;
}

/**
 * A session the nav lists: its name, when it was last active, if that's known, whether it's active
 * and viewed, and what it can do.
 */
export interface NavSession {
  readonly id: string;
  readonly name: string;
  readonly lastActive: string | null;
  readonly active: boolean;
  readonly viewed: boolean;
  readonly openable: boolean;
  readonly renamable: boolean;
  readonly deletable: boolean;
}

/** The sessions the nav lists, the note under their heading, and whether they can be searched. */
export interface NavSessions {
  readonly rows: readonly NavSession[];
  readonly note: string | null;
  readonly searchable: boolean;
}

/** A workspace the nav lists: its label, its avatar's initials and hue, and whether agents run. */
export interface NavWorkspace {
  readonly id: string;
  readonly label: string;
  readonly initials: string;
  readonly hue: number;
  readonly running: boolean;
}

/**
 * A batch the nav lists: its name, its count of repositories done, its progress bar's parts, and
 * whether the batch view shows it.
 */
export interface NavBatch {
  readonly name: string;
  readonly count: string;
  readonly parts: readonly BatchPart[];
  readonly viewed: boolean;
}

/** The workspace open, with its avatar's initials, as the switcher shows it. */
export interface NavCurrent {
  readonly label: string;
  readonly path: string | null;
  readonly initials: string;
}

/**
 * What the nav lists: the workspace open, if one is, its sessions, none before it's open, the
 * workspaces and the batches; and whether something covers them, as a picker does.
 */
export interface NavLists {
  readonly current: NavCurrent | null;
  readonly sessions: NavSessions | null;
  readonly workspaces: readonly NavWorkspace[];
  readonly batches: readonly NavBatch[];
  readonly covered: boolean;
}

/** The icon leading a workspace picker row that isn't a workspace or a clone: a batch's, starting one, or adding. */
export type RowIcon = "batch" | "start" | "add";

/** What leads a row of the workspace picker: a workspace's avatar, a clone's spinner, or an icon. */
export type RowLead =
  | { readonly kind: "avatar"; readonly initials: string; readonly hue: number }
  | { readonly kind: "cloning" }
  | { readonly kind: "icon"; readonly icon: RowIcon };

/**
 * What a row of the workspace picker shows: its key, what leads it and what it says, whether
 * agents run in it, and whether it can be removed.
 */
export interface DescribedRow {
  readonly key: string;
  readonly lead: RowLead;
  readonly label: string;
  readonly running: boolean;
  readonly removable: boolean;
}

/** The tones the bar shows, in its order; the repositories in plain states show as the track. */
const BAR_TONES: readonly BatchTone[] = ["ok", "running", "warn", "error"];

/**
 * The initials of the workspace `label`: the first letters of its first two words, or the first
 * two letters of a lone word, in capitals, such as `BW` for `billing-worker`.
 */
export function findInitials(label: string): string {
  const words = label.split(/[^\p{L}\p{N}]+/u).filter(Boolean);
  const initials = words.length > 1 ? words.slice(0, 2).map((word) => word[0]) : [words[0] ?? ""];
  return initials.join("").slice(0, 2).toUpperCase();
}

/** The role hue, from 1 to `ROLE_HUES`, of the avatar of the workspace `label`, the same each time. */
export function findHue(label: string): number {
  return pickRoleHue(label);
}

/** How many of `batch`'s repositories are done of how many it has, such as `3/10`. */
export function countBatch(batch: BatchSummary): string {
  return `${countDone(batch)}/${batch.repos.length}`;
}

/** The parts of `batch`'s progress bar, by tone, leaving out the tones none of its repositories show. */
export function listBatchParts(batch: BatchSummary): BatchPart[] {
  const total = batch.repos.length;
  return BAR_TONES.map((tone) => ({
    tone,
    count: countRepos(batch, listToneStates(tone)),
  }))
    .filter(({ count }) => count > 0)
    .map(({ tone, count }) => ({ tone, share: (count / total) * 100 }));
}

/**
 * What the nav's lists read of the app's state: its slices, and whether something covers the
 * page. `useNavLists` memoises on its fields, so a slice the lists start reading joins them here.
 */
export type NavSource = Pick<
  AppState,
  "workspaces" | "batches" | "place" | "agents" | "picker" | "sessions" | "navNote"
> & { readonly covered: boolean };

/** What the nav's lists read of `state`. */
export function readNavSource(state: AppState): NavSource {
  return {
    workspaces: state.workspaces,
    batches: state.batches,
    place: state.place,
    agents: state.agents,
    picker: state.picker,
    sessions: state.sessions,
    navNote: state.navNote,
    covered: isCovered(state),
  };
}

/** What the nav lists of `source`. */
export function describeNavLists(source: NavSource): NavLists {
  return {
    current: describeCurrent(source),
    sessions: describeSessions(source),
    workspaces: listUnbatched(source).map((workspace) => describeWorkspace(workspace, source)),
    batches: source.batches.map((batch) => describeBatch(batch, findViewedBatch(source))),
    covered: isPicking(source) || source.covered,
  };
}

/** The workspace `source` is on, as the switcher shows it; none before one is open. */
function describeCurrent(source: NavSource): NavCurrent | null {
  const workspace = findById(source.workspaces, source.place.workspace);
  if (workspace === null) {
    return null;
  }
  return { label: workspace.label, path: workspace.path, initials: findInitials(workspace.label) };
}

/** The sessions of the workspace `source` is on, in the session picker's order; none before one is open. */
function describeSessions(source: NavSource): NavSessions | null {
  const listed = findListedSessions(source);
  if (listed === null) {
    return null;
  }
  const viewed = source.place.session;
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
      lastActive: summary.last_active ?? null,
      active: summary.active === true,
      viewed: summary.id === viewed,
      openable: canOpen(summary),
      renamable: findRenameRefusal(summary) === null,
      deletable: findDeleteRefusal(summary, attached) === null,
    },
  ];
}

/** The `workspace` as the nav lists it, running while `source`'s agents run there. */
function describeWorkspace(workspace: Workspace, source: NavSource): NavWorkspace {
  return {
    id: workspace.id,
    label: workspace.label,
    initials: findInitials(workspace.label),
    hue: findHue(workspace.label),
    running: isRunningIn(source.agents, workspace.id),
  };
}

/** Whether any of `agents` runs in the workspace `id`, as its running dot shows. */
export function isRunningIn(agents: readonly AgentRef[], id: string): boolean {
  return rolesIn(agents, id).length > 0;
}

/** What `row` of the workspace picker shows, a workspace's with the `agents` running in it. */
export function describeRow(
  row: WorkspaceRow<Workspace>,
  agents: readonly AgentRef[],
): DescribedRow {
  const plain = { running: false, removable: false };
  switch (row.kind) {
    case "workspace":
      return {
        key: row.workspace.id,
        lead: {
          kind: "avatar",
          initials: findInitials(row.workspace.label),
          hue: findHue(row.workspace.label),
        },
        label: workspaceLabel(row.workspace, agents),
        running: isRunningIn(agents, row.workspace.id),
        removable: true,
      };
    case "cloning":
      return {
        key: `cloning ${row.cloning.url}`,
        lead: { kind: "cloning" },
        label: cloneLabel(row.cloning),
        ...plain,
      };
    case "batch":
      return {
        key: `batch ${row.batch.name}`,
        lead: { kind: "icon", icon: "batch" },
        label: wordBatch(row.batch),
        ...plain,
      };
    case "start":
      return {
        key: "start",
        lead: { kind: "icon", icon: "start" },
        label: START_BATCH_LABEL,
        ...plain,
      };
    case "add":
      return { key: "add", lead: { kind: "icon", icon: "add" }, label: ADD_PATH_LABEL, ...plain };
  }
}

/** The `batch` as the nav lists it, `viewed` the name of the batch the batch view shows. */
function describeBatch(batch: BatchSummary, viewed: string | null): NavBatch {
  return {
    name: batch.name,
    count: countBatch(batch),
    parts: listBatchParts(batch),
    viewed: batch.name === viewed,
  };
}

/** The name of the batch the batch view shows in `source`; none while it's closed. */
function findViewedBatch(source: NavSource): string | null {
  const picker = source.picker;
  return picker.kind === "open" && picker.batch.kind === "open" ? picker.batch.name : null;
}
