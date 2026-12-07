import { useCallback, useEffect, useId, useRef } from "react";
import type { PaneScroller } from "../control/scroller";
import { CLOSE_HALT_LABEL, HALT_HINT, HALT_TITLE, TRY_AGAIN_LABEL } from "../view/storage";
import { bindScroller } from "./scrolling";

/**
 * The modal saying the session halted because storage failed, showing `explanation` in full,
 * with its hint, a button trying again, as `onRetry` hears, and one closing it, as `onClose`
 * hears; what scrolls its text goes to `onPane`, and `null` once it's gone. It takes the focus,
 * so its keys, bound on the page, work while something was being typed.
 */
export function HaltModal({
  explanation,
  onPane,
  onRetry,
  onClose,
}: {
  readonly explanation: string;
  readonly onPane: (scroller: PaneScroller | null) => void;
  readonly onRetry: () => void;
  readonly onClose: () => void;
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
        className="modal why halt"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        ref={dialog}
      >
        <h2 id={titleId}>{HALT_TITLE}</h2>
        <div className="why-text" ref={attached}>
          {explanation}
        </div>
        <div className="choices">
          <span className="hint">{HALT_HINT}</span>
          <button type="button" onClick={onRetry}>
            {TRY_AGAIN_LABEL}
          </button>
          <button type="button" onClick={onClose}>
            {CLOSE_HALT_LABEL}
          </button>
        </div>
      </div>
    </div>
  );
}
