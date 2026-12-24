import { useCallback } from "react";
import type { PaneScroller } from "../control/scroller";
import { Dialog } from "./Dialog";
import { bindScroller } from "./scrolling";

export interface TextButton {
  readonly label: string;
  readonly onClick: () => void;
}

/**
 * What scrolls its text goes to `onPane`, and `null` once it's gone. Its first button is the
 * primary one. An alert dialog takes the focus, so its keys, bound on the page, work while
 * something was being typed.
 */
export function TextDialog({
  title,
  text,
  hint,
  buttons,
  className,
  role = "dialog",
  onPane,
}: {
  readonly title: string;
  readonly text: string;
  readonly hint: string;
  readonly buttons: readonly TextButton[];
  readonly className: string;
  readonly role?: "dialog" | "alertdialog";
  readonly onPane: (scroller: PaneScroller | null) => void;
}) {
  const attached = useCallback(
    (body: HTMLDivElement | null) => onPane(body === null ? null : bindScroller(body)),
    [onPane],
  );
  return (
    <Dialog className={className} role={role} focusing={role === "alertdialog" ? "self" : "none"}>
      {(titleId) => (
        <>
          <div className="dialog-head">
            <h2 id={titleId}>{title}</h2>
          </div>
          <div className="dialog-body why-text" ref={attached}>
            {text}
          </div>
          <div className="dialog-foot">
            <span className="hint">{hint}</span>
            {buttons.map(({ label, onClick }, index) => (
              <button
                key={label}
                type="button"
                className={index === 0 ? "btn btn-primary" : "btn"}
                onClick={onClick}
              >
                {label}
              </button>
            ))}
          </div>
        </>
      )}
    </Dialog>
  );
}
