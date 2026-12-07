import { memo, useCallback, useEffect, useId, useRef } from "react";
import type { PaneScroller } from "../control/scroller";
import type { ReportSummary } from "../protocol";
import {
  BACK_LABEL,
  CLOSE_REPORTS_LABEL,
  COPY_REPORT_LABEL,
  NO_REPORTS_ROW,
  REPORT_HINT,
  REPORTS_HINT,
  REPORTS_TITLE,
  reportRow,
} from "../view/reports";
import { Markdown } from "./Markdown";
import { useFocusFollowingHighlight } from "./rowFocus";
import { bindScroller } from "./scrolling";

/**
 * The modal listing the workspace's `reports`, newest first, the row `highlighted`, if any, or
 * saying there are none, with its hint and a button closing it, as `onClose` hears. It takes the
 * focus as it opens, so its keys, bound on the page, work; focus follows the highlight while a
 * row has it. A click on a row shows its report, calling `onShow` with its index, and focus
 * moving to one calls `onHighlight`.
 */
export function ReportsList({
  reports,
  highlighted,
  onShow,
  onHighlight,
  onClose,
}: {
  readonly reports: readonly ReportSummary[];
  readonly highlighted: number | null;
  readonly onShow: (index: number) => void;
  readonly onHighlight: (index: number) => void;
  readonly onClose: () => void;
}) {
  const titleId = useId();
  const dialog = useRef<HTMLDivElement>(null);
  const list = useFocusFollowingHighlight(highlighted ?? -1);
  useEffect(() => {
    dialog.current?.focus();
  }, []);
  return (
    <div className="backdrop">
      <div
        className="modal picker"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        ref={dialog}
      >
        <h2 id={titleId}>{REPORTS_TITLE}</h2>
        {reports.length === 0 ? (
          <p className="note">{NO_REPORTS_ROW}</p>
        ) : (
          <ul ref={list} className="rows" aria-label={REPORTS_TITLE}>
            {reports.map((report, index) => (
              <li key={report.id}>
                <button
                  type="button"
                  className={index === highlighted ? "row highlighted" : "row"}
                  aria-current={index === highlighted ? "true" : undefined}
                  onClick={() => onShow(index)}
                  onFocus={() => onHighlight(index)}
                >
                  {reportRow(report)}
                </button>
              </li>
            ))}
          </ul>
        )}
        <div className="choices">
          <span className="hint">{REPORTS_HINT}</span>
          <button type="button" onClick={onClose}>
            {CLOSE_REPORTS_LABEL}
          </button>
        </div>
      </div>
    </div>
  );
}

/**
 * The modal showing a report, titled `title`, its `markdown` rendered, saying `note`, if any,
 * with its hint and buttons copying it and going back to the list, as `onCopy` and `onBack` hear;
 * what scrolls it goes to `onPane`, and `null` once it's gone. It takes the focus as it opens, so
 * its keys, bound on the page, work. It renders again only when one of these changes, so the
 * report isn't parsed afresh on every event the app hears.
 */
export const ReportView = memo(function ReportView({
  title,
  markdown,
  note,
  onPane,
  onCopy,
  onBack,
}: {
  readonly title: string;
  readonly markdown: string;
  readonly note: string | null;
  readonly onPane: (scroller: PaneScroller | null) => void;
  readonly onCopy: () => void;
  readonly onBack: () => void;
}) {
  const titleId = useId();
  const dialog = useRef<HTMLDivElement>(null);
  useEffect(() => {
    dialog.current?.focus();
  }, []);
  const attached = useCallback(
    (body: HTMLDivElement | null) => onPane(body === null ? null : bindScroller(body)),
    [onPane],
  );
  return (
    <div className="backdrop">
      <div
        className="modal why report"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        ref={dialog}
      >
        <h2 id={titleId}>{title}</h2>
        <div className="report-body" ref={attached}>
          <Markdown text={markdown} />
        </div>
        <div className="choices">
          <span className="hint">{REPORT_HINT}</span>
          {note === null ? null : (
            <span className="note" role="status">
              {note}
            </span>
          )}
          <button type="button" onClick={onCopy}>
            {COPY_REPORT_LABEL}
          </button>
          <button type="button" onClick={onBack}>
            {BACK_LABEL}
          </button>
        </div>
      </div>
    </div>
  );
});
