import type { ApprovalDecision, HeldChoice } from "../view/approvals";
import { Dialog } from "./Dialog";
import { Kbd } from "./Kbd";

/**
 * Takes the focus, so its keys, bound on the page, work while something was being typed; no button
 * is focused, so a stray `enter` decides nothing.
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
  return (
    <Dialog role="alertdialog" focusing="self">
      {(titleId) => (
        <>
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
        </>
      )}
    </Dialog>
  );
}
