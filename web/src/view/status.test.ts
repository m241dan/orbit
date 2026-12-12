/** How each task's and step's status looks as an icon, and the word naming it. */

import { findStatusLook, type ShownStatus, type StatusShown } from "./status";

test.each<[ShownStatus, StatusShown]>([
  ["completed", { look: "done", word: "done" }],
  ["passed", { look: "done", word: "done" }],
  ["error", { look: "failed", word: "failed" }],
  ["failed", { look: "failed", word: "failed" }],
  ["gave_up", { look: "failed", word: "gave up" }],
  ["pending", { look: "pending", word: "pending" }],
  ["running", { look: "running", word: "running" }],
  ["verifying", { look: "running", word: "verifying" }],
  ["cancelled", { look: "stopped", word: "stopped" }],
  ["skipped", { look: "skipped", word: "skipped" }],
  ["reused", { look: "done", word: "reused" }],
  ["unverified", { look: "failed", word: "unverified" }],
  ["draft", { look: "draft", word: "draft" }],
])("a status of %s looks as %o", (status, shown) => {
  expect(findStatusLook(status)).toEqual(shown);
});
