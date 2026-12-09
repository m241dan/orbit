import { memo, type ReactNode, useCallback, useEffect, useId, useRef } from "react";
import { BACK_TO_REPORTS_KEY, COPY_REPORT_KEY, DELETE_REPORT_KEY } from "../control/report-keys";
import type { PaneScroller } from "../control/scroller";
import type { ReportSummary } from "../protocol";
import { wordKeyedTitle } from "../view/keys";
import {
  BACK_LABEL,
  CLOSE_REPORTS_LABEL,
  COPY_REPORT_LABEL,
  DELETE_REPORT_LABEL,
  NO_REPORTS_ROW,
  REPORT_HINT,
  REPORTS_HINT,
  REPORTS_TITLE,
  reportRow,
} from "../view/reports";
import { Icon } from "./Icon";
import { Kbd } from "./Kbd";
import { Markdown } from "./Markdown";
import { useFocusFollowingHighlight } from "./rowFocus";
import { bindScroller } from "./scrolling";

/** What the reports' list does with the mouse: showing, highlighting, deleting and closing. */
export interface ReportsListActions {
  readonly onShow: (index: number) => void;
  readonly onHighlight: (index: number) => void;
  readonly onDelete: () => void;
  readonly onClose: () => void;
}

/**
 * The reports' page, filling the centre column: the `list` on the left and the `report` shown on
 * the right, or the room for one while none is.
 */
export function ReportsPage({
  list,
  report,
}: {
  readonly list: ReactNode;
  readonly report: ReactNode | null;
}) {
  return (
    <div className="page reports-page">
      {list}
      {report ?? <div className="report-pane" />}
    </div>
  );
}

/**
 * The page's list pane, listing the workspace's `reports`, newest first, the row `highlighted`, if
 * any, or saying there are none, with its hint, a button deleting the row highlighted, with its
 * key, and one closing it, through `actions`. It takes the focus as it opens, so its keys, bound on
 * the page, work; focus follows the highlight while a row has it. A click on a row shows its
 * report, calling `onShow` with its index, and focus moving to one calls `onHighlight`.
 */
export function ReportsList({
  reports,
  highlighted,
  actions,
}: {
  readonly reports: readonly ReportSummary[];
  readonly highlighted: number | null;
  readonly actions: ReportsListActions;
}) {
  const titleId = useId();
  const dialog = useRef<HTMLDivElement>(null);
  const list = useFocusFollowingHighlight(highlighted ?? -1);
  useEffect(() => {
    dialog.current?.focus();
  }, []);
  return (
    <div
      className="reports-list"
      role="dialog"
      aria-modal="true"
      aria-labelledby={titleId}
      tabIndex={-1}
      ref={dialog}
    >
      <ListHead
        titleId={titleId}
        deletable={highlighted !== null}
        onDelete={actions.onDelete}
        onClose={actions.onClose}
      />
      {reports.length === 0 ? (
        <p className="note page-empty">{NO_REPORTS_ROW}</p>
      ) : (
        <ul ref={list} className="switcher-rows" aria-label={REPORTS_TITLE}>
          {reports.map((report, index) => (
            <li key={report.id} className="nav-row">
              <button
                type="button"
                className={index === highlighted ? "row nav-item highlighted" : "row nav-item"}
                aria-current={index === highlighted ? "true" : undefined}
                onClick={() => actions.onShow(index)}
                onFocus={() => actions.onHighlight(index)}
              >
                <span className="label">{reportRow(report)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      <p className="hint page-hint">{REPORTS_HINT}</p>
    </div>
  );
}

/**
 * The list's head, its title's id `titleId`: the title, a button deleting the report highlighted,
 * with its key, enabled while `deletable`, and one closing the list.
 */
function ListHead({
  titleId,
  deletable,
  onDelete,
  onClose,
}: {
  readonly titleId: string;
  readonly deletable: boolean;
  readonly onDelete: () => void;
  readonly onClose: () => void;
}) {
  return (
    <header className="topbar page-head">
      <Icon name="DOCUMENT" />
      <h2 id={titleId}>{REPORTS_TITLE}</h2>
      <span className="spacer" />
      <button
        type="button"
        className="btn btn-danger"
        title={wordKeyedTitle(DELETE_REPORT_LABEL, DELETE_REPORT_KEY)}
        disabled={!deletable}
        onClick={onDelete}
      >
        {DELETE_REPORT_LABEL}
        <Kbd name={DELETE_REPORT_KEY} />
      </button>
      <button type="button" className="btn" onClick={onClose}>
        {CLOSE_REPORTS_LABEL}
      </button>
    </header>
  );
}

/**
 * The page's report pane, showing a report beside the list, titled `title`, its `markdown`
 * rendered, saying `note`, if any, with its hint and buttons copying it, with its key, and going
 * back to the list, as `onCopy` and `onBack` hear; what scrolls it goes to `onPane`, and `null`
 * once it's gone. It takes the focus as it opens, so its keys, bound on the page, work. It renders
 * again only when one of these changes, so the report isn't parsed afresh on every event the app
 * hears.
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
    <div
      className="report-pane"
      role="dialog"
      aria-modal="true"
      aria-labelledby={titleId}
      tabIndex={-1}
      ref={dialog}
    >
      <header className="topbar page-head">
        <h2 id={titleId}>{title}</h2>
        <span className="spacer" />
        {note === null ? null : (
          <span className="note" role="status">
            {note}
          </span>
        )}
        <button
          type="button"
          className="btn"
          title={wordKeyedTitle(COPY_REPORT_LABEL, COPY_REPORT_KEY)}
          onClick={onCopy}
        >
          {COPY_REPORT_LABEL}
          <Kbd name={COPY_REPORT_KEY} />
        </button>
        <button
          type="button"
          className="btn"
          title={wordKeyedTitle(BACK_LABEL, BACK_TO_REPORTS_KEY)}
          onClick={onBack}
        >
          {BACK_LABEL}
          <Kbd name={BACK_TO_REPORTS_KEY} />
        </button>
      </header>
      <div className="report-body" ref={attached}>
        <Markdown text={markdown} />
      </div>
      <p className="hint page-hint">{REPORT_HINT}</p>
    </div>
  );
});
