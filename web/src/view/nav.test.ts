/** The nav's avatars and batch rows: initials, hues, counts and progress bars. */

import type { BatchSummary, RepoProgress } from "../protocol";
import { countBatch, findHue, findInitials, HUES, listBatchParts } from "./nav";

/** A batch over repositories in `states`. */
function makeBatch(states: readonly RepoProgress["state"][]): BatchSummary {
  return {
    name: "sweep",
    spec: { name: "sweep" },
    state: "running",
    repos: states.map((state, index) => ({
      repo: `r${index}`,
      stage: 0,
      state,
      phase: 0,
      reason: "",
      workspace_id: null,
    })),
  };
}

test.each([
  ["billing-worker", "BW"],
  ["web app tools", "WA"],
  ["orbit", "OR"],
  ["x", "X"],
  ["--", ""],
])("the initials of %s are %s", (label, initials) => {
  expect(findInitials(label)).toBe(initials);
});

test("a label's hue is a role hue, the same each time", () => {
  const hues = ["orbit", "notes", "billing-worker", ""].map(findHue);

  expect(hues.every((hue) => hue >= 1 && hue <= HUES)).toBe(true);
  expect(findHue("orbit")).toBe(hues[0]);
});

test("a batch counts its repositories done of all", () => {
  expect(countBatch(makeBatch(["done", "done", "done", ...Array(7).fill("queued")]))).toBe("3/10");
});

test("a batch's bar has a part per tone its repositories show, queued ones left as the track", () => {
  const batch = makeBatch([
    "done",
    "running",
    "cloning",
    "stuck",
    "waiting",
    "failed",
    "queued",
    "queued",
  ]);

  expect(listBatchParts(batch)).toEqual([
    { tone: "ok", share: 12.5 },
    { tone: "running", share: 25 },
    { tone: "warn", share: 25 },
    { tone: "error", share: 12.5 },
  ]);
});

test("a batch without repositories has an empty bar", () => {
  expect(listBatchParts(makeBatch([]))).toEqual([]);
  expect(countBatch(makeBatch([]))).toBe("0/0");
});
