/** What covers the page, the keys and the run actions under it giving way. */

import { confirmReset } from "../view/confirm";
import { type AppState, type Cover, findCover, INITIAL_STATE, isCovered } from "./app";
import { haltStorage } from "./halt";
import { openReports, REPORTS_CLOSED } from "./reports";
import { openTaskEditor } from "./taskEditor";

const LIVE: AppState = { ...INITIAL_STATE, link: { kind: "connected", url: "wss://cp/" } };

test.each<[string, AppState, Cover]>([
  ["off the live page", { ...LIVE, page: "disconnected" }, "link"],
  ["while asking whether to keep trying", { ...LIVE, asking: "lost" }, "link"],
  [
    "while a link that ended says so",
    { ...LIVE, link: { kind: "ended", url: "x", reason: "" } },
    "link",
  ],
  ["while a confirmation shows", { ...LIVE, confirm: confirmReset("planner") }, "confirm"],
  ["while the why modal shows", { ...LIVE, why: { id: "1", task: { prompt: "go" } } }, "why"],
  [
    "while the task editor is open",
    { ...LIVE, editor: openTaskEditor(1, null, null, null) },
    "editor",
  ],
  ["while the reports are open", { ...LIVE, reports: openReports(REPORTS_CLOSED) }, "reports"],
  [
    "while the shortcut sheet shows",
    { ...LIVE, shortcuts: { kind: "open", filter: "" } },
    "shortcuts",
  ],
])("the page is covered %s", (_, state, cover) => {
  expect(findCover(state)).toBe(cover);
  expect(isCovered(state)).toBe(true);
});

test("nothing covers the live page with no modal, editor or confirmation", () => {
  expect(findCover(LIVE)).toBeNull();
  expect(isCovered(LIVE)).toBe(false);
});

test.each<[string, AppState, Cover]>([
  [
    "the link over a confirmation",
    { ...LIVE, page: "disconnected", confirm: confirmReset("planner") },
    "link",
  ],
  [
    "a confirmation over the why modal",
    { ...LIVE, confirm: confirmReset("planner"), why: { id: "1", task: { prompt: "go" } } },
    "confirm",
  ],
  [
    "the why modal over the editor",
    {
      ...LIVE,
      why: { id: "1", task: { prompt: "go" } },
      editor: openTaskEditor(1, null, null, null),
    },
    "why",
  ],
  [
    "the storage halt's modal over the shortcut sheet",
    { ...LIVE, halt: haltStorage("Disk full."), shortcuts: { kind: "open", filter: "" } },
    "halt",
  ],
])("%s wins", (_, state, cover) => {
  expect(findCover(state)).toBe(cover);
});
