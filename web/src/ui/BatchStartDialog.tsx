import { type ChangeEvent, type DragEvent, useEffect, useId, useRef } from "react";
import type { PickedFile } from "../control/batchStart";
import {
  BACK_LABEL,
  CHOOSE_FILES_LABEL,
  type ChosenBatch,
  START_BATCH_HINT,
  START_BATCH_TITLE,
  START_LABEL,
  wordChosen,
} from "../view/batchStart";

/** What the dialog's chooser and buttons do: choosing files, starting the batch and going back. */
export interface BatchStartActions {
  readonly onChoose: (files: readonly PickedFile[]) => void;
  readonly onStart: () => void;
  readonly onBack: () => void;
}

/**
 * The dialog starting a batch from files, over the workspace picker: a file chooser taking the
 * batch file and its repository list together, which opens as the dialog does, what the files
 * `chosen` give, the server's `note` refusing the batch, the hint, and buttons starting the batch,
 * enabled once it's ready, and going back. Files dropped on it are chosen too. It takes the focus
 * as it opens, so its keys, bound on the page, work.
 */
export function BatchStartDialog({
  chosen,
  note,
  actions,
}: {
  readonly chosen: ChosenBatch;
  readonly note: string | null;
  readonly actions: BatchStartActions;
}) {
  const titleId = useId();
  const dialog = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    dialog.current?.focus();
    input.current?.click();
  }, []);
  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    actions.onChoose([...event.dataTransfer.files]);
  };
  const onChange = (event: ChangeEvent<HTMLInputElement>) => {
    const files = [...(event.currentTarget.files ?? [])];
    // Cleared, so choosing the same file again, as after fixing it, is a change too.
    event.currentTarget.value = "";
    actions.onChoose(files);
  };
  return (
    <div className="overlay">
      <div
        className="dialog batch-start"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        ref={dialog}
        onDragOver={(event) => event.preventDefault()}
        onDrop={onDrop}
      >
        <div className="dialog-head">
          <h2 id={titleId}>{START_BATCH_TITLE}</h2>
        </div>
        <div className="dialog-body">
          <label className="field chooser">
            <span className="field-label">{CHOOSE_FILES_LABEL}</span>
            <input ref={input} type="file" multiple onChange={onChange} />
          </label>
          <p className="chosen" role="status">
            {wordChosen(chosen)}
          </p>
          {note === null ? null : (
            <p className="note" role="alert">
              {note}
            </p>
          )}
        </div>
        <div className="dialog-foot">
          <span className="hint">{START_BATCH_HINT}</span>
          <button
            type="button"
            className="btn btn-primary"
            disabled={chosen.kind !== "ready"}
            onClick={actions.onStart}
          >
            {START_LABEL}
          </button>
          <button type="button" className="btn" onClick={actions.onBack}>
            {BACK_LABEL}
          </button>
        </div>
      </div>
    </div>
  );
}
