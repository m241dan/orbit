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

export const CHOOSE_WORKSPACE = "Choose a workspace";
export const SWITCH_LABEL = "Switch workspace";
export const SEARCH_LABEL = "Search sessions";
export const BATCHES_TITLE = "Batches";
export const NO_BATCHES = "No batches yet.";
export const RUNNING_LABEL = "Agents running";
export const ACTIVE_LABEL = "active";
export const NAV_LABEL = "Workspaces and sessions";
export const COLLAPSE_NAV_LABEL = "Collapse nav";
export const EXPAND_NAV_LABEL = "Expand nav";
export const SESSIONS_RAIL_LABEL = "Sessions";
export const NARROWEST_QUERY = "(width < 760px)";

export function wordActionsFor(name: string): string {
  return `Actions for ${name}`;
}

export type BatchTone = "ok" | "running" | "warn" | "error";

export interface BatchPart {
  readonly tone: BatchTone;
  readonly share: number;
}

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

export interface NavSessions {
  readonly rows: readonly NavSession[];
  readonly note: string | null;
  readonly searchable: boolean;
}

export interface NavWorkspace {
  readonly id: string;
  readonly label: string;
  readonly initials: string;
  readonly hue: number;
  readonly running: boolean;
}

export interface NavBatch {
  readonly name: string;
  readonly count: string;
  readonly parts: readonly BatchPart[];
  readonly viewed: boolean;
}

export interface NavCurrent {
  readonly label: string;
  readonly path: string | null;
  readonly initials: string;
}

export interface NavLists {
  readonly current: NavCurrent | null;
  readonly sessions: NavSessions | null;
  readonly workspaces: readonly NavWorkspace[];
  readonly batches: readonly NavBatch[];
  readonly covered: boolean;
}

export type RowIcon = "batch" | "start" | "add";

export type RowLead =
  | { readonly kind: "avatar"; readonly initials: string; readonly hue: number }
  | { readonly kind: "cloning" }
  | { readonly kind: "icon"; readonly icon: RowIcon };

export interface DescribedRow {
  readonly key: string;
  readonly lead: RowLead;
  readonly label: string;
  readonly running: boolean;
  readonly removable: boolean;
}

const BAR_TONES: readonly BatchTone[] = ["ok", "running", "warn", "error"];

export function findInitials(label: string): string {
  const words = label.split(/[^\p{L}\p{N}]+/u).filter(Boolean);
  const initials = words.length > 1 ? words.slice(0, 2).map((word) => word[0]) : [words[0] ?? ""];
  return initials.join("").slice(0, 2).toUpperCase();
}

export function findHue(label: string): number {
  return pickRoleHue(label);
}

export function countBatch(batch: BatchSummary): string {
  return `${countDone(batch)}/${batch.repos.length}`;
}

export function listBatchParts(batch: BatchSummary): BatchPart[] {
  const total = batch.repos.length;
  return BAR_TONES.map((tone) => ({
    tone,
    count: countRepos(batch, listToneStates(tone)),
  }))
    .filter(({ count }) => count > 0)
    .map(({ tone, count }) => ({ tone, share: (count / total) * 100 }));
}

/** `useNavLists` memoises on these fields, so a slice the lists start reading must join them. */
export type NavSource = Pick<
  AppState,
  "workspaces" | "batches" | "place" | "agents" | "picker" | "sessions" | "navNote"
> & { readonly covered: boolean };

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

export function describeNavLists(source: NavSource): NavLists {
  return {
    current: describeCurrent(source),
    sessions: describeSessions(source),
    workspaces: listUnbatched(source).map((workspace) => describeWorkspace(workspace, source)),
    batches: source.batches.map((batch) => describeBatch(batch, findViewedBatch(source))),
    covered: isPicking(source) || source.covered,
  };
}

function describeCurrent(source: NavSource): NavCurrent | null {
  const workspace = findById(source.workspaces, source.place.workspace);
  if (workspace === null) {
    return null;
  }
  return { label: workspace.label, path: workspace.path, initials: findInitials(workspace.label) };
}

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

function describeWorkspace(workspace: Workspace, source: NavSource): NavWorkspace {
  return {
    id: workspace.id,
    label: workspace.label,
    initials: findInitials(workspace.label),
    hue: findHue(workspace.label),
    running: isRunningIn(source.agents, workspace.id),
  };
}

export function isRunningIn(agents: readonly AgentRef[], id: string): boolean {
  return rolesIn(agents, id).length > 0;
}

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

function describeBatch(batch: BatchSummary, viewed: string | null): NavBatch {
  return {
    name: batch.name,
    count: countBatch(batch),
    parts: listBatchParts(batch),
    viewed: batch.name === viewed,
  };
}

function findViewedBatch(source: NavSource): string | null {
  const picker = source.picker;
  return picker.kind === "open" && picker.batch.kind === "open" ? picker.batch.name : null;
}
