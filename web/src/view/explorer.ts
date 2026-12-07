/**
 * The explorer's wording and rules, ported from `orbit.tui.view.explorer`: what each directory's
 * row says, which rows show, the paths listing or adding one sends, and which listing answers
 * the one asked for.
 */

import type { DirectoryEntry, DirectoryListing } from "../protocol";
import { joinPath, simplifyPath } from "./workspaces";

/** The explorer's name, which its dialog goes by; its heading is the directory listed. */
export const EXPLORER_TITLE = "Explorer";
/** The explorer's hint while its listing has focus, as the TUI's but for `tab`, left out. */
export const EXPLORER_HINT =
  "j/k move · l/enter open · h up · a add · . hidden · / type · esc back";
/** The field's hint while nothing was refused, as the TUI's but for `tab`, left out. */
export const FIELD_HINT = "enter add · esc back";
/** What the field shows while it's empty, as the TUI's path box does. */
export const PATH_PLACEHOLDER =
  "Absolute path on the server's host, or a repository's URL to clone";
/** The field's label. */
export const FIELD_LABEL = "Path or URL";
export const REPOSITORY_MARK = "⎇";
export const SERVED_MARK = "(served)";
/** The label of the button listing the directory above. */
export const UP_LABEL = "Up";
/** The label of the buttons adding a directory, or what's typed. */
export const ADD_LABEL = "Add";
/** The label of the button going back to the workspace picker. */
export const BACK_LABEL = "Back";
/** The label of the button showing hidden directories, or hiding them while they show. */
export function labelHidden(hidden: Hidden): string {
  return hidden === "shown" ? "Hide hidden" : "Show hidden";
}

/** Whether the explorer shows hidden directories. */
export type Hidden = "shown" | "hidden";

/**
 * What the explorer shows for `entry`: its name, marked `⎇` if it's a repository, `(served)` if
 * it's a workspace served, and `→ <target>` if it's a symlink.
 */
export function labelEntry(entry: DirectoryEntry): string {
  const name = entry.is_repository ? `${REPOSITORY_MARK} ${entry.name}` : entry.name;
  const served = (entry.workspace ?? null) === null ? [] : [SERVED_MARK];
  const target = entry.target ?? null;
  const link = target === null ? [] : [`→ ${target}`];
  return [name, ...served, ...link].join(" ");
}

/** The `entries` the explorer shows: all of them while hidden ones are `shown`, else those that aren't hidden. */
export function filterShownEntries(
  entries: readonly DirectoryEntry[],
  hidden: Hidden,
): readonly DirectoryEntry[] {
  return hidden === "shown" ? entries : entries.filter((entry) => !entry.hidden);
}

/** The path of `entry` in the directory `listing` lists. */
export function joinEntryPath(listing: DirectoryListing, entry: DirectoryEntry): string {
  return joinPath(listing.path, entry.name);
}

/**
 * The path adding `entry` in the directory `listing` lists sends: a symlink's target, from the
 * listing's path when it's relative, with `..` and `.` collapsed, so it's the path the server
 * serves the workspace at; else the entry's path.
 */
export function resolveAddedPath(listing: DirectoryListing, entry: DirectoryEntry): string {
  const target = entry.target ?? null;
  return target === null
    ? joinEntryPath(listing, entry)
    : simplifyPath(joinPath(listing.path, target));
}

/** What says how many directories `listing` leaves out, when it's truncated; none otherwise. */
export function noteLeftOut(listing: DirectoryListing): string | null {
  if (listing.truncated !== true) {
    return null;
  }
  const left = listing.total - listing.entries.length;
  return `… ${left} more not shown: type the path in the field`;
}

/** The explorer's heading: the path of the directory `listing` lists, empty before one. */
export function readHeading(listing: DirectoryListing | null): string {
  return listing === null ? "" : listing.path;
}

/**
 * Whether `listing` answers listing the directory at `asked` by its path; any listing answers
 * listing the starting directory, `null`.
 */
export function isAnswer(asked: string | null, listing: DirectoryListing): boolean {
  return asked === null || listing.path === asked;
}
