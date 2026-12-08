/**
 * What the nav's lists show of the app's state: the workspace open, its sessions, the workspaces
 * and the batches, with a workspace's initials and the hue of its avatar, and a batch's count of
 * repositories done and the parts of its progress bar.
 */

import type { BatchSummary, RepoProgress } from "../protocol";
import {
  type AppState,
  findListedSessions,
  isCovered,
  isPicking,
  listUnbatched,
  type Workspace,
} from "../state/app";
import { canOpen, findDeleteRefusal, findRenameRefusal, type PickerRow } from "./sessions";
import { rolesIn } from "./workspaces";

/** How many role hues the avatars take theirs from, `--role-1` to `--role-6`. */
export const HUES = 6;

/** What a part of a batch's progress bar shows: its repositories done, running, held or failed. */
export type BatchTone = "ok" | "running" | "warn" | "error";

/** A part of a batch's progress bar: its `tone`, and the `share` of the batch's repositories, in percent. */
export interface BatchPart {
  readonly tone: BatchTone;
  readonly share: number;
}

/** A session the nav lists: its name, whether it's active and viewed, and what it can do. */
export interface NavSession {
  readonly id: string;
  readonly name: string;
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

/** A batch the nav lists: its name, its count of repositories done, and its progress bar's parts. */
export interface NavBatch {
  readonly name: string;
  readonly count: string;
  readonly parts: readonly BatchPart[];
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

/** The tone each repository state shows in, in the bar's order; queued ones show as the track. */
const TONES: readonly (readonly [BatchTone, readonly RepoProgress["state"][]])[] = [
  ["ok", ["done"]],
  ["running", ["running", "cloning"]],
  ["warn", ["waiting", "stuck"]],
  ["error", ["failed"]],
];

/**
 * The initials of the workspace `label`: the first letters of its first two words, or the first
 * two letters of a lone word, in capitals, such as `BW` for `billing-worker`.
 */
export function findInitials(label: string): string {
  const words = label.split(/[^\p{L}\p{N}]+/u).filter(Boolean);
  const initials = words.length > 1 ? words.slice(0, 2).map((word) => word[0]) : [words[0] ?? ""];
  return initials.join("").slice(0, 2).toUpperCase();
}

/** The role hue, from 1 to `HUES`, of the avatar of the workspace `label`, the same each time. */
export function findHue(label: string): number {
  const sum = [...label].reduce((total, char) => (total * 31 + char.charCodeAt(0)) % 997, 0);
  return (sum % HUES) + 1;
}

/** How many of `batch`'s repositories are done of how many it has, such as `3/10`. */
export function countBatch(batch: BatchSummary): string {
  const done = batch.repos.filter((progress) => progress.state === "done").length;
  return `${done}/${batch.repos.length}`;
}

/** The parts of `batch`'s progress bar, by tone, leaving out the tones none of its repositories show. */
export function listBatchParts(batch: BatchSummary): BatchPart[] {
  const total = batch.repos.length;
  return TONES.map(([tone, states]) => ({
    tone,
    count: batch.repos.filter((progress) => states.includes(progress.state)).length,
  }))
    .filter(({ count }) => count > 0)
    .map(({ tone, count }) => ({ tone, share: (count / total) * 100 }));
}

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
