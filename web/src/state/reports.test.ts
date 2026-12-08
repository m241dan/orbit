/** The reports the user browses: listed, moved through, shown, asked about, deleted and closed. */

import type { ReportShown, ReportSummary } from "../protocol";
import {
  askDeleteReport,
  dropReport,
  findHighlightedReport,
  highlightReports,
  listReports,
  moveReports,
  noteReport,
  type OpenReports,
  openReports,
  REPORTS_CLOSED,
  type Reports,
  showReport,
  showReportsList,
  stepBackReports,
} from "./reports";

const WHEN = "2026-10-25T12:00:00Z";
const TIMINGS: ReportSummary = { id: 1, title: "Timings", author: "experimenter", time: WHEN };
const MEMORY: ReportSummary = { id: 2, title: "Memory", author: "planner", time: WHEN };
const SHOWN: ReportShown = { ...TIMINGS, type: "report_shown", body: "It took 3s." };

const OPENED = openReports(REPORTS_CLOSED);
const LISTED = listReports(OPENED, [MEMORY, TIMINGS]) as OpenReports;

test("opening opens the list empty, highlighting nothing, and opening it again keeps it", () => {
  expect(OPENED).toEqual({ kind: "open", reports: [], highlighted: null, box: { kind: "list" } });
  expect(openReports(LISTED)).toBe(LISTED);
});

test("the reports listed fill the list newest first, highlighting the first", () => {
  expect(LISTED.reports).toEqual([MEMORY, TIMINGS]);
  expect(findHighlightedReport(LISTED)).toEqual(MEMORY);
});

test.each<[string, (reports: Reports) => Reports]>([
  ["listing", (reports) => listReports(reports, [TIMINGS])],
  ["dropping", (reports) => dropReport(reports, 1)],
  ["showing", (reports) => showReport(reports, SHOWN)],
  ["moving", (reports) => moveReports(reports, 1)],
  ["highlighting", (reports) => highlightReports(reports, 1)],
  ["asking to delete", askDeleteReport],
  ["showing the list", showReportsList],
  ["noting", (reports) => noteReport(reports, "Copied")],
])("%s while closed keeps them closed", (_, change) => {
  expect(change(REPORTS_CLOSED)).toBe(REPORTS_CLOSED);
});

test("moving keeps the highlight within the list", () => {
  expect(moveReports(LISTED, 1)).toMatchObject({ highlighted: 1 });
  expect(moveReports(LISTED, -1)).toMatchObject({ highlighted: 0 });
  expect(moveReports(moveReports(LISTED, 1), 1)).toMatchObject({ highlighted: 1 });
});

test("an empty list highlights nothing, however it's moved or clicked", () => {
  expect(moveReports(OPENED, 1)).toBe(OPENED);
  expect(highlightReports(OPENED, 0)).toBe(OPENED);
  expect(findHighlightedReport(OPENED)).toBeNull();
  expect(askDeleteReport(OPENED)).toBe(OPENED);
});

test("a report shows beside the list, its row highlighted", () => {
  expect(showReport(LISTED, SHOWN)).toMatchObject({
    highlighted: 1,
    box: { kind: "showing", report: SHOWN, note: null },
  });
});

test("another report arriving while one shows takes its place, its note cleared", () => {
  const noted = noteReport(showReport(LISTED, SHOWN), "Copied 3 lines");
  const memory: ReportShown = { ...MEMORY, type: "report_shown", body: "It used 2GB." };
  expect(showReport(noted, memory)).toMatchObject({
    highlighted: 0,
    box: { kind: "showing", report: memory, note: null },
  });
});

test("a report not listed shows, keeping the highlight", () => {
  expect(showReport(LISTED, { ...SHOWN, id: 9 })).toMatchObject({
    highlighted: 0,
    box: { kind: "showing" },
  });
});

test("a report arriving while deleting is asked about is ignored", () => {
  const asking = askDeleteReport(LISTED);
  expect(showReport(asking, SHOWN)).toBe(asking);
});

test("a report shown says its note, which nothing else does", () => {
  expect(noteReport(showReport(LISTED, SHOWN), "Copied 3 lines")).toMatchObject({
    box: { note: "Copied 3 lines" },
  });
  expect(noteReport(LISTED, "Copied 3 lines")).toBe(LISTED);
});

test("deleting asks about the report highlighted, and answering shows the list again", () => {
  const asking = askDeleteReport(LISTED);
  expect(asking).toMatchObject({ box: { kind: "deleting", report: MEMORY } });
  expect(showReportsList(asking)).toEqual(LISTED);
});

test("a report deleted leaves the list, the highlight going to the one after it", () => {
  expect(dropReport(LISTED, 2)).toMatchObject({ reports: [TIMINGS], highlighted: 0 });
});

test("going back closes the report or the confirmation, then the list", () => {
  expect(stepBackReports(showReport(LISTED, SHOWN))).toEqual({ ...LISTED, highlighted: 1 });
  expect(stepBackReports(askDeleteReport(LISTED))).toEqual(LISTED);
  expect(stepBackReports(LISTED)).toBe(REPORTS_CLOSED);
  expect(stepBackReports(REPORTS_CLOSED)).toBe(REPORTS_CLOSED);
});

test("a highlight past the list finds no report", () => {
  expect(findHighlightedReport({ ...LISTED, highlighted: 5 })).toBeNull();
});
