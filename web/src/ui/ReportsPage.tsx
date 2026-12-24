import { memo, type ReactNode, type Ref, useCallback } from "react";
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
import { Dialog } from "./Dialog";
import { Icon } from "./Icon";
import { Kbd } from "./Kbd";
import { Markdown } from "./Markdown";
import { useFocusFollowingHighlight } from "./rowFocus";
import { bindScroller } from "./scrolling";

interface ReportsListActions {
  readonly onShow: (index: number) => void;
  readonly onHighlight: (index: number) => void;
  readonly onDelete: () => void;
  readonly onClose: () => void;
}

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
 * Takes the focus as it opens, so its keys, bound on the page, work; focus follows the highlight
 * while a row has it.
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
  const list = useFocusFollowingHighlight(highlighted ?? -1);
  return (
    <Dialog frame="page" className="reports-list" focusing="self">
      {(titleId) => (
        <>
          <ListHead
            titleId={titleId}
            deletable={highlighted !== null}
            onDelete={actions.onDelete}
            onClose={actions.onClose}
          />
          {reports.length === 0 ? (
            <p className="note page-empty">{NO_REPORTS_ROW}</p>
          ) : (
            <ReportRows
              listRef={list}
              reports={reports}
              highlighted={highlighted}
              actions={actions}
            />
          )}
          <p className="hint page-hint">{REPORTS_HINT}</p>
        </>
      )}
    </Dialog>
  );
}

function ReportRows({
  listRef,
  reports,
  highlighted,
  actions,
}: {
  readonly listRef: Ref<HTMLUListElement>;
  readonly reports: readonly ReportSummary[];
  readonly highlighted: number | null;
  readonly actions: ReportsListActions;
}) {
  return (
    <ul ref={listRef} className="switcher-rows" aria-label={REPORTS_TITLE}>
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
  );
}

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
 * What scrolls it goes to `onPane`, and `null` once it's gone. Rendered again only when its props
 * change, so the report isn't parsed afresh on every event.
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
  const attached = useCallback(
    (body: HTMLDivElement | null) => onPane(body === null ? null : bindScroller(body)),
    [onPane],
  );
  return (
    <Dialog frame="page" className="report-pane" focusing="self">
      {(titleId) => (
        <>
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
        </>
      )}
    </Dialog>
  );
});
