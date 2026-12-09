/**
 * The explorer over the server host's directories, as `orbit.tui.view.explorer.Explorer` follows
 * it: the listing shown, the one asked for, the highlight, the field, what was refused and the
 * path typed being completed.
 */

import type { DirectoryEntry, DirectoryListing } from "../protocol";
import {
  completePath,
  filterShownEntries,
  findCompletionParent,
  type Hidden,
  isAnswer,
  joinEntryPath,
} from "../view/explorer";
import { keptHighlight } from "../view/keptHighlight";

/**
 * Where the explorer stands with the listing last asked for: shown, or awaited, the directory at
 * `asked` (`null` for the server's starting one), with a listing for another path `held` until
 * the one asked for is accepted, as a symlink followed gives one.
 */
export type ListingAsked =
  | { readonly kind: "shown" }
  | {
      readonly kind: "awaited";
      readonly asked: string | null;
      readonly held: DirectoryListing | null;
    };

/**
 * Where the explorer stands with completing the path typed from a listing asked for alone: not,
 * or awaiting request number `request`, the listing of the directory typed as `parent`, with the
 * `listing` come for it, if one has, until it's accepted.
 */
export type Completing =
  | { readonly kind: "idle" }
  | {
      readonly kind: "awaited";
      readonly request: number;
      readonly parent: string;
      readonly listing: DirectoryListing | null;
    };

/** Which part of the explorer the keys go to: its listing, or its path or URL field. */
export type ExplorerFocus = "list" | "field";

/** Where a refusal shows: under the listing, or in the field's hint. */
export type NotePlace = "list" | "field";

/**
 * The explorer: closed, or open on the `listing` shown (none before the first comes), as it
 * stands with the listing `asked` for, its `hidden` directories shown or not, the row
 * `highlighted`, if any, the `note` under the listing, the `field`'s text and its own
 * `fieldNote`, where its `focus` is, how it stands with `completing` the path typed, and the
 * `candidates` it may be completed to, listed under the field.
 */
export type Explorer =
  | { readonly kind: "closed" }
  | {
      readonly kind: "open";
      readonly listing: DirectoryListing | null;
      readonly asked: ListingAsked;
      readonly hidden: Hidden;
      readonly highlighted: number | null;
      readonly note: string | null;
      readonly field: string;
      readonly fieldNote: string | null;
      readonly focus: ExplorerFocus;
      readonly completing: Completing;
      readonly candidates: readonly string[];
    };

/** The explorer while it's open. */
export type OpenExplorer = Extract<Explorer, { kind: "open" }>;

/** The explorer closed. */
export const EXPLORER_CLOSED: Explorer = { kind: "closed" };

/** The explorer as it opens, awaiting the listing of the server's starting directory. */
export const EXPLORER_OPENED: Explorer = {
  kind: "open",
  listing: null,
  asked: { kind: "awaited", asked: null, held: null },
  hidden: "hidden",
  highlighted: null,
  note: null,
  field: "",
  fieldNote: null,
  focus: "list",
  completing: { kind: "idle" },
  candidates: [],
};

/** The directories `explorer` shows, in order; none while it's closed or before a listing. */
export function listShownEntries(explorer: Explorer): readonly DirectoryEntry[] {
  if (explorer.kind === "closed" || explorer.listing === null) {
    return [];
  }
  return filterShownEntries(explorer.listing.entries, explorer.hidden);
}

/** The paths of the directories `explorer` shows, in order, which key their rows. */
function listShownPaths(explorer: OpenExplorer): string[] {
  const listing = explorer.listing;
  if (listing === null) {
    return [];
  }
  return listShownEntries(explorer).map((entry) => joinEntryPath(listing, entry));
}

/** A directory the explorer shows, and the `listing` it's in. */
export interface ShownEntry {
  readonly listing: DirectoryListing;
  readonly entry: DirectoryEntry;
}

