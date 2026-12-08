import { type KeyboardEvent, useEffect, useId, useRef } from "react";
import type { Notice } from "../state/link";

/** A modal's notice, and the choice it shows as the primary one, if not its first. */
export interface ModalNotice extends Notice {
  readonly primary?: string;
}

/**
 * The dialog showing `notice`, its first choice focused, and picked on escape unless `escaping`
 * names the choice escape picks; enter picks the focused one, and so does a click. Its primary
 * choice, the notice's or else its first, shows as the primary button. `onChoose` is called with
 * the choice picked.
 */
export function Modal({
  notice,
  escaping,
  onChoose,
}: {
  readonly notice: ModalNotice;
  readonly escaping?: string;
  readonly onChoose: (choice: string) => void;
}) {
  const titleId = useId();
  const first = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    first.current?.focus();
  }, []);
  const [preselected = ""] = notice.choices;
  const primary = notice.primary ?? preselected;
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const choice = chosenByKey(event, preselected, escaping ?? preselected);
    if (choice !== null) {
      event.preventDefault();
      onChoose(choice);
    }
  };
  return (
    <div className="overlay">
      <div
        className="dialog"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onKeyDown={onKeyDown}
      >
        <div className="dialog-head">
          <h2 id={titleId}>{notice.title}</h2>
          <p>{notice.message}</p>
        </div>
        <div className="dialog-foot">
          {notice.choices.map((choice, index) => (
            <button
              key={choice}
              ref={index === 0 ? first : undefined}
              type="button"
              className={choice === primary ? "btn btn-primary" : "btn"}
              onClick={() => onChoose(choice)}
            >
              {choice}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}

/**
 * The choice the key `event` picks: `escaping` on escape, the focused one on enter, else
 * `preselected`.
 */
function chosenByKey(
  event: KeyboardEvent<HTMLDivElement>,
  preselected: string,
  escaping: string,
): string | null {
  if (event.key === "Escape") {
    return escaping;
  }
  if (event.key === "Enter") {
    return (event.target as HTMLElement).closest("button")?.textContent ?? preselected;
  }
  return null;
}
