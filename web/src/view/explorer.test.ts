/** What the explorer's rows say, which show, and the paths listing or adding one sends. */

import type { DirectoryEntry, DirectoryListing } from "../protocol";
import {
  filterShownEntries,
  isAnswer,
  joinEntryPath,
  labelEntry,
  labelHidden,
  noteLeftOut,
  readHeading,
  resolveAddedPath,
} from "./explorer";

const PLAIN: DirectoryEntry = { name: "docs", is_repository: false, hidden: false };
const HIDDEN: DirectoryEntry = { name: ".cache", is_repository: false, hidden: true };

const LISTING: DirectoryListing = {
  type: "directory_listing",
  path: "/srv/projects",
  entries: [PLAIN, HIDDEN],
  total: 2,
};

test("a row says its name, marked as a repository, served and a symlink's target", () => {
  expect(labelEntry(PLAIN)).toBe("docs");
  expect(
    labelEntry({
      name: "orbit",
      is_repository: true,
      hidden: false,
      workspace: "w1",
      target: "../o",
    }),
  ).toBe("⎇ orbit (served) → ../o");
});

test("hidden directories show only while they're shown", () => {
  expect(filterShownEntries([PLAIN, HIDDEN], "hidden")).toEqual([PLAIN]);
  expect(filterShownEntries([PLAIN, HIDDEN], "shown")).toEqual([PLAIN, HIDDEN]);
  expect(labelHidden("hidden")).toBe("Show hidden");
  expect(labelHidden("shown")).toBe("Hide hidden");
});

test("adding a symlink adds its target, from the listing's path when relative", () => {
  expect(joinEntryPath(LISTING, PLAIN)).toBe("/srv/projects/docs");
  expect(resolveAddedPath(LISTING, PLAIN)).toBe("/srv/projects/docs");
  expect(resolveAddedPath(LISTING, { ...PLAIN, target: "../repos/./docs" })).toBe(
    "/srv/repos/docs",
  );
  expect(resolveAddedPath(LISTING, { ...PLAIN, target: "/data/docs" })).toBe("/data/docs");
});

test("a truncated listing says how many more there are", () => {
  expect(noteLeftOut(LISTING)).toBeNull();
  expect(noteLeftOut({ ...LISTING, truncated: true, total: 2010 })).toBe(
    "… 2008 more not shown: type the path in the field",
  );
});

test("the heading is the path listed, empty before a listing", () => {
  expect(readHeading(null)).toBe("");
  expect(readHeading(LISTING)).toBe("/srv/projects");
});

test("a listing answers the one asked for by its path, and any answers the starting one", () => {
  expect(isAnswer(null, LISTING)).toBe(true);
  expect(isAnswer("/srv/projects", LISTING)).toBe(true);
  expect(isAnswer("/srv/other", LISTING)).toBe(false);
});
