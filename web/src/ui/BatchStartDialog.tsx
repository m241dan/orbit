import { type ChangeEvent, type DragEvent, useEffect, useRef } from "react";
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
import { takeChosenFiles } from "./chosenFiles";
import { Dialog } from "./Dialog";

export interface BatchStartActions {
  readonly onChoose: (files: readonly PickedFile[]) => void;
  readonly onStart: () => void;
  readonly onBack: () => void;
}

/** Takes the focus as it opens, so its keys, bound on the page, work. */
export function BatchStartDialog({
  chosen,
  note,
  actions,
}: {
  readonly chosen: ChosenBatch;
  readonly note: string | null;
  readonly actions: BatchStartActions;
}) {
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    input.current?.click();
  }, []);
  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    actions.onChoose([...event.dataTransfer.files]);
  };
  const onChange = (event: ChangeEvent<HTMLInputElement>) => {
    const files = takeChosenFiles(event.currentTarget);
    actions.onChoose(files);
  };
  return (
    <Dialog
      className="batch-start"
      focusing="self"
      onDragOver={(event) => event.preventDefault()}
      onDrop={onDrop}
    >
      {(titleId) => (
        <>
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
        </>
      )}
    </Dialog>
  );
}