/** The directory on row `index` of `explorer`, with its listing; none past its rows or for `null`. */
export function findEntryAt(explorer: Explorer, index: number | null): ShownEntry | null {
  if (explorer.kind === "closed" || explorer.listing === null || index === null) {
    return null;
  }
  const entry = filterShownEntries(explorer.listing.entries, explorer.hidden)[index];
  return entry === undefined ? null : { listing: explorer.listing, entry };
}

/** The directory highlighted in `explorer`, with its listing, if one is. */
export function findHighlightedEntry(explorer: Explorer): ShownEntry | null {
  return findEntryAt(explorer, explorer.kind === "open" ? explorer.highlighted : null);
}

/** `explorer` awaiting the listing of the directory at `path`, its note cleared, if it's open. */
export function askListing(explorer: Explorer, path: string | null): Explorer {
  if (explorer.kind === "closed") {
    return explorer;
  }
  return { ...explorer, asked: { kind: "awaited", asked: path, held: null }, note: null };
}

/**
 * `explorer` once `listing` comes: shown if it answers the listing awaited, by its path; held to
 * complete from while a listing's awaited for that, unless it answered the one awaited for
 * another path, as that one may have its symlinks followed; else held until the one awaited is
 * accepted, as a symlink followed gives another path; else, with none awaited, a late answer,
 * left out.
 */
export function receiveListing(explorer: Explorer, listing: DirectoryListing): Explorer {
  if (explorer.kind === "closed") {
    return explorer;
  }
  const asked = explorer.asked;
  const answered = asked.kind === "awaited" && isAnswer(asked.asked, listing);
  const held = holdToComplete(explorer, listing, answered);
  if (answered) {
    return showListing(held, listing);
  }
  if (asked.kind === "shown" || held !== explorer) {
    return held;
  }
  return { ...held, asked: { ...asked, held: listing } };
}

/**
 * `explorer` holding `listing` to complete from, while a listing's awaited for that, unless it
 * `answered` the one awaited for another path; else `explorer` itself.
 */
function holdToComplete(
  explorer: OpenExplorer,
  listing: DirectoryListing,
  answered: boolean,
): OpenExplorer {
  const completing = explorer.completing;
  const toComplete =
    completing.kind === "awaited" && (!answered || listing.path === completing.parent);
  return toComplete ? { ...explorer, completing: { ...completing, listing } } : explorer;
}

/** `explorer` once the listing awaited is accepted: showing the one held for it, if any. */
export function acceptListing(explorer: Explorer): Explorer {
  if (explorer.kind === "closed" || explorer.asked.kind === "shown") {
    return explorer;
  }
  const held = explorer.asked.held;
  return held === null ? { ...explorer, asked: { kind: "shown" } } : showListing(explorer, held);
}

/** `explorer` showing `why` the listing awaited was refused under the one shown, which stays. */
export function refuseListing(explorer: Explorer, why: string): Explorer {
  if (explorer.kind === "closed") {
    return explorer;
  }
  return { ...explorer, asked: { kind: "shown" }, note: why };
}

/** `explorer` showing `listing` in place of the one shown, its first directory highlighted. */
function showListing(explorer: OpenExplorer, listing: DirectoryListing): OpenExplorer {
  const shown: OpenExplorer = { ...explorer, listing, asked: { kind: "shown" } };
  return { ...shown, highlighted: listShownEntries(shown).length > 0 ? 0 : null };
}

/** `explorer` with the highlight moved `by` rows, kept within them. */
export function moveExplorer(explorer: Explorer, by: number): Explorer {
  if (explorer.kind === "closed" || explorer.highlighted === null) {
    return explorer;
  }
  return highlightExplorer(explorer, explorer.highlighted + by);
}

/** `explorer` with row `index` highlighted, kept within the rows, its listing taking the keys. */
export function highlightExplorer(explorer: Explorer, index: number): Explorer {
  const rows = listShownEntries(explorer).length;
  if (explorer.kind === "closed" || rows === 0) {
    return explorer;
  }
  return { ...explorer, highlighted: Math.max(0, Math.min(index, rows - 1)), focus: "list" };
}

