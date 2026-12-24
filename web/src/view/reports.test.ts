import { confirmDeleteReport, noticeConfirm } from "./confirm";
import { keepReportHighlight, reportMarkdown, reportRow, reportTitle } from "./reports";

const WHEN = "2026-10-25T12:00:00Z";
const TIMINGS = { id: 1, title: "Timings", author: "experimenter", time: WHEN };
const SHOWN = { ...TIMINGS, type: "report_shown" as const, body: "It took 3s." };

test("a report row has its title, author and date", () => {
  expect(reportRow(TIMINGS)).toBe("Timings · experimenter · 2026-10-25");
});

test("a report shown is titled by its id, author and date and reads as markdown", () => {
  expect(reportTitle(SHOWN)).toBe("Report 1 · experimenter · 2026-10-25");
  expect(reportMarkdown(SHOWN)).toBe("# Timings\n\nIt took 3s.");
});

test("deleting asks naming the report, cancelling first", () => {
  const confirm = confirmDeleteReport(TIMINGS);

  expect(noticeConfirm(confirm)).toEqual({
    title: "Delete report",
    message: "Delete the report 'Timings'? This can't be undone. (y delete · n/esc cancel)",
    choices: ["cancel", "delete"],
    primary: "delete",
  });
  expect(confirm.command).toEqual({ type: "delete_report", id: 1 });
});

test.each<[string, number[], number | null, number[], number | null]>([
  ["the first report, when none was highlighted", [], null, [2, 1], 0],
  ["nowhere, when none is listed", [2, 1], 0, [], null],
  ["its report, where it moved", [2, 1], 1, [3, 2, 1], 2],
  ["the one after its report, deleted", [3, 2, 1], 1, [3, 1], 1],
  ["the one before its report, deleted last", [2, 1], 1, [2], 0],
  ["the row it was on, past those shown", [2], 1, [3, 2], 1],
])("the highlight goes onto %s", (_, shown, highlighted, ids, kept) => {
  expect(keepReportHighlight(shown, highlighted, ids)).toBe(kept);
});
