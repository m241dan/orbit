import { useEffect, useId, useRef } from "react";
import type { ApprovalDecision, HeldChoice } from "../view/approvals";

/**
 * The modal asking about a consultation or an agent's call held for approval, titled `title`,
 * asking `question`, with a button for each of its `choices`, by its key and label, whose
 * decision `onDecide` hears. It takes the focus, so its keys, bound on the page, work while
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
    <div className="backdrop">
      <div
        className="modal approval"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        ref={dialog}
      >
        <h2 id={titleId}>{title}</h2>
        <p>{question}</p>
        <div className="choices">
          {choices.map(({ key, decision, label }) => (
            <button key={key} type="button" onClick={() => onDecide(decision)}>
              <kbd>{key}</kbd> {label}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
