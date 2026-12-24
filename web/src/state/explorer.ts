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
import { changeOpen } from "./open";

export type ListingAsked =
  | { readonly kind: "shown" }
  | {
      readonly kind: "awaited";
      readonly asked: string | null;
      readonly held: DirectoryListing | null;
    };

export type Completing =
  | { readonly kind: "idle" }
  | {
      readonly kind: "awaited";
      readonly request: number;
      readonly parent: string;
      readonly listing: DirectoryListing | null;
    };

export type ExplorerFocus = "list" | "field";

export type NotePlace = "list" | "field";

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

export type OpenExplorer = Extract<Explorer, { kind: "open" }>;

export const EXPLORER_CLOSED: Explorer = { kind: "closed" };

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

export function listShownEntries(explorer: Explorer): readonly DirectoryEntry[] {
  if (explorer.kind === "closed" || explorer.listing === null) {
    return [];
  }
  return filterShownEntries(explorer.listing.entries, explorer.hidden);
}

function listShownPaths(explorer: OpenExplorer): string[] {
  const listing = explorer.listing;
  if (listing === null) {
    return [];
  }
  return listShownEntries(explorer).map((entry) => joinEntryPath(listing, entry));
}

export interface ShownEntry {
  readonly listing: DirectoryListing;
  readonly entry: DirectoryEntry;
}

export function findEntryAt(explorer: Explorer, index: number | null): ShownEntry | null {
  if (explorer.kind === "closed" || explorer.listing === null || index === null) {
    return null;
  }
  const entry = filterShownEntries(explorer.listing.entries, explorer.hidden)[index];
  return entry === undefined ? null : { listing: explorer.listing, entry };
}

export function findHighlightedEntry(explorer: Explorer): ShownEntry | null {
  return findEntryAt(explorer, explorer.kind === "open" ? explorer.highlighted : null);
}

export function askListing(explorer: Explorer, path: string | null): Explorer {
  return changeOpen(explorer, (open) => ({
    ...open,
    asked: { kind: "awaited", asked: path, held: null },
    note: null,
  }));
}

export function receiveListing(explorer: Explorer, listing: DirectoryListing): Explorer {
  return changeOpen(explorer, (open) => {
    const asked = open.asked;
    const answered = asked.kind === "awaited" && isAnswer(asked.asked, listing);
    const held = holdToComplete(open, listing, answered);
    if (answered) {
      return showListing(held, listing);
    }
    if (asked.kind === "shown" || held !== open) {
      return held;
    }
    return { ...held, asked: { ...asked, held: listing } };
  });
}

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

export function acceptListing(explorer: Explorer): Explorer {
  return changeOpen(explorer, (open) => {
    if (open.asked.kind === "shown") {
      return open;
    }
    const held = open.asked.held;
    return held === null ? { ...open, asked: { kind: "shown" } } : showListing(open, held);
  });
}

export function refuseListing(explorer: Explorer, why: string): Explorer {
  return changeOpen(explorer, (open) => ({ ...open, asked: { kind: "shown" }, note: why }));
}

function showListing(explorer: OpenExplorer, listing: DirectoryListing): OpenExplorer {
  const shown: OpenExplorer = { ...explorer, listing, asked: { kind: "shown" } };
  return { ...shown, highlighted: listShownEntries(shown).length > 0 ? 0 : null };
}

export function moveExplorer(explorer: Explorer, by: number): Explorer {
  return changeOpen(explorer, (open) =>
    open.highlighted === null ? open : highlightExplorer(open, open.highlighted + by),
  );
}

export function highlightExplorer(explorer: Explorer, index: number): Explorer {
  return changeOpen(explorer, (open) => {
    const rows = listShownEntries(open).length;
    return rows === 0
      ? open
      : { ...open, highlighted: Math.max(0, Math.min(index, rows - 1)), focus: "list" };
  });
}

export function toggleHidden(explorer: Explorer): Explorer {
  return changeOpen(explorer, (open) => {
    const hidden: Hidden = open.hidden === "shown" ? "hidden" : "shown";
    const toggled = { ...open, hidden };
    return { ...toggled, highlighted: keepHighlight(open, toggled) };
  });
}

function keepHighlight(before: OpenExplorer, after: OpenExplorer): number | null {
  const paths = listShownPaths(after);
  if (paths.length === 0) {
    return null;
  }
  const highlighted = before.highlighted;
  return highlighted === null ? 0 : keptHighlight(listShownPaths(before), highlighted, paths);
}

export function writeField(explorer: Explorer, text: string): Explorer {
  return changeOpen(explorer, (open) => ({ ...open, field: text }));
}

export function focusExplorer(explorer: Explorer, focus: ExplorerFocus): Explorer {
  return changeOpen(explorer, (open) => ({ ...open, focus }));
}

export function noteExplorer(explorer: Explorer, place: NotePlace, note: string | null): Explorer {
  return changeOpen(explorer, (open) =>
    place === "list" ? { ...open, note } : { ...open, fieldNote: note },
  );
}

export function askCompletion(explorer: Explorer, parent: string, request: number): Explorer {
  return changeOpen(explorer, (open) => ({
    ...open,
    completing: { kind: "awaited", request, parent, listing: null },
  }));
}

export function acceptCompletion(explorer: Explorer, request: number): Explorer {
  return changeOpen(explorer, (open) => {
    if (!isAwaitedCompletion(open, request)) {
      return open;
    }
    const { parent, listing } = open.completing;
    const settled: OpenExplorer = { ...open, completing: { kind: "idle" } };
    return listing === null ? settled : completeField(settled, listing, parent);
  });
}

export function refuseCompletion(explorer: Explorer, request: number, why: string): Explorer {
  return changeOpen(explorer, (open) => {
    const refused = { ...open, fieldNote: why, candidates: [] };
    return isAwaitedCompletion(open, request)
      ? { ...refused, completing: { kind: "idle" } }
      : refused;
  });
}

function isAwaitedCompletion(
  explorer: OpenExplorer,
  request: number,
): explorer is OpenExplorer & { readonly completing: { readonly kind: "awaited" } } {
  return explorer.completing.kind === "awaited" && explorer.completing.request === request;
}

export function completeField(
  explorer: Explorer,
  listing: DirectoryListing,
  parent: string,
): Explorer {
  return changeOpen(explorer, (open) => {
    const typed = open.field;
    const names = filterShownEntries(listing.entries, open.hidden).map((entry) => entry.name);
    const completion = findCompletionParent(typed) === parent ? completePath(typed, names) : null;
    return completion === null
      ? { ...open, candidates: [] }
      : { ...open, field: completion.text, candidates: completion.candidates };
  });
}
