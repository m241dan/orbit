import { useCallback, useId } from "react";
import type { PaneScroller } from "../control/scroller";
import { CLOSE_SPENDING_LABEL, SPENDING_HINT, SPENDING_TITLE } from "../view/spend";
import { bindScroller } from "./scrolling";

/**
 * The modal showing the breakdown of usage by role, `text`, in full, with its hint and a button
 * closing it, as `onClose` hears; what scrolls its text goes to `onPane`, and `null` once it's
 * gone. Its keys are bound on the page.
 */
export function SpendingModal({
  text,
  onPane,
  onClose,
}: {
  readonly text: string;
  readonly onPane: (scroller: PaneScroller | null) => void;
  readonly onClose: () => void;
}) {
  const titleId = useId();
  const attached = useCallback(
    (body: HTMLDivElement | null) => onPane(body === null ? null : bindScroller(body)),
    [onPane],
  );
  return (
    <div className="overlay">
      <div className="dialog why" role="dialog" aria-modal="true" aria-labelledby={titleId}>
        <div className="dialog-head">
          <h2 id={titleId}>{SPENDING_TITLE}</h2>
        </div>
        <div className="dialog-body why-text" ref={attached}>
          {text}
        </div>
        <div className="dialog-foot">
          <span className="hint">{SPENDING_HINT}</span>
          <button type="button" className="btn btn-primary" onClick={onClose}>
            {CLOSE_SPENDING_LABEL}
          </button>
        </div>
      </div>
    </div>
  );
}
