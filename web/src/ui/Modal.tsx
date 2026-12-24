import { type KeyboardEvent, useEffect, useRef } from "react";
import { type ConfirmNotice, findPrimaryChoice } from "../view/confirm";
import { Dialog } from "./Dialog";

/**
 * Its first choice is focused, and picked on escape unless `escaping` names the choice escape
 * picks.
 */
export function Modal({
  notice,
  escaping,
  onChoose,
}: {
  readonly notice: ConfirmNotice;
  readonly escaping?: string;
  readonly onChoose: (choice: string) => void;
}) {
  const first = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    first.current?.focus();
  }, []);
  const [preselected = ""] = notice.choices;
  const primary = findPrimaryChoice(notice);
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const choice = chosenByKey(event, preselected, escaping ?? preselected);
    if (choice !== null) {
      event.preventDefault();
      onChoose(choice);
    }
  };
  return (
    <Dialog role="alertdialog" onKeyDown={onKeyDown}>
      {(titleId) => (
        <>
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
        </>
      )}
    </Dialog>
  );
}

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
