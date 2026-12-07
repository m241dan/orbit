import { useEffect, useId, useRef } from "react";
import type { BatchSummary } from "../protocol";
import {
  BATCH_BACK_LABEL,
  BATCH_BUTTONS,
  BATCH_HINT,
  BATCH_TITLE,
  type BatchAction,
  canAct,
  type Served,
  wordBatch,
  wordRepo,
} from "../view/batches";
import { useFocusFollowingHighlight } from "./rowFocus";

/** What the batch view's rows and buttons do: picking, highlighting, acting and going back. */
export interface BatchViewActions {
  readonly onPick: (index: number) => void;
  readonly onHighlight: (index: number) => void;
  readonly onAct: (act: BatchAction) => void;
  readonly onBack: () => void;
}

/** The batch view's buttons, in order: each act on the batch. */
const ACTS: readonly BatchAction[] = ["stop", "stop_now", "resume", "delete"];

/**
 * The batch view, a modal over the workspace picker titled `Batch`: `batch`'s own line, then a row
 * per repository, named by its workspace among `workspaces` once served, the row `highlighted`,
 * `note` under the list, the hint, and a button for each act on the batch, enabled only in the
 * states it applies to, and one going back. It takes the focus as it opens, so its keys, bound on
 * the page, work; focus follows the highlight while a row has it. A click on a row picks it, and
 * focus moving to one highlights it, through `actions`.
 */
export function BatchView({
  batch,
  workspaces,
  highlighted,
  note,
  actions,
}: {
  readonly batch: BatchSummary;
  readonly workspaces: readonly Served[];
  readonly highlighted: number;
  readonly note: string | null;
  readonly actions: BatchViewActions;
}) {
  const titleId = useId();
  const dialog = useRef<HTMLDivElement>(null);
  const list = useFocusFollowingHighlight(highlighted);
  useEffect(() => {
    dialog.current?.focus();
  }, []);
  const stages = batch.spec.stages ?? [];
  return (
    <div className="backdrop">
      <div
        className="modal picker"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        ref={dialog}
      >
        <h2 id={titleId}>{BATCH_TITLE}</h2>
        <p className="batch-title">{wordBatch(batch)}</p>
        <ul ref={list} className="rows" aria-label={BATCH_TITLE}>
          {batch.repos.map((progress, index) => (
            <li key={progress.repo}>
              <button
                type="button"
                className={index === highlighted ? "row highlighted" : "row"}
                aria-current={index === highlighted ? "true" : undefined}
                onClick={() => actions.onPick(index)}
                onFocus={() => actions.onHighlight(index)}
              >
                {wordRepo(progress, stages, workspaces)}
              </button>
            </li>
          ))}
        </ul>
        {note === null ? null : (
          <p className="note" role="alert">
            {note}
          </p>
        )}
        <div className="choices">
          <span className="hint">{BATCH_HINT}</span>
          {ACTS.map((act) => (
            <button
              key={act}
              type="button"
              disabled={!canAct(act, batch.state)}
              onClick={() => actions.onAct(act)}
            >
              {BATCH_BUTTONS[act]}
            </button>
          ))}
          <button type="button" onClick={actions.onBack}>
            {BATCH_BACK_LABEL}
          </button>
        </div>
      </div>
    </div>
  );
}
