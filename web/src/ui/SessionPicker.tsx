import { useEffect, useRef } from "react";
import type { SessionsBox } from "../state/app";
import {
  DELETE_LABEL,
  type ListedRow,
  NAME_LABEL,
  NAME_PLACEHOLDER,
  NOTE_SEPARATOR,
  RENAME_LABEL,
  type RowChanges,
  SESSIONS_TITLE,
  type SessionWork,
  splitSessionLabel,
} from "../view/sessions";
import { Dialog } from "./Dialog";
import { Icon } from "./Icon";
import { useFocusFollowingHighlight } from "./rowFocus";
import { StatusIcon } from "./StatusIcon";

export interface SessionPickerActions {
  readonly onPick: (index: number) => void;
  readonly onHighlight: (index: number) => void;
  readonly onRename: (index: number) => void;
  readonly onRemove: (index: number) => void;
  readonly onName: (text: string) => void;
  readonly onSubmit: (text: string) => void;
}

function findNameText(box: SessionsBox): string | null {
  return box.kind === "naming" || box.kind === "renaming" ? box.text : null;
}

function placeNote(
  note: string | null,
  text: string | null,
): { readonly list: string | null; readonly box: string | null } {
  return text === null ? { list: note, box: null } : { list: null, box: note };
}

function Hint({ hint, note }: { readonly hint: string; readonly note: string | null }) {
  if (note === null) {
    return <p className="hint switcher-hint">{hint}</p>;
  }
  return (
    <p className="hint note switcher-hint" role="alert">
      {note}
    </p>
  );
}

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
        className="btn btn-sm btn-ghost row-action"
        disabled={!changes.renamable}
        onClick={() => actions.onRename(index)}
      >
        {RENAME_LABEL}
      </button>
      <button
        type="button"
        className="btn btn-sm btn-ghost row-action"
        disabled={!changes.deletable}
        onClick={() => actions.onRemove(index)}
      >
        {DELETE_LABEL}
      </button>
    </span>
  );
}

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

function rowClass(highlighted: boolean, openable: boolean): string {
  return ["row nav-item", highlighted ? "highlighted" : "", openable ? "" : "dim"]
    .filter(Boolean)
    .join(" ");
}

function Label({ label, active }: { readonly label: string; readonly active: boolean }) {
  return (
    <>
      {splitSessionLabel(label, active).map((part, index) =>
        part.active ? (
          // biome-ignore lint/suspicious/noArrayIndexKey: the parts of one label keep their order.
          <span key={index} className="pill running">
            <span className="dot" />
            {part.text}
          </span>
        ) : (
          part.text
        ),
      )}
    </>
  );
}

function SessionItem({
  row,
  index,
  highlighted,
  actions,
}: {
  readonly row: ListedRow;
  readonly index: number;
  readonly highlighted: boolean;
  readonly actions: SessionPickerActions;
}) {
  return (
    <li className="nav-row">
      <button
        type="button"
        className={rowClass(highlighted, row.openable)}
        aria-current={highlighted ? "true" : undefined}
        aria-disabled={row.openable ? undefined : "true"}
        onClick={() => actions.onPick(index)}
        onFocus={() => actions.onHighlight(index)}
      >
        <Icon name={row.changes === null ? "PLUS" : "SESSION"} />
        <span className="label">
          <Label label={row.label} active={row.active} />
          <WorkNotes work={row.work} />
        </span>
      </button>
      {row.changes === null ? null : (
        <RowButtons changes={row.changes} index={index} actions={actions} />
      )}
    </li>
  );
}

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
        className="input"
        aria-label={NAME_LABEL}
        placeholder={NAME_PLACEHOLDER}
        value={text}
        onChange={(event) => onName(event.target.value)}
      />
      <button type="button" className="btn btn-primary" onClick={() => onSubmit(text)}>
        {label}
      </button>
    </div>
  );
}

/**
 * While a row has focus, focus follows the highlight as keys move it, so `enter` and `space` pick
 * the same row.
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
  readonly rows: readonly ListedRow[];
  readonly highlighted: number;
  readonly note: string | null;
  readonly hint: string;
  readonly box: SessionsBox;
  readonly submitLabel: string;
  readonly actions: SessionPickerActions;
}) {
  const list = useFocusFollowingHighlight(highlighted);
  const { onName, onSubmit } = actions;
  const text = findNameText(box);
  const notes = placeNote(note, text);
  return (
    <Dialog className="switcher" overlay="switching">
      {(titleId) => (
        <>
          <div className="dialog-head">
            <h2 id={titleId}>{SESSIONS_TITLE}</h2>
          </div>
          <ul ref={list} className="switcher-rows" aria-label={SESSIONS_TITLE}>
            {rows.map((row, index) => (
              <SessionItem
                key={row.key}
                row={row}
                index={index}
                highlighted={index === highlighted}
                actions={actions}
              />
            ))}
          </ul>
          {notes.list === null ? null : (
            <p className="note switcher-note" role="alert">
              {notes.list}
            </p>
          )}
          {text === null ? null : (
            <NameBox text={text} label={submitLabel} onName={onName} onSubmit={onSubmit} />
          )}
          <Hint hint={hint} note={notes.box} />
        </>
      )}
    </Dialog>
  );
}
