import { type KeyboardEvent, useEffect, useId, useRef } from "react";
import type { Notice } from "../state/link";

/**
 * The modal showing `notice`, its first choice focused, and picked on escape unless `escaping`
 * names the choice escape picks; enter picks the focused one, and so does a click. `onChoose` is
 * called with the choice picked.
 */
export function Modal({
  notice,
  escaping,
  onChoose,
}: {
  readonly notice: Notice;
  readonly escaping?: string;
  readonly onChoose: (choice: string) => void;
}) {
  const titleId = useId();
  const first = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    first.current?.focus();
  }, []);
  const [preselected = ""] = notice.choices;
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const choice = chosenByKey(event, preselected, escaping ?? preselected);
    if (choice !== null) {
      event.preventDefault();
      onChoose(choice);
    }
  };
  return (
    <div className="backdrop">
      <div
        className="modal"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onKeyDown={onKeyDown}
      >
        <h2 id={titleId}>{notice.title}</h2>
        <p>{notice.message}</p>
        <div className="choices">
          {notice.choices.map((choice, index) => (
            <button
              key={choice}
              ref={index === 0 ? first : undefined}
              type="button"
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
