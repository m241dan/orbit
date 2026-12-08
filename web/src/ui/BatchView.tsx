import { useEffect, useRef } from "react";
import { BATCH_ACT_KEYS, BATCH_BACK_KEY } from "../control/batch";
import type { BatchSummary, RepoProgress, StageSpec } from "../protocol";
import {
  BATCH_BACK_LABEL,
  BATCH_BUTTONS,
  BATCH_HINT,
  BATCH_TITLE,
  BATCH_TONES,
  type BatchAction,
  canAct,
  countDone,
  DONE_LABEL,
  findRepoLook,
  listBatchCounts,
  nameRepo,
  OPEN_SESSION_LABEL,
  REPO_COLUMNS,
  type Served,
  wordBatch,
  wordPhase,
  wordRepoState,
  wordStage,
} from "../view/batches";
import { listBatchParts } from "../view/nav";
import { Kbd, wordKeyedTitle } from "./Kbd";
import { Icon } from "./NavLists";
import { useFocusFollowingHighlight } from "./rowFocus";
import { StatusIcon } from "./StatusIcon";

/** What the batch view's rows and buttons do: picking, highlighting, acting and going back. */
export interface BatchViewActions {
  readonly onPick: (index: number) => void;
  readonly onHighlight: (index: number) => void;
  readonly onAct: (act: BatchAction) => void;
  readonly onBack: () => void;
}

/** The batch view's buttons, in order: each act on the batch, with the key doing it. */
const ACTS: readonly (readonly [BatchAction, string])[] = (
  ["stop", "stop_now", "resume", "delete"] as const
).map((act) => [act, BATCH_ACT_KEYS[act]]);

/**
 * The batch view, a page filling the centre column, a dialog named `Batch`: `batch`'s name, state
 * and line, a button for each act on the batch, enabled only in the states it applies to, with
 * its key, and one going back; then its counts, a bar of its repositories by state, and a table
 * row per repository, named by its workspace among `workspaces` once served, each with a button
 * opening its batch session, the row `highlighted`; `note` under the table, and the hint. It takes
 * the focus as it opens, so its keys, bound on the page, work; focus follows the highlight while a
 * row's button has it. A click on a row's button picks it, and focus moving to one highlights it,
 * through `actions`.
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
  const page = useRef<HTMLElement>(null);
  useEffect(() => {
    page.current?.focus();
  }, []);
  return (
    <section
      className="page"
      role="dialog"
      aria-modal="true"
      aria-label={BATCH_TITLE}
      tabIndex={-1}
      ref={page}
    >
      <BatchHead batch={batch} actions={actions} />
      <div className="page-body">
        <BatchCounts batch={batch} />
        <div className="progress batch-progress" aria-hidden="true">
          {listBatchParts(batch).map((part) => (
            <span
              key={part.tone}
              className={`part-${part.tone}`}
              style={{ width: `${part.share}%` }}
            />
          ))}
        </div>
        <RepoTable
          batch={batch}
          workspaces={workspaces}
          highlighted={highlighted}
          actions={actions}
        />
        {note === null ? null : (
          <p className="note" role="alert">
            {note}
          </p>
        )}
        <p className="hint">{BATCH_HINT}</p>
      </div>
    </section>
  );
}

/** The batch page's head: `batch`'s name, state and line, and its buttons, doing what `actions` says. */
function BatchHead({
  batch,
  actions,
}: {
  readonly batch: BatchSummary;
  readonly actions: BatchViewActions;
}) {
  return (
    <header className="topbar page-head">
      <Icon path="M12 3l9 5-9 5-9-5zM3 13l9 5 9-5" />
      <h2>{batch.name}</h2>
      <span className={`pill ${BATCH_TONES[batch.state]}`}>
        <span className="dot" />
        {batch.state}
      </span>
      <span className="page-sub batch-title">{wordBatch(batch)}</span>
      <span className="spacer" />
      {ACTS.map(([act, key]) => (
        <button
          key={act}
          type="button"
          className={act === "delete" ? "btn btn-danger" : "btn"}
          title={wordKeyedTitle(BATCH_BUTTONS[act], key)}
          disabled={!canAct(act, batch.state)}
          onClick={() => actions.onAct(act)}
        >
          {BATCH_BUTTONS[act]}
          <Kbd name={key} />
        </button>
      ))}
      <button
        type="button"
        className="btn"
        title={wordKeyedTitle(BATCH_BACK_LABEL, BATCH_BACK_KEY)}
        onClick={actions.onBack}
      >
        {BATCH_BACK_LABEL}
        <Kbd name={BATCH_BACK_KEY} />
      </button>
    </header>
  );
}

