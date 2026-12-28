import { type ReactNode, useState } from "react";
import { OPEN_SPENDING_KEY } from "../control/spending-keys";
import type { Clock } from "../link/clock";
import { MAX_ANSWER_CHARACTERS } from "../link/scenarios";
import type { UsageChanged } from "../protocol";
import { wordKeyedTitle } from "../view/keys";
import { type LimitRow, readUsage, USAGE_TITLE, type UsageColour } from "../view/limits";
import {
  HOLDS_LABEL,
  type HoldLine,
  listStepLines,
  MERGE_HOLDS_TITLE,
  NO_HOLDS_NOTE,
  NO_STEPS_NOTE,
  outputTail,
  PIPELINE_LABEL,
  STEPS_LABEL,
  type StepLine,
  VERIFICATION_HEAD,
  VERIFICATION_TITLE,
  type Verification,
  WAITING_TO_MERGE_TITLE,
} from "../view/panels";
import {
  ANSWER_LABEL,
  APPROVE_ALL_LABEL,
  APPROVE_LABEL,
  canApproveAll,
  canSendAnswer,
  SCENARIO_ROWS_LABEL,
  SCENARIOS_TITLE,
  type ScenarioRow,
  wordAnswerLabel,
} from "../view/scenarios";
import { OPEN_SPENDING_LABEL } from "../view/spend";
import type { TitledTask } from "../view/tasks";
import type { StageCount } from "../view/taskTabs";
import { Kbd } from "./Kbd";
import { StatusIcon } from "./StatusIcon";
import { useTicking } from "./ticking";

const TICK_MS = 1000;

/** Read again each minute, as the day the reset times name may change. */
const USAGE_TICK_MS = 60_000;

export function VerificationPanel({
  verification,
  run,
  clock,
}: {
  readonly verification: Verification;
  readonly run: string;
  readonly clock: Clock;
}) {
  useTicking(clock, verification.running !== null, TICK_MS);
  const lines = listStepLines(verification, clock.now());
  const output = outputTail(verification.output);
  const { title } = verification;
  const empty = title === "" && lines.length === 0 && output.length === 0;
  return (
    <Panel
      title={VERIFICATION_HEAD}
      label={VERIFICATION_TITLE}
      className="verification"
      head={run === "" ? null : <span className="sub">{run}</span>}
    >
      {empty ? <p className="panel-note">{NO_STEPS_NOTE}</p> : null}
      <StepLines lines={lines} />
      {output.length === 0 ? null : (
        <pre className="output">
          <code>{output.join("\n")}</code>
        </pre>
      )}
    </Panel>
  );
}