/** `explorer` showing hidden directories, or hiding them, the highlight kept on its directory. */
export function toggleHidden(explorer: Explorer): Explorer {
  if (explorer.kind === "closed") {
    return explorer;
  }
  const hidden: Hidden = explorer.hidden === "shown" ? "hidden" : "shown";
  const toggled = { ...explorer, hidden };
  return { ...toggled, highlighted: keepHighlight(explorer, toggled) };
}

/**
 * The row highlighted in `after` once the rows `before` shows change to its own: on the directory
 * it was on, or where it was if that one's gone, or else on the first; none for no rows.
 */
function keepHighlight(before: OpenExplorer, after: OpenExplorer): number | null {
  const paths = listShownPaths(after);
  if (paths.length === 0) {
    return null;
  }
  const highlighted = before.highlighted;
  return highlighted === null ? 0 : keptHighlight(listShownPaths(before), highlighted, paths);
}

/** `explorer` with `text` typed in its field. */
export function writeField(explorer: Explorer, text: string): Explorer {
  return explorer.kind === "open" ? { ...explorer, field: text } : explorer;
}

/** `explorer` with the keys going to `focus`, its listing or its field. */
export function focusExplorer(explorer: Explorer, focus: ExplorerFocus): Explorer {
  return explorer.kind === "open" ? { ...explorer, focus } : explorer;
}

/** `explorer` showing `note` at `place`, under the listing or in the field's hint; none clears it. */
export function noteExplorer(explorer: Explorer, place: NotePlace, note: string | null): Explorer {
  if (explorer.kind === "closed") {
    return explorer;
  }
  return place === "list" ? { ...explorer, note } : { ...explorer, fieldNote: note };
}

/** `explorer` awaiting request number `request`, the listing of `parent` to complete from. */
export function askCompletion(explorer: Explorer, parent: string, request: number): Explorer {
  if (explorer.kind === "closed") {
    return explorer;
  }
  return { ...explorer, completing: { kind: "awaited", request, parent, listing: null } };
}

/**
 * `explorer` once request number `request`, the listing to complete from, is accepted: the path
 * typed completed from the listing come for it, if any; nothing if another's awaited since.
 */
export function acceptCompletion(explorer: Explorer, request: number): Explorer {
  if (explorer.kind === "closed" || !isAwaitedCompletion(explorer, request)) {
    return explorer;
  }
  const { parent, listing } = explorer.completing;
  const settled: OpenExplorer = { ...explorer, completing: { kind: "idle" } };
  return listing === null ? settled : completeField(settled, listing, parent);
}

/**
 * `explorer` showing `why` request number `request`, the listing to complete from, was refused,
 * in the field's hint, with no candidates, and nothing to complete from unless another's awaited.
 */
export function refuseCompletion(explorer: Explorer, request: number, why: string): Explorer {
  if (explorer.kind === "closed") {
    return explorer;
  }
  const refused = { ...explorer, fieldNote: why, candidates: [] };
  return isAwaitedCompletion(explorer, request)
    ? { ...refused, completing: { kind: "idle" } }
    : refused;
}

/** Whether `explorer` awaits request number `request`, a listing to complete from. */
function isAwaitedCompletion(
  explorer: OpenExplorer,
  request: number,
): explorer is OpenExplorer & { readonly completing: { readonly kind: "awaited" } } {
  return explorer.completing.kind === "awaited" && explorer.completing.request === request;
}

/**
 * `explorer` with the path typed completed from the directories `listing` shows, as those of the
 * directory typed as `parent`, unless it's been typed on into another directory since; with the
 * candidates when there are several, and none otherwise.
 */
export function completeField(
  explorer: Explorer,
  listing: DirectoryListing,
  parent: string,
): Explorer {
  if (explorer.kind === "closed") {
    return explorer;
  }
  const typed = explorer.field;
  const names = filterShownEntries(listing.entries, explorer.hidden).map((entry) => entry.name);
  const completion = findCompletionParent(typed) === parent ? completePath(typed, names) : null;
  return completion === null
    ? { ...explorer, candidates: [] }
    : { ...explorer, field: completion.text, candidates: completion.candidates };
}
