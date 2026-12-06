import { useEffect, useId, useRef } from "react";
import { NAME_LABEL, NAME_PLACEHOLDER, SESSIONS_TITLE, START_LABEL } from "../view/sessions";
import { useFocusFollowingHighlight } from "./rowFocus";

/** A row of the session picker: what it says, and whether it can be opened. */
export interface SessionRow {
  readonly key: string;
  readonly label: string;
  readonly openable: boolean;
}

/**
 * The session picker, a modal listing `rows`, the row `highlighted`,
 * `note` under the list and `hint` under that; while `naming` isn't null, the name box shows
 * it, focused. A click on a row picks it, calling `onPick` with its index, and focus moving to a
 * row calls `onHighlight` with its index; while a row has focus, focus follows the highlight as
 * keys move it, so `enter` and `space` pick the same row; typing in the box calls `onName` with
 * its text, and its button `onStart` with the name. The keys are the app's bindings.
 */
export function SessionPicker({
  rows,
  highlighted,
  note,
  hint,
  naming,
  onPick,
  onHighlight,
  onName,
  onStart,
}: {
  readonly rows: readonly SessionRow[];
  readonly highlighted: number;
  readonly note: string | null;
  readonly hint: string;
  readonly naming: string | null;
  readonly onPick: (index: number) => void;
  readonly onHighlight: (index: number) => void;
  readonly onName: (text: string) => void;
  readonly onStart: (text: string) => void;
}) {
  const titleId = useId();
  const list = useFocusFollowingHighlight(highlighted);
  return (
    <div className="backdrop">
      <div className="modal picker" role="dialog" aria-modal="true" aria-labelledby={titleId}>
        <h2 id={titleId}>{SESSIONS_TITLE}</h2>
        <ul ref={list} className="rows" aria-label={SESSIONS_TITLE}>
          {rows.map((row, index) => (
            <li key={row.key}>
              <button
                type="button"
                className={rowClass(index === highlighted, row.openable)}
                aria-current={index === highlighted ? "true" : undefined}
                aria-disabled={row.openable ? undefined : "true"}
                onClick={() => onPick(index)}
                onFocus={() => onHighlight(index)}
              >
                {row.label}
              </button>
            </li>
          ))}
        </ul>
        {note === null ? null : (
          <p className="note" role="alert">
            {note}
          </p>
        )}
        {naming === null ? null : <NameBox text={naming} onName={onName} onStart={onStart} />}
        <p className="hint">{hint}</p>
      </div>
    </div>
  );
}

/** A row's classes: highlighted or not, and dim when it can't be opened. */
function rowClass(highlighted: boolean, openable: boolean): string {
  return ["row", highlighted ? "highlighted" : "", openable ? "" : "dim"].filter(Boolean).join(" ");
}

/**
 * The box for a new session's name, showing `text`, focused as it shows; typing calls `onName`
 * with the text, and its button `onStart` with it.
 */
function NameBox({
  text,
  onName,
  onStart,
}: {
  readonly text: string;
  readonly onName: (text: string) => void;
  readonly onStart: (text: string) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    input.current?.focus();
  }, []);
  return (
    <div className="name-box">
      <input
        ref={input}
        type="text"
        aria-label={NAME_LABEL}
        placeholder={NAME_PLACEHOLDER}
        value={text}
        onChange={(event) => onName(event.target.value)}
      />
      <button type="button" onClick={() => onStart(text)}>
        {START_LABEL}
      </button>
    </div>
  );
}
