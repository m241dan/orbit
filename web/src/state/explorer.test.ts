/** The explorer's state: the listing shown and awaited, the highlight, hidden directories, notes. */

import type { DirectoryListing } from "../protocol";
import {
  acceptCompletion,
  acceptListing,
  askCompletion,
  askListing,
  completeField,
  EXPLORER_CLOSED,
  EXPLORER_OPENED,
  type Explorer,
  findEntryAt,
  findHighlightedEntry,
  focusExplorer,
  highlightExplorer,
  listShownEntries,
  moveExplorer,
  noteExplorer,
  receiveListing,
  refuseCompletion,
  refuseListing,
  toggleHidden,
  writeField,
} from "./explorer";

const HOME: DirectoryListing = {
  type: "directory_listing",
  path: "/home/me",
  parent: "/home",
  entries: [
    { name: ".config", is_repository: false, hidden: true },
    { name: "src", is_repository: false, hidden: false },
    { name: "notes", is_repository: false, hidden: false },
  ],
  total: 3,
};

const EMPTY: DirectoryListing = { ...HOME, path: "/home/me/empty", entries: [], total: 0 };

/** The explorer opened and showing `listing`. */
function showing(listing: DirectoryListing = HOME): Explorer {
  return acceptListing(receiveListing(EXPLORER_OPENED, listing));
}

test("the first listing to come answers the starting one, its first directory highlighted", () => {
  const explorer = receiveListing(EXPLORER_OPENED, HOME);

  expect(explorer).toMatchObject({ listing: HOME, asked: { kind: "shown" }, highlighted: 0 });
  expect(listShownEntries(explorer).map((entry) => entry.name)).toEqual(["src", "notes"]);
  expect(findHighlightedEntry(explorer)?.entry.name).toBe("src");
});

test("a listing of no directories highlights none", () => {
  expect(showing(EMPTY)).toMatchObject({ highlighted: null });
  expect(findHighlightedEntry(showing(EMPTY))).toBeNull();
});

test("a listing for another path is held until the one asked for is accepted", () => {
  const asked = askListing(showing(), "/home/me/link");
  const held = receiveListing(asked, EMPTY);

  expect(held).toMatchObject({ listing: HOME });
  expect(acceptListing(held)).toMatchObject({ listing: EMPTY, asked: { kind: "shown" } });
});

test("a listing accepted before it comes leaves the one shown", () => {
  const accepted = acceptListing(askListing(showing(), "/home/me/src"));

  expect(accepted).toMatchObject({ listing: HOME, asked: { kind: "shown" } });
});

test("a listing come with none awaited is left out, and accepting then changes nothing", () => {
  const shown = showing();

  expect(receiveListing(shown, EMPTY)).toBe(shown);
  expect(acceptListing(shown)).toBe(shown);
});

test("asking for a listing clears the note, and a refusal keeps the listing shown", () => {
  const refused = refuseListing(askListing(showing(), "/root"), "Permission denied: /root");

  expect(refused).toMatchObject({ listing: HOME, note: "Permission denied: /root" });
  expect(askListing(refused, "/home")).toMatchObject({ note: null });
});

test("the highlight moves within the rows, and highlighting a row sends the keys to the listing", () => {
  const typing = focusExplorer(showing(), "field");

  expect(moveExplorer(typing, 5)).toMatchObject({ highlighted: 1, focus: "list" });
  expect(highlightExplorer(typing, -3)).toMatchObject({ highlighted: 0 });
  expect(moveExplorer(showing(EMPTY), 1)).toEqual(showing(EMPTY));
  expect(highlightExplorer(showing(EMPTY), 1)).toEqual(showing(EMPTY));
});

test("showing hidden directories keeps the highlight on its directory", () => {
  const onNotes = highlightExplorer(showing(), 1);
  const shown = toggleHidden(onNotes);

  expect(shown).toMatchObject({ hidden: "shown", highlighted: 2 });
  expect(toggleHidden(shown)).toMatchObject({ hidden: "hidden", highlighted: 1 });
});

test("hiding the highlighted directory keeps the highlight where it was", () => {
  const onConfig = highlightExplorer(toggleHidden(showing()), 0);

  expect(toggleHidden(onConfig)).toMatchObject({ highlighted: 0 });
});

test("showing hidden directories where only hidden ones are highlights the first", () => {
  const onlyHidden = { ...HOME, entries: [{ name: ".git", is_repository: false, hidden: true }] };

  expect(toggleHidden(showing(onlyHidden))).toMatchObject({ highlighted: 0 });
  expect(toggleHidden(toggleHidden(showing(onlyHidden)))).toMatchObject({ highlighted: null });
});

test("showing hidden directories before a listing highlights none", () => {
  expect(toggleHidden(EXPLORER_OPENED)).toMatchObject({ hidden: "shown", highlighted: null });
});

test("the field takes what's typed, and notes show under the listing or in the field's hint", () => {
  const typed = writeField(showing(), "/srv");

  expect(typed).toMatchObject({ field: "/srv" });
  expect(noteExplorer(typed, "list", "No.")).toMatchObject({ note: "No.", fieldNote: null });
  expect(noteExplorer(typed, "field", "No.")).toMatchObject({ note: null, fieldNote: "No." });
});