export function PipelinePanel({ stages }: { readonly stages: readonly StageCount[] }) {
  return (
    <section className="card" aria-label={PIPELINE_LABEL}>
      <ul className="pipeline">
        {stages.map(({ label, count, tone }) => (
          <li key={label} className={`pipe-stage${tone === "active" ? " active" : ""}`}>
            <span className="n">{count}</span> <span className="l">{label}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function MergeHoldsPanel({
  holds,
  waiting,
}: {
  readonly holds: readonly HoldLine[];
  readonly waiting: readonly TitledTask[];
}) {
  return (
    <Panel title={MERGE_HOLDS_TITLE} className="merge-holds">
      {holds.length === 0 ? (
        <p className="panel-note">{NO_HOLDS_NOTE}</p>
      ) : (
        <ul className="holds" aria-label={HOLDS_LABEL}>
          {holds.map((hold) => (
            <li key={`${hold.set}:${hold.finding ?? ""}`} className="hold">
              <span className="hold-set">{hold.set}</span> {hold.reason}{" "}
              <span className="hold-commit">{hold.commit}</span>
              {hold.finding === null ? null : <div className="hold-finding">{hold.finding}</div>}
            </li>
          ))}
        </ul>
      )}
      <WaitingLines waiting={waiting} />
    </Panel>
  );
}

function WaitingLines({ waiting }: { readonly waiting: readonly TitledTask[] }) {
  if (waiting.length === 0) {
    return null;
  }
  return (
    <>
      <h3 className="merging-head">{WAITING_TO_MERGE_TITLE}</h3>
      <ol className="merging" aria-label={WAITING_TO_MERGE_TITLE}>
        {waiting.map((line) => (
          <li key={line.id}>
            <span className="tid">{line.id}</span> {line.title}
          </li>
        ))}
      </ol>
    </>
  );
}

export interface ScenariosShown {
  readonly rows: readonly ScenarioRow[];
  readonly drafts: readonly number[];
  readonly count: string | null;
  readonly enabled: boolean;
}

export function ScenariosPanel({
  shown,
  onApprove,
  onAnswer,
}: {
  readonly shown: ScenariosShown;
  readonly onApprove: (ids: readonly number[]) => void;
  readonly onAnswer: (id: number, text: string) => void;
}) {
  const { rows, drafts, count, enabled } = shown;
  if (rows.length === 0) {
    return null;
  }
  return (
    <Panel
      title={SCENARIOS_TITLE}
      className="scenarios"
      head={
        <>
          {count === null ? null : <span className="sub">{count}</span>}
          {canApproveAll(drafts) ? (
            <button
              type="button"
              className="btn btn-sm"
              disabled={!enabled}
              onClick={() => onApprove(drafts)}
            >
              {APPROVE_ALL_LABEL}
            </button>
          ) : null}
        </>
      }
    >
      <ul className="scenario-rows" aria-label={SCENARIO_ROWS_LABEL}>
        {rows.map((row) => (
          <li key={row.id} className="scenario">
            <span className="scenario-label">{row.label}</span>
            <span className="scenario-title" title={row.tooltip}>
              {row.title}
            </span>
            <span className={`scenario-state${row.tone === null ? "" : ` tone-${row.tone}`}`}>
              {row.state}
            </span>
            {row.waitsForApproval ? (
              <button
                type="button"
                className="btn btn-sm"
                disabled={!enabled}
                onClick={() => onApprove([row.id])}
              >
                {APPROVE_LABEL}
              </button>
            ) : null}
            {row.question === null ? null : (
              <ScenarioQuestion
                id={row.id}
                question={row.question}
                enabled={enabled}
                onAnswer={onAnswer}
              />
            )}
          </li>
        ))}
      </ul>
    </Panel>
  );
}

function ScenarioQuestion({
  id,
  question,
  enabled,
  onAnswer,
}: {
  readonly id: number;
  readonly question: string;
  readonly enabled: boolean;
  readonly onAnswer: (id: number, text: string) => void;
}) {
  const [text, setText] = useState("");
  const send = (): void => {
    onAnswer(id, text);
    setText("");
  };
  return (
    <div className="scenario-question">
      <p className="scenario-question-text">{question}</p>
      <input
        type="text"
        className="input scenario-answer"
        aria-label={wordAnswerLabel(id)}
        maxLength={MAX_ANSWER_CHARACTERS}
        value={text}
        disabled={!enabled}
        onChange={(event) => setText(event.target.value)}
      />
      <button
        type="button"
        className="btn btn-sm"
        disabled={!enabled || !canSendAnswer(text)}
        onClick={send}
      >
        {ANSWER_LABEL}
      </button>
    </div>
  );
}

export function UsagePanel({
  report,
  clock,
  onSpending,
}: {
  readonly report: UsageChanged | null;
  readonly clock: Clock;
  readonly onSpending: (() => void) | null;
}) {
  useTicking(clock, report !== null, USAGE_TICK_MS);
  if (report === null) {
    return null;
  }
  const { rows, status } = readUsage(report, clock.now());
  return (
    <Panel title={USAGE_TITLE} className="usage" head={<SpendingButton onSpending={onSpending} />}>
      {rows.map((row) => (
        <Limit key={row.label} row={row} />
      ))}
      {status === "" ? null : <p className="panel-note usage-status">{status}</p>}
    </Panel>
  );
}

function SpendingButton({ onSpending }: { readonly onSpending: (() => void) | null }) {
  if (onSpending === null) {
    return null;
  }
  return (
    <button
      type="button"
      className="btn btn-sm"
      title={wordKeyedTitle(OPEN_SPENDING_LABEL, OPEN_SPENDING_KEY)}
      onClick={onSpending}
    >
      {OPEN_SPENDING_LABEL}
      <Kbd name={OPEN_SPENDING_KEY} />
    </button>
  );
}

const METER_FILLS: Readonly<Record<UsageColour, string>> = {
  green: "meter-fill",
  amber: "meter-fill warn",
  red: "meter-fill error",
};

function Limit({ row }: { readonly row: LimitRow }) {
  return (
    <div className={`meter${row.stale ? " stale" : ""}`}>
      <div className="meter-label">
        <span className="usage-header">
          <b>{row.label}</b> {row.used}
        </span>
        {row.resets === "" ? null : <span>{row.resets}</span>}
      </div>
      <div className="meter-track" aria-hidden="true">
        <div className={METER_FILLS[row.colour]} style={{ width: `${row.percent}%` }} />
      </div>
    </div>
  );
}

function StepLines({ lines }: { readonly lines: readonly StepLine[] }) {
  if (lines.length === 0) {
    return null;
  }
  return (
    <ul className="steps" aria-label={STEPS_LABEL}>
      {lines.map((line, index) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: steps are told apart by their place.
        <li key={index} className="step">
          <StatusIcon status={line.status} />
          {line.name}
          {line.duration === null ? null : (
            <>
              {" "}
              <span className="dur">{line.duration}</span>
            </>
          )}
        </li>
      ))}
    </ul>
  );
}

function Panel({
  title,
  label = title,
  className,
  children,
  head,
}: {
  readonly title: string;
  readonly label?: string;
  readonly className: string;
  readonly children: ReactNode;
  readonly head?: ReactNode;
}) {
  return (
    <section className={`card ${className}`} aria-label={label}>
      <div className="card-head">
        <h2>{title}</h2>
        {head}
      </div>
      <div className="card-body">{children}</div>
    </section>
  );
}
