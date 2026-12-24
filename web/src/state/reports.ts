import type { ReportShown, ReportSummary } from "../protocol";
import { keepReportHighlight } from "../view/reports";
import { changeOpen } from "./open";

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
  return changeOpen(reports, (open) => ({ ...open, box }));
}

export function listReports(reports: Reports, listed: readonly ReportSummary[]): Reports {
  return changeOpen(reports, (open) => {
    const shown = open.reports.map((report) => report.id);
    const ids = listed.map((report) => report.id);
    const highlighted = keepReportHighlight(shown, open.highlighted, ids);
    return { ...open, reports: listed, highlighted };
  });
}

export function dropReport(reports: Reports, id: number): Reports {
  return changeOpen(reports, (open) =>
    listReports(
      open,
      open.reports.filter((report) => report.id !== id),
    ),
  );
}

export function showReport(reports: Reports, report: ReportShown): Reports {
  return changeOpen(reports, (open) => {
    if (open.box.kind === "deleting") {
      return open;
    }
    const row = open.reports.findIndex((listed) => listed.id === report.id);
    const highlighted = row === -1 ? open.highlighted : row;
    return { ...open, highlighted, box: { kind: "showing", report, note: null } };
  });
}

export function moveReports(reports: Reports, by: number): Reports {
  return changeOpen(reports, (open) =>
    open.highlighted === null ? open : highlightReports(open, open.highlighted + by),
  );
}

export function highlightReports(reports: Reports, index: number): Reports {
  return changeOpen(reports, (open) =>
    open.reports.length === 0
      ? open
      : { ...open, highlighted: Math.max(0, Math.min(index, open.reports.length - 1)) },
  );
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
  return changeOpen(reports, (open) =>
    open.box.kind === "showing" ? showBox(open, { ...open.box, note }) : open,
  );
}
