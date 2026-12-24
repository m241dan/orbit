import type { ReportShown, ReportSummary } from "../protocol";

export const REPORTS_TITLE = "Reports";
export const REPORTS_HINT = "enter show · x delete · esc close";
export const REPORT_HINT = "j/k scroll · y copy · esc close";
export const NO_REPORTS_ROW = "No reports yet.";
export const DELETE_REPORT_TITLE = "Delete report";
export const DELETE_REPORT_YES = "delete";
export const COPY_REPORT_LABEL = "Copy";
export const DELETE_REPORT_LABEL = "Delete";
export const BACK_LABEL = "Back";
export const CLOSE_REPORTS_LABEL = "Close";

function formatDate(time: string): string {
  return time.slice(0, 10);
}

export function reportRow(report: ReportSummary): string {
  return `${report.title} · ${report.author} · ${formatDate(report.time)}`;
}

export function reportTitle(report: ReportShown): string {
  return `Report ${report.id} · ${report.author} · ${formatDate(report.time)}`;
}

export function reportMarkdown(report: ReportShown): string {
  return `# ${report.title}\n\n${report.body}`;
}

export function keepReportHighlight(
  shown: readonly number[],
  highlighted: number | null,
  ids: readonly number[],
): number | null {
  if (ids.length === 0) {
    return null;
  }
  if (highlighted === null) {
    return 0;
  }
  const index = ids.indexOf(shown[highlighted] ?? -1);
  return index >= 0 ? index : Math.min(highlighted, ids.length - 1);
}
