import { useEffect, useId, useRef } from "react";
import type { ApprovalDecision, HeldChoice } from "../view/approvals";
import { Kbd } from "./Kbd";

/**
 * The modal asking about a consultation or an agent's call held for approval, titled `title`,
 * asking `question`, with a button for each of its `choices`, by its key and label, the first
 * the primary one, whose decision `onDecide` hears. It takes the focus, so its keys, bound on the page, work while
 * something was being typed; no button is focused, so a stray `enter` decides nothing.
 */
export function ApprovalModal({
  title,
  question,
  choices,
  onDecide,
}: {
  readonly title: string;
  readonly question: string;
  readonly choices: readonly HeldChoice[];
  readonly onDecide: (decision: ApprovalDecision) => void;
}) {
  const titleId = useId();
  const dialog = useRef<HTMLDivElement>(null);
  useEffect(() => {
    dialog.current?.focus();
  }, []);
  return (
    <div className="overlay">
      <div
        className="dialog"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        ref={dialog}
      >
        <div className="dialog-head">
          <h2 id={titleId}>{title}</h2>
          <p>{question}</p>
        </div>
        <div className="dialog-foot">
          {choices.map(({ key, decision, label }, index) => (
            <button
              key={key}
              type="button"
              className={index === 0 ? "btn btn-primary" : "btn"}
              aria-label={`${key} ${label}`}
              onClick={() => onDecide(decision)}
            >
              <Kbd name={key} /> {label}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
