import { useEffect, useId, useRef } from "react";
import type { SessionsBox } from "../state/app";
import {
  DELETE_LABEL,
  NAME_LABEL,
  NAME_PLACEHOLDER,
  NOTE_SEPARATOR,
  RENAME_LABEL,
  SESSIONS_TITLE,
  type SessionWork,
} from "../view/sessions";
import { useFocusFollowingHighlight } from "./rowFocus";
import { StatusIcon } from "./StatusIcon";

/** Whether a saved session's row can be renamed and deleted, as its buttons offer. */
export interface RowChanges {
  readonly renamable: boolean;
  readonly deletable: boolean;
}

/**
 * A row of the session picker: what it says, then its work, whether it can be opened, and, for a
 * saved session's, whether it can be renamed and deleted; none for `New session`.
 */
export interface SessionRow {
  readonly key: string;
  readonly label: string;
  readonly work: SessionWork;
  readonly openable: boolean;
  readonly changes: RowChanges | null;
}

/** What the session picker's rows and name box do with the mouse and typing. */
export interface SessionPickerActions {
  readonly onPick: (index: number) => void;
  readonly onHighlight: (index: number) => void;
  readonly onRename: (index: number) => void;
  readonly onRemove: (index: number) => void;
  readonly onName: (text: string) => void;
  readonly onSubmit: (text: string) => void;
}

/** The text typed in the name box `box` shows, naming or renaming a session; none while it's hidden. */
function findNameText(box: SessionsBox): string | null {
  return box.kind === "naming" || box.kind === "renaming" ? box.text : null;
}

/**
 * Where `note` shows: under the list, or in place of the hint while the name box shows, as it
 * does while `text` isn't null.
 */
function placeNote(
  note: string | null,
  text: string | null,
): { readonly list: string | null; readonly box: string | null } {
  return text === null ? { list: note, box: null } : { list: null, box: note };
}

/** The picker's `hint`, or `note` in its place while there is one. */
function Hint({ hint, note }: { readonly hint: string; readonly note: string | null }) {
  if (note === null) {
    return <p className="hint">{hint}</p>;
  }
  return (
    <p className="hint note" role="alert">
      {note}
    </p>
  );
}

/**
 * The rename and delete buttons of the saved session on row `index`, calling `actions`' `onRename`
 * and `onRemove` with it, each disabled unless `changes` allows it.
 */
function RowButtons({
  changes,
  index,
  actions,
}: {
  readonly changes: RowChanges;
  readonly index: number;
  readonly actions: SessionPickerActions;
}) {
  return (
    <span className="row-actions">
      <button
        type="button"
        className="row-action"
        disabled={!changes.renamable}
        onClick={() => actions.onRename(index)}
      >
        {RENAME_LABEL}
      </button>
      <button
        type="button"
        className="row-action"
        disabled={!changes.deletable}
        onClick={() => actions.onRemove(index)}
      >
        {DELETE_LABEL}
      </button>
    </span>
  );
}

/**
 * What a row says of its `work` after its label: each status's count beside its icon, then the
 * cost, each after the notes' separator while there is one.
 */
function WorkNotes({ work }: { readonly work: SessionWork }) {
  const { counts, cost } = work;
  return (
    <>
      {counts.length === 0 ? null : (
        <>
          {NOTE_SEPARATOR}
          <span className="counts">
            {counts.map(({ status, count }) => (
              <span key={status} className="count">
                {count}
                <StatusIcon status={status} />
              </span>
            ))}
          </span>
        </>
      )}
      {cost === "" ? null : NOTE_SEPARATOR + cost}
    </>
  );
}

/** A row's classes: highlighted or not, and dim when it can't be opened. */
function rowClass(highlighted: boolean, openable: boolean): string {
  return ["row", highlighted ? "highlighted" : "", openable ? "" : "dim"].filter(Boolean).join(" ");
}

/**
 * The box for a session's name, showing `text`, focused as it shows; typing calls `onName` with
 * the text, and its button, saying `label`, `onSubmit` with it.
 */
function NameBox({
  text,
  label,
  onName,
  onSubmit,
}: {
  readonly text: string;
  readonly label: string;
  readonly onName: (text: string) => void;
  readonly onSubmit: (text: string) => void;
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
      <button type="button" onClick={() => onSubmit(text)}>
        {label}
      </button>
    </div>
  );
}

/**
 * The session picker, a modal listing `rows`, the row `highlighted`,
 * `note` under the list and `hint` under that; while `box` is the name box, naming or renaming a
 * session, the name box shows its text, focused, its button saying `submitLabel`, and `note` shows in place of `hint`. A click on a row picks it, calling
 * `actions.onPick` with its index, and focus moving to a row calls `onHighlight` with its index;
 * while a row has focus, focus follows the highlight as keys move it, so `enter` and `space` pick
 * the same row; a saved session's buttons call `onRename` and `onRemove` with its index, each
 * disabled where it would be refused; typing in the box calls `onName` with its text, and its
 * button `onSubmit` with the name. The keys are the app's bindings.
 */
export function SessionPicker({
  rows,
  highlighted,
  note,
  hint,
  box,
  submitLabel,
  actions,
}: {
  readonly rows: readonly SessionRow[];
  readonly highlighted: number;
  readonly note: string | null;
  readonly hint: string;
  readonly box: SessionsBox;
  readonly submitLabel: string;
  readonly actions: SessionPickerActions;
}) {
  const titleId = useId();
  const list = useFocusFollowingHighlight(highlighted);
  const { onPick, onHighlight, onName, onSubmit } = actions;
  const text = findNameText(box);
  const notes = placeNote(note, text);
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
                <WorkNotes work={row.work} />
              </button>
              {row.changes === null ? null : (
                <RowButtons changes={row.changes} index={index} actions={actions} />
              )}
            </li>
          ))}
        </ul>
        {notes.list === null ? null : (
          <p className="note" role="alert">
            {notes.list}
          </p>
        )}
        {text === null ? null : (
          <NameBox text={text} label={submitLabel} onName={onName} onSubmit={onSubmit} />
        )}
        <Hint hint={hint} note={notes.box} />
      </div>
    </div>
  );
}
