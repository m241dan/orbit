import { type KeyboardEvent, useRef } from "react";
import { BATCH_ACT_KEYS, BATCH_BACK_KEY } from "../control/batch";
import type { BatchSummary, RepoProgress, StageSpec } from "../protocol";
import {
  BATCH_BACK_LABEL,
  BATCH_BUTTONS,
  BATCH_TITLE,
  BATCH_TONES,
  type BatchAction,
  CHIPS_LABEL,
  canAct,
  countDone,
  DONE_LABEL,
  FILTER_LABEL,
  FILTER_PLACEHOLDER,
  findBatchSession,
  findRepoLook,
  listBatchCounts,
  listRepoChips,
  NO_SESSION_LABEL,
  nameRepo,
  OPEN_SESSION_LABEL,
  REPO_COLUMNS,
  REPO_TONES,
  type RepoChip,
  type RepoFilter,
  type Served,
  wordBatchMeta,
  wordNoMatch,
  wordRepoDetail,
  wordStage,
} from "../view/batches";
import { wordKeyedTitle } from "../view/keys";
import { listBatchParts } from "../view/nav";
import { Dialog } from "./Dialog";
import { Icon } from "./Icon";
import { Kbd } from "./Kbd";
import { useFocusFollowingHighlight } from "./rowFocus";
import { StatusIcon } from "./StatusIcon";

interface BatchViewActions {
  readonly onPick: (index: number) => void;
  readonly onHighlight: (index: number) => void;
  readonly onChip: (chip: RepoChip) => void;
  readonly onFilter: (text: string) => void;
  readonly onAct: (act: BatchAction) => void;
  readonly onBack: () => void;
}

const ACTS: readonly (readonly [BatchAction, string])[] = (
  ["stop", "stop_now", "resume", "delete"] as const
).map((act) => [act, BATCH_ACT_KEYS[act]]);

/**
 * Takes the focus as it opens, so its keys, bound on the page, work; focus follows the highlight
 * while a row's button has it, and `esc` in the filter box hands it back to the page.
 */
export function BatchView({
  batch,
  rows,
  filter,
  workspaces,
  highlighted,
  note,
  actions,
}: {
  readonly batch: BatchSummary;
  readonly rows: readonly RepoProgress[];
  readonly filter: RepoFilter;
  readonly workspaces: readonly Served[];
  readonly highlighted: number;
  readonly note: string | null;
  readonly actions: BatchViewActions;
}) {
  const page = useRef<HTMLElement>(null);
  return (
    <Dialog
      frame="page"
      tag="section"
      className="page"
      label={BATCH_TITLE}
      focusing="self"
      ref={page}
    >
      {() => (
        <>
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
            <RepoFilters
              batch={batch}
              filter={filter}
              actions={actions}
              onLeave={() => page.current?.focus()}
            />
            <RepoTable
              batch={batch}
              rows={rows}
              workspaces={workspaces}
              highlighted={highlighted}
              actions={actions}
            />
            {note === null ? null : (
              <p className="note" role="alert">
                {note}
              </p>
            )}
          </div>
        </>
      )}
    </Dialog>
  );
}

function BatchHead({
  batch,
  actions,
}: {
  readonly batch: BatchSummary;
  readonly actions: BatchViewActions;
}) {
  return (
    <header className="topbar page-head">
      <Icon name="BATCH" />
      <h2>{batch.name}</h2>
      <span className={`pill ${BATCH_TONES[batch.state]}`}>
        <span className="dot" />
        {batch.state}
      </span>
      <span className="page-sub batch-meta">{wordBatchMeta(batch)}</span>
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

function RepoFilters({
  batch,
  filter,
  actions,
  onLeave,
}: {
  readonly batch: BatchSummary;
  readonly filter: RepoFilter;
  readonly actions: BatchViewActions;
  readonly onLeave: () => void;
}) {
  const leave = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Escape") {
      event.preventDefault();
      onLeave();
    }
  };
  return (
    <div className="repo-filters">
      <fieldset className="segmented repo-chips" aria-label={CHIPS_LABEL}>
        {listRepoChips(batch).map(({ chip, label, count }) => (
          <button
            key={chip}
            type="button"
            aria-pressed={chip === filter.chip}
            onClick={() => actions.onChip(chip)}
          >
            {label} {count}
          </button>
        ))}
      </fieldset>
      <span className="spacer" />
      <input
        className="input repo-filter"
        type="text"
        aria-label={FILTER_LABEL}
        placeholder={FILTER_PLACEHOLDER}
        value={filter.text}
        onChange={(event) => actions.onFilter(event.target.value)}
        onKeyDown={leave}
      />
    </div>
  );
}

function RepoTable({
  batch,
  rows,
  workspaces,
  highlighted,
  actions,
}: {
  readonly batch: BatchSummary;
  readonly rows: readonly RepoProgress[];
  readonly workspaces: readonly Served[];
  readonly highlighted: number;
  readonly actions: BatchViewActions;
}) {
  const body = useFocusFollowingHighlight<HTMLTableSectionElement>(highlighted);
  const stages = batch.spec.stages ?? [];
  const empty = wordNoMatch(rows);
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
          {empty === null ? null : (
            <tr>
              <td className="no-match" colSpan={REPO_COLUMNS.length + 1}>
                {empty}
              </td>
            </tr>
          )}
          {rows.map((progress, index) => (
            <RepoRow
              key={progress.repo}
              progress={progress}
              stages={stages}
              name={nameRepo(progress, workspaces)}
              started={findBatchSession(progress, batch.name, workspaces) !== null}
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

function RepoRow({
  progress,
  stages,
  name,
  started,
  highlighted,
  onPick,
  onHighlight,
}: {
  readonly progress: RepoProgress;
  readonly stages: readonly StageSpec[];
  readonly name: string;
  readonly started: boolean;
  readonly highlighted: boolean;
  readonly onPick: () => void;
  readonly onHighlight: () => void;
}) {
  const detail = wordRepoDetail(progress);
  return (
    <tr className={highlighted ? "highlighted" : undefined}>
      <td>
        <span className="repo-name">
          <StatusIcon status={findRepoLook(progress.state)} />
          <span className="mono">{name}</span>
        </span>
      </td>
      <td>{wordStage(progress.stage, stages)}</td>
      <td>
        <span className="repo-state">
          <span className={`pill ${REPO_TONES[progress.state]}`}>{progress.state}</span>
          {detail === "" ? null : (
            <>
              {" "}
              <span className="repo-detail">{detail}</span>
            </>
          )}
        </span>
      </td>
      <td className="open-cell">
        {started ? (
          <button
            type="button"
            className="btn btn-sm open-session"
            aria-current={highlighted ? "true" : undefined}
            onClick={onPick}
            onFocus={onHighlight}
          >
            {OPEN_SESSION_LABEL}
          </button>
        ) : (
          <span className="no-session">{NO_SESSION_LABEL}</span>
        )}
      </td>
    </tr>
  );
}
