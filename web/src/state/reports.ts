import type { ReportShown, ReportSummary } from "../protocol";
import { keepReportHighlight } from "../view/reports";

export type ReportsBox =
  | { readonly kind: "list" }
  | { readonly kind: "deleting"; readonly report: ReportSummary }
  | { readonly kind: "showing"; readonly report: ReportShown; readonly note: string | null };

export type Reports =
  | { readonly kind: "closed" }
  | {
      readonly kind: "open";
      readonly reports: readonly ReportSummary[];
      readonly highlighted: number | null;
      readonly box: ReportsBox;
    };

export type OpenReports = Extract<Reports, { kind: "open" }>;

export const REPORTS_CLOSED: Reports = { kind: "closed" };

const LIST: ReportsBox = { kind: "list" };

export function openReports(reports: Reports): Reports {
  return reports.kind === "open"
    ? reports
    : { kind: "open", reports: [], highlighted: null, box: LIST };
}

function showBox(reports: Reports, box: ReportsBox): Reports {
  return reports.kind === "open" ? { ...reports, box } : reports;
}

export function listReports(reports: Reports, listed: readonly ReportSummary[]): Reports {
  if (reports.kind === "closed") {
    return reports;
  }
  const shown = reports.reports.map((report) => report.id);
  const ids = listed.map((report) => report.id);
  const highlighted = keepReportHighlight(shown, reports.highlighted, ids);
  return { ...reports, reports: listed, highlighted };
}

export function dropReport(reports: Reports, id: number): Reports {
  if (reports.kind === "closed") {
    return reports;
  }
  return listReports(
    reports,
    reports.reports.filter((report) => report.id !== id),
  );
}

export function showReport(reports: Reports, report: ReportShown): Reports {
  if (reports.kind === "closed" || reports.box.kind === "deleting") {
    return reports;
  }
  const row = reports.reports.findIndex((listed) => listed.id === report.id);
  const highlighted = row === -1 ? reports.highlighted : row;
  return { ...reports, highlighted, box: { kind: "showing", report, note: null } };
}

export function moveReports(reports: Reports, by: number): Reports {
  if (reports.kind === "closed" || reports.highlighted === null) {
    return reports;
  }
  return highlightReports(reports, reports.highlighted + by);
}

export function highlightReports(reports: Reports, index: number): Reports {
  if (reports.kind === "closed" || reports.reports.length === 0) {
    return reports;
  }
  const highlighted = Math.max(0, Math.min(index, reports.reports.length - 1));
  return { ...reports, highlighted };
}

export function findHighlightedReport(reports: Reports): ReportSummary | null {
  if (reports.kind === "closed" || reports.highlighted === null) {
    return null;
  }
  return reports.reports[reports.highlighted] ?? null;
}

export function askDeleteReport(reports: Reports): Reports {
  const report = findHighlightedReport(reports);
  return report === null ? reports : showBox(reports, { kind: "deleting", report });
}

export function showReportsList(reports: Reports): Reports {
  return showBox(reports, LIST);
}

export function stepBackReports(reports: Reports): Reports {
  if (reports.kind === "closed" || reports.box.kind === "list") {
    return REPORTS_CLOSED;
  }
  return showReportsList(reports);
}

export function noteReport(reports: Reports, note: string): Reports {
  if (reports.kind === "closed" || reports.box.kind !== "showing") {
    return reports;
  }
  return showBox(reports, { ...reports.box, note });
}
