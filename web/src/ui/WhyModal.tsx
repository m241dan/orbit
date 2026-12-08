import { useCallback, useId } from "react";
import type { PaneScroller } from "../control/scroller";
import { REASON_HINT } from "../view/tasks";
import { bindScroller } from "./scrolling";

/** The label of the modal's close button. */
export const CLOSE_WHY_LABEL = "Close";

/**
 * The modal saying why a task ended, titled `title`, showing `text` in full, with its hint and a
 * button closing it, as `onClose` hears; what scrolls its text goes to `onPane`, and `null` once
 * it's gone. Its keys are bound on the page.
 */
export function WhyModal({
  title,
  text,
  onPane,
  onClose,
}: {
  readonly title: string;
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
          <h2 id={titleId}>{title}</h2>
        </div>
        <div className="dialog-body why-text" ref={attached}>
          {text}
        </div>
        <div className="dialog-foot">
          <span className="hint">{REASON_HINT}</span>
          <button type="button" className="btn btn-primary" onClick={onClose}>
            {CLOSE_WHY_LABEL}
          </button>
        </div>
      </div>
    </div>
  );
}
