/**
 * The workspace's reports as `orbit.tui.view.reports` words them: the list's rows, a report shown,
 * and the confirmation asked before deleting one.
 */

import type { ReportShown, ReportSummary } from "../protocol";
import { CONFIRM_NO, type ConfirmNotice, confirmHint } from "./confirm";
import { wordKeyedTitle } from "./keys";

/** The title of the list of reports. */
export const REPORTS_TITLE = "Reports";
/** The list's hint, as the TUI's. */
export const REPORTS_HINT = "enter show · x delete · esc close";
/** The hint of a report shown, as the TUI's; `esc` closes it, back to the list. */
export const REPORT_HINT = "j/k scroll · y copy · esc close";
/** The row saying there are no reports. */
export const NO_REPORTS_ROW = "No reports yet.";
/** The title asking before deleting a report. */
export const DELETE_REPORT_TITLE = "Delete report";
/** What `y` does in the delete's confirmation. */
export const DELETE_REPORT_YES = "delete";
/** The label of the button copying a report shown. */
export const COPY_REPORT_LABEL = "Copy";
/** The label of the button deleting the report highlighted, as `x` does. */
export const DELETE_REPORT_LABEL = "Delete";
/** The label of the button going back from a report shown to the list. */
export const BACK_LABEL = "Back";
/** The label of the button closing the list. */
export const CLOSE_REPORTS_LABEL = "Close";

/** The date `time`, an ISO timestamp, falls on where it was taken: `2026-10-25`. */
function formatDate(time: string): string {
  return time.slice(0, 10);
}

/** `report` as a row of the list: its title, author and date. */
export function reportRow(report: ReportSummary): string {
  return `${report.title} · ${report.author} · ${formatDate(report.time)}`;
}

/** The title of the view showing `report`: its id, author and date. */
export function reportTitle(report: ReportShown): string {
  return `Report ${report.id} · ${report.author} · ${formatDate(report.time)}`;
}

/** `report` as shown and copied: its title as a heading, then its body. */
export function reportMarkdown(report: ReportShown): string {
  return `# ${report.title}\n\n${report.body}`;
}

/** The modal asking before deleting `report`, cancelling first, so `esc` and a stray `enter` keep it. */
export function confirmDeleteReport(report: ReportSummary): ConfirmNotice {
  const message = `Delete the report '${report.title}'? This can't be undone.`;
  return {
    title: DELETE_REPORT_TITLE,
    message: wordKeyedTitle(message, confirmHint(DELETE_REPORT_YES)),
    choices: [CONFIRM_NO, DELETE_REPORT_YES],
    primary: DELETE_REPORT_YES,
  };
}

/**
 * Where the highlight on row `highlighted` of the reports `shown`, by id, goes once the reports
 * `ids` are listed: on its report, or, when that's gone, on the row where it was, kept within the
 * list; on the first report when none was highlighted; nowhere once none is listed.
 */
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