test("the entry at a row is none past the rows, for no row, before a listing, or closed", () => {
  expect(findEntryAt(showing(), 1)?.entry.name).toBe("notes");
  expect(findEntryAt(showing(), 2)).toBeNull();
  expect(findEntryAt(showing(), null)).toBeNull();
  expect(findEntryAt(EXPLORER_OPENED, 0)).toBeNull();
  expect(findEntryAt(EXPLORER_CLOSED, 0)).toBeNull();
});

test("the closed explorer is left as it is", () => {
  const closed = EXPLORER_CLOSED;

  expect(listShownEntries(closed)).toEqual([]);
  expect(findHighlightedEntry(closed)).toBeNull();
  expect(askListing(closed, "/")).toBe(closed);
  expect(receiveListing(closed, HOME)).toBe(closed);
  expect(acceptListing(closed)).toBe(closed);
  expect(refuseListing(closed, "No.")).toBe(closed);
  expect(moveExplorer(closed, 1)).toBe(closed);
  expect(highlightExplorer(closed, 1)).toBe(closed);
  expect(toggleHidden(closed)).toBe(closed);
  expect(writeField(closed, "x")).toBe(closed);
  expect(focusExplorer(closed, "field")).toBe(closed);
  expect(noteExplorer(closed, "list", "No.")).toBe(closed);
  expect(askCompletion(closed, "/", 1)).toBe(closed);
  expect(acceptCompletion(closed, 1)).toBe(closed);
  expect(refuseCompletion(closed, 1, "No.")).toBe(closed);
  expect(completeField(closed, HOME, "/home/me")).toBe(closed);
});

const SRV: DirectoryListing = {
  type: "directory_listing",
  path: "/srv",
  parent: "/",
  entries: [
    { name: "projects", is_repository: false, hidden: false },
    { name: "public", is_repository: false, hidden: false },
    { name: ".hidden", is_repository: false, hidden: true },
  ],
  total: 3,
};

test.each([
  ["/srv/pro", "/srv/projects/", []],
  ["/srv/p", "/srv/p", ["projects", "public"]],
  ["/srv/x", "/srv/x", []],
])("%s completes from the listing of /srv to %s, listing %j", (typed, field, candidates) => {
  const completed = completeField(writeField(showing(), typed), SRV, "/srv");

  expect(completed).toMatchObject({ field, candidates });
});

test("hidden directories complete only while they're shown", () => {
  const typed = writeField(showing(), "/srv/.hid");

  expect(completeField(typed, SRV, "/srv")).toMatchObject({ field: "/srv/.hid" });
  expect(completeField(toggleHidden(typed), SRV, "/srv")).toMatchObject({
    field: "/srv/.hidden/",
  });
});

test("a path typed on into another directory isn't completed, its candidates cleared", () => {
  const listed = completeField(writeField(showing(), "/srv/p"), SRV, "/srv");
  const typedOn = writeField(listed, "/srv/projects/a");

  expect(completeField(typedOn, SRV, "/srv")).toMatchObject({
    field: "/srv/projects/a",
    candidates: [],
  });
});

test("a listing asked for to complete from completes once accepted, the one shown kept", () => {
  const asked = askCompletion(writeField(showing(), "/srv/pro"), "/srv", 1);
  const come = receiveListing(asked, SRV);

  expect(come).toMatchObject({ listing: HOME, field: "/srv/pro" });
  expect(acceptCompletion(come, 1)).toMatchObject({
    listing: HOME,
    field: "/srv/projects/",
    completing: { kind: "idle" },
  });
});

test("a listing to complete from accepted before it comes completes nothing", () => {
  const asked = askCompletion(writeField(showing(), "/srv/pro"), "/srv", 1);

  expect(acceptCompletion(asked, 1)).toMatchObject({
    field: "/srv/pro",
    completing: { kind: "idle" },
  });
});

test("an earlier request to complete from, accepted, is left out", () => {
  const asked = askCompletion(
    askCompletion(writeField(showing(), "/srv/pro"), "/srv", 1),
    "/srv",
    2,
  );
  const come = receiveListing(asked, SRV);

  expect(acceptCompletion(come, 1)).toBe(come);
});

test("a listing to complete from refused says why in the field's hint", () => {
  const asked = askCompletion(writeField(showing(), "/root/x"), "/root", 1);
  const refused = refuseCompletion(asked, 1, "Permission denied: /root");

  expect(refused).toMatchObject({
    fieldNote: "Permission denied: /root",
    candidates: [],
    completing: { kind: "idle" },
  });
  expect(refuseCompletion(askCompletion(asked, "/root", 2), 1, "No.")).toMatchObject({
    fieldNote: "No.",
    completing: { kind: "awaited", request: 2 },
  });
});

test("while a listing is awaited, one for the path being completed is held to complete from", () => {
  const both = askCompletion(askListing(showing(), "/home/me/src"), "/srv", 1);
  const come = receiveListing(both, SRV);

  expect(come).toMatchObject({
    listing: HOME,
    asked: { kind: "awaited", held: null },
    completing: { listing: SRV },
  });
});

test("a listing answering the one awaited, for another path than the one completing, is only shown", () => {
  const both = askCompletion(askListing(showing(), "/srv/projects"), "/srv", 1);
  const projects = { ...SRV, path: "/srv/projects" };

  expect(receiveListing(both, projects)).toMatchObject({
    listing: projects,
    completing: { listing: null },
  });
});

test("a listing answering both the one awaited and the one completing is shown and held", () => {
  const both = askCompletion(askListing(showing(), "/srv"), "/srv", 1);

  expect(receiveListing(both, SRV)).toMatchObject({ listing: SRV, completing: { listing: SRV } });
});
