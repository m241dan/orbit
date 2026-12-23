import type { DirectoryEntry, DirectoryListing } from "../protocol";
import { joinPath, simplifyPath } from "./workspaces";

export const EXPLORER_TITLE = "Explorer";
export const EXPLORER_HINT =
  "j/k move · l/enter open · h up · a add · . hidden · / type · esc back";
export const FIELD_HINT = "tab complete · enter add · esc back";
export const PATH_PLACEHOLDER =
  "Absolute path on the server's host, or a repository's URL to clone";
export const FIELD_LABEL = "Path or URL";
export const REPOSITORY_MARK = "⎇";
export const SERVED_MARK = "(served)";
export const UP_LABEL = "Up";
export const ADD_LABEL = "Add";
export const BACK_LABEL = "Back";
export function labelHidden(hidden: Hidden): string {
  return hidden === "shown" ? "Hide hidden" : "Show hidden";
}

export type Hidden = "shown" | "hidden";

export function labelEntry(entry: DirectoryEntry): string {
  const name = entry.is_repository ? `${REPOSITORY_MARK} ${entry.name}` : entry.name;
  const served = (entry.workspace ?? null) === null ? [] : [SERVED_MARK];
  const target = entry.target ?? null;
  const link = target === null ? [] : [`→ ${target}`];
  return [name, ...served, ...link].join(" ");
}

export function isAddable(entry: DirectoryEntry): boolean {
  return entry.is_repository;
}

export function filterShownEntries(
  entries: readonly DirectoryEntry[],
  hidden: Hidden,
): readonly DirectoryEntry[] {
  return hidden === "shown" ? entries : entries.filter((entry) => !entry.hidden);
}

export function joinEntryPath(listing: DirectoryListing, entry: DirectoryEntry): string {
  return joinPath(listing.path, entry.name);
}

/** A symlink's target with `..` and `.` collapsed, the path the server serves the workspace at. */
export function resolveAddedPath(listing: DirectoryListing, entry: DirectoryEntry): string {
  const target = entry.target ?? null;
  return target === null
    ? joinEntryPath(listing, entry)
    : simplifyPath(joinPath(listing.path, target));
}

export function noteLeftOut(listing: DirectoryListing): string | null {
  if (listing.truncated !== true) {
    return null;
  }
  const left = listing.total - listing.entries.length;
  return `… ${left} more not shown: type the path in the field`;
}

export function readHeading(listing: DirectoryListing | null): string {
  return listing === null ? "" : listing.path;
}

export function isAnswer(asked: string | null, listing: DirectoryListing): boolean {
  return asked === null || listing.path === asked;
}

export interface Completion {
  readonly text: string;
  readonly candidates: readonly string[];
}

/** The parent Python's `posixpath.dirname` gives. */
export function findCompletionParent(text: string): string | null {
  if (!text.startsWith("/")) {
    return null;
  }
  const head = text.slice(0, text.lastIndexOf("/") + 1);
  return /^\/+$/.test(head) ? head : head.replace(/\/+$/, "");
}

function cutToShared(shared: string, name: string): string {
  const differs = [...shared].findIndex((char, at) => name[at] !== char);
  return differs === -1 ? shared : shared.slice(0, differs);
}

export function completePath(text: string, names: readonly string[]): Completion | null {
  const stem = text.slice(text.lastIndexOf("/") + 1);
  const matches = names.filter((name) => name.startsWith(stem));
  const head = text.slice(0, text.length - stem.length);
  if (matches.length === 0) {
    return null;
  }
  if (matches.length === 1) {
    return { text: `${head}${matches[0]}/`, candidates: [] };
  }
  return { text: `${head}${matches.reduce(cutToShared)}`, candidates: matches };
}

export function joinCandidates(candidates: readonly string[]): string {
  return candidates.join("  ");
}
