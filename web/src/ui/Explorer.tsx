import { type RefObject, useEffect, useRef } from "react";
import type { OpenExplorer } from "../state/explorer";
import { listShownEntries } from "../state/explorer";
import {
  ADD_LABEL,
  BACK_LABEL,
  EXPLORER_HINT,
  EXPLORER_TITLE,
  FIELD_HINT,
  FIELD_LABEL,
  joinCandidates,
  labelEntry,
  labelHidden,
  noteLeftOut,
  PATH_PLACEHOLDER,
  readHeading,
  UP_LABEL,
} from "../view/explorer";
import { useFocusFollowingHighlight } from "./rowFocus";

/** What the explorer's rows, buttons and field do with the mouse and typing. */
export interface ExplorerActions {
  readonly onChoose: (index: number) => void;
  readonly onHighlight: (index: number) => void;
  readonly onAdd: (index: number) => void;
  readonly onUp: () => void;
  readonly onHidden: () => void;
  readonly onBack: () => void;
  readonly onType: (text: string) => void;
  readonly onSubmit: (text: string) => void;
  readonly onFocus: (focus: "list" | "field") => void;
}

/**
 * The path or URL field showing `text`, with its button adding it, the `candidates` it may be
 * completed to under it while there are any, and its hint, `note` in its place while there is
 * one; focused while `focused` is `field`, and given up to the `dialog` once
 * it's `list`, telling `actions` where focus goes.
 */
function Field({
  text,
  candidates,
  note,
  focused,
  dialog,
  actions,
}: {
  readonly text: string;
  readonly candidates: readonly string[];
  readonly note: string | null;
  readonly focused: "list" | "field";
  readonly dialog: RefObject<HTMLDivElement | null>;
  readonly actions: ExplorerActions;
}) {
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (focused === "field") {
      input.current?.focus();
    } else if (document.activeElement === input.current) {
      dialog.current?.focus();
    }
  }, [focused, dialog]);
  return (
    <>
      <div className="name-box">
        <input
          ref={input}
          type="text"
          aria-label={FIELD_LABEL}
          placeholder={PATH_PLACEHOLDER}
          value={text}
          onChange={(event) => actions.onType(event.target.value)}
          onFocus={() => actions.onFocus("field")}
          onBlur={() => actions.onFocus("list")}
        />
        <button type="button" onClick={() => actions.onSubmit(text)}>
          {ADD_LABEL}
        </button>
      </div>
      {candidates.length === 0 ? null : <p className="candidates">{joinCandidates(candidates)}</p>}
      {note === null ? (
        <p className="hint">{FIELD_HINT}</p>
      ) : (
        <p className="hint note" role="alert">
          {note}
        </p>
      )}
    </>
  );
}

/**
 * The explorer over the workspace picker, a modal showing `explorer`: its field and the paths it
 * may be completed to, the directory it
 * lists as its heading, that directory's directories, each with a button adding it, what the
 * listing leaves out, why something was refused and its hint, with buttons going up, showing
 * hidden directories and going back. It takes the focus as it opens, so its keys, bound on the
 * page, work; focus follows the highlight while a row has it. A click on a row chooses it,
 * calling `actions.onChoose` with its index, and focus moving to one calls `onHighlight`.
 */
export function ExplorerModal({
  explorer,
  actions,
}: {
  readonly explorer: OpenExplorer;
  readonly actions: ExplorerActions;
}) {
  const dialog = useRef<HTMLDivElement>(null);
  const list = useFocusFollowingHighlight(explorer.highlighted ?? -1);
  useEffect(() => {
    dialog.current?.focus();
  }, []);
  const listing = explorer.listing;
  const more = listing === null ? null : noteLeftOut(listing);
  return (
    <div className="backdrop">
      <div
        className="modal picker explorer"
        role="dialog"
        aria-modal="true"
        aria-label={EXPLORER_TITLE}
        tabIndex={-1}
        ref={dialog}
      >
        <Field
          text={explorer.field}
          candidates={explorer.candidates}
          note={explorer.fieldNote}
          focused={explorer.focus}
          dialog={dialog}
          actions={actions}
        />
        <h2>{readHeading(listing)}</h2>
        <ul ref={list} className="rows" aria-label={readHeading(listing)}>
          {listShownEntries(explorer).map((entry, index) => (
            <li key={entry.name}>
              <button
                type="button"
                className={index === explorer.highlighted ? "row highlighted" : "row"}
                aria-current={index === explorer.highlighted ? "true" : undefined}
                onClick={() => actions.onChoose(index)}
                onFocus={() => actions.onHighlight(index)}
              >
                {labelEntry(entry)}
              </button>
              <span className="row-actions">
                <button
                  type="button"
                  className="row-action"
                  aria-label={`${ADD_LABEL} ${entry.name}`}
                  onClick={() => actions.onAdd(index)}
                >
                  {ADD_LABEL}
                </button>
              </span>
            </li>
          ))}
        </ul>
        {more === null ? null : <p className="hint">{more}</p>}
        {explorer.note === null ? null : (
          <p className="note" role="alert">
            {explorer.note}
          </p>
        )}
        <div className="choices">
          <span className="hint">{EXPLORER_HINT}</span>
          <button
            type="button"
            disabled={(listing?.parent ?? null) === null}
            onClick={actions.onUp}
          >
            {UP_LABEL}
          </button>
          <button type="button" onClick={actions.onHidden}>
            {labelHidden(explorer.hidden)}
          </button>
          <button type="button" onClick={actions.onBack}>
            {BACK_LABEL}
          </button>
        </div>
      </div>
    </div>
  );
}
