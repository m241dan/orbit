/**
 * The workspace's reports as the user browses them, as `orbit.tui.view.reports.ReportShelf`
 * follows them: the list, a report shown beside it, and the confirmation asked before deleting one.
 */

import type { ReportShown, ReportSummary } from "../protocol";
import { keepReportHighlight } from "../view/reports";

/**
 * What the list shows over it: nothing, the confirmation asking whether to delete `report`, or
 * `report` in full, with the `note` copying it left, if any.
 */
export type ReportsBox =
  | { readonly kind: "list" }
  | { readonly kind: "deleting"; readonly report: ReportSummary }
  | { readonly kind: "showing"; readonly report: ReportShown; readonly note: string | null };

/**
 * The reports: closed, or open on those `reports` listed, newest first, the row `highlighted`,
 * if any, with what shows over the list, its `box`.
 */
export type Reports =
  | { readonly kind: "closed" }
  | {
      readonly kind: "open";
      readonly reports: readonly ReportSummary[];
      readonly highlighted: number | null;
      readonly box: ReportsBox;
    };

/** The reports while they're open. */
export type OpenReports = Extract<Reports, { kind: "open" }>;

/** The reports closed. */
export const REPORTS_CLOSED: Reports = { kind: "closed" };

const LIST: ReportsBox = { kind: "list" };

/** `reports` open, empty until they're listed; as they are if they're open already. */
export function openReports(reports: Reports): Reports {
  return reports.kind === "open"
    ? reports
    : { kind: "open", reports: [], highlighted: null, box: LIST };
}

/** `reports` with `box` shown over the list, if it's open. */
function showBox(reports: Reports, box: ReportsBox): Reports {
  return reports.kind === "open" ? { ...reports, box } : reports;
}

/**
 * `reports` listing `listed` in place of those listed, if they're open, the highlight kept as
 * `keepReportHighlight` says.
 */
export function listReports(reports: Reports, listed: readonly ReportSummary[]): Reports {
  if (reports.kind === "closed") {
    return reports;
  }
  const shown = reports.reports.map((report) => report.id);
  const ids = listed.map((report) => report.id);
  const highlighted = keepReportHighlight(shown, reports.highlighted, ids);
  return { ...reports, reports: listed, highlighted };
}

/** `reports` without the report `id`, deleted, if they're open. */
export function dropReport(reports: Reports, id: number): Reports {
  if (reports.kind === "closed") {
    return reports;
  }
  return listReports(
    reports,
    reports.reports.filter((report) => report.id !== id),
  );
}

/**
 * `reports` showing `report` beside the list, in place of any report shown, its row highlighted
 * if it's listed, if they're open and not asking whether to delete one.
 */
export function showReport(reports: Reports, report: ReportShown): Reports {
  if (reports.kind === "closed" || reports.box.kind === "deleting") {
    return reports;
  }
  const row = reports.reports.findIndex((listed) => listed.id === report.id);
  const highlighted = row === -1 ? reports.highlighted : row;
  return { ...reports, highlighted, box: { kind: "showing", report, note: null } };
}

/** `reports` with the highlight moved `by` rows, kept within the list. */
export function moveReports(reports: Reports, by: number): Reports {
  if (reports.kind === "closed" || reports.highlighted === null) {
    return reports;
  }
  return highlightReports(reports, reports.highlighted + by);
}

/** `reports` with row `index` highlighted, kept within the list, if any is listed. */
export function highlightReports(reports: Reports, index: number): Reports {
  if (reports.kind === "closed" || reports.reports.length === 0) {
    return reports;
  }
  const highlighted = Math.max(0, Math.min(index, reports.reports.length - 1));
  return { ...reports, highlighted };
}

/** The report highlighted in `reports`, if they're open with one highlighted. */
export function findHighlightedReport(reports: Reports): ReportSummary | null {
  if (reports.kind === "closed" || reports.highlighted === null) {
    return null;
  }
  return reports.reports[reports.highlighted] ?? null;
}

/** `reports` asking whether to delete the report highlighted, if one is. */
export function askDeleteReport(reports: Reports): Reports {
  const report = findHighlightedReport(reports);
  return report === null ? reports : showBox(reports, { kind: "deleting", report });
}

/** `reports` with the list shown again, its confirmation answered or its report closed. */
export function showReportsList(reports: Reports): Reports {
  return showBox(reports, LIST);
}

/** `reports` once the user goes back: to the list from over it, else closed. */
export function stepBackReports(reports: Reports): Reports {
  if (reports.kind === "closed" || reports.box.kind === "list") {
    return REPORTS_CLOSED;
  }
  return showReportsList(reports);
}

/** `reports` with the report shown saying `note`, if one is shown. */
export function noteReport(reports: Reports, note: string): Reports {
  if (reports.kind === "closed" || reports.box.kind !== "showing") {
    return reports;
  }
  return showBox(reports, { ...reports.box, note });
}