/** The counts of `batch`'s repositories, a card each: those done of all, then by state. */
function BatchCounts({ batch }: { readonly batch: BatchSummary }) {
  return (
    <ul className="batch-counts">
      <li className="card batch-count">
        <span className="count-label">{DONE_LABEL}</span>
        <span className="count-value">
          {countDone(batch)}
          <span className="count-of"> / {batch.repos.length}</span>
        </span>
      </li>
      {listBatchCounts(batch).map(({ label, count, tone }) => (
        <li key={label} className="card batch-count">
          <span className="count-label">{label}</span>
          <span className={`count-value count-${tone}`}>{count}</span>
        </li>
      ))}
    </ul>
  );
}

/**
 * The table of `batch`'s repositories, named among `workspaces`, the row `highlighted`, focus
 * following it while a row's button has it; each row's button picks it, through `actions`.
 */
function RepoTable({
  batch,
  workspaces,
  highlighted,
  actions,
}: {
  readonly batch: BatchSummary;
  readonly workspaces: readonly Served[];
  readonly highlighted: number;
  readonly actions: BatchViewActions;
}) {
  const body = useFocusFollowingHighlight<HTMLTableSectionElement>(highlighted);
  const stages = batch.spec.stages ?? [];
  return (
    <div className="card table-card">
      <table className="table" aria-label={BATCH_TITLE}>
        <thead>
          <tr>
            {REPO_COLUMNS.map((column) => (
              <th key={column}>{column}</th>
            ))}
            <th />
          </tr>
        </thead>
        <tbody ref={body}>
          {batch.repos.map((progress, index) => (
            <RepoRow
              key={progress.repo}
              progress={progress}
              stages={stages}
              name={nameRepo(progress, workspaces)}
              highlighted={index === highlighted}
              onPick={() => actions.onPick(index)}
              onHighlight={() => actions.onHighlight(index)}
            />
          ))}
        </tbody>
      </table>
    </div>
  );
}

/**
 * The table row of the repository `name` as `progress` says, in a batch with `stages`, tinted
 * while `highlighted`, its button calling `onPick` on a click and `onHighlight` as it takes focus.
 */
function RepoRow({
  progress,
  stages,
  name,
  highlighted,
  onPick,
  onHighlight,
}: {
  readonly progress: RepoProgress;
  readonly stages: readonly StageSpec[];
  readonly name: string;
  readonly highlighted: boolean;
  readonly onPick: () => void;
  readonly onHighlight: () => void;
}) {
  return (
    <tr className={highlighted ? "highlighted" : undefined}>
      <td className="mono">{name}</td>
      <td>{wordStage(progress.stage, stages)}</td>
      <td>
        <span className="repo-state">
          <StatusIcon status={findRepoLook(progress.state)} />
          {wordRepoState(progress)}
        </span>
      </td>
      <td>{wordPhase(progress)}</td>
      <td className="open-cell">
        <button
          type="button"
          className="btn btn-sm row"
          aria-current={highlighted ? "true" : undefined}
          onClick={onPick}
          onFocus={onHighlight}
        >
          {OPEN_SESSION_LABEL}
        </button>
      </td>
    </tr>
  );
}
