import type {
  BatchSummary,
  DeleteBatch,
  DeleteReport,
  DeleteSession,
  MergeHold,
  ReleaseHold,
  ReportSummary,
  ResetConversation,
  StopBatch,
} from "../protocol";
import {
  DELETE_BATCH_TITLE,
  DELETE_BATCH_YES,
  STOP_NOW_TITLE,
  STOP_NOW_YES,
  wordDelete,
  wordStopNow,
} from "./batches";
import { wordKeyedTitle } from "./keys";
import { DELETE_REPORT_TITLE, DELETE_REPORT_YES } from "./reports";
import { DELETE_TITLE, DELETE_YES } from "./sessions";
import { PLANNER } from "./transcript";
import { joinInWords, wordByCount } from "./wording";

export const RESET_YES = "reset";

export const RELEASE_TITLE = "Release the merge hold?";

export const RELEASE_YES = "release";

export const CONFIRM_NO = "cancel";

export interface SessionSpot {
  readonly workspace: string;
  readonly session: string | null;
}

/** Deleting a session is sent from the sessions list's workspace, wherever the app is. */
export interface SessionDelete extends DeleteSession {
  readonly from: SessionSpot;
}

export type ConfirmCommand =
  | ResetConversation
  | ReleaseHold
  | StopBatch
  | DeleteBatch
  | DeleteReport
  | SessionDelete;

export interface Confirm {
  readonly title: string;
  readonly message: string;
  readonly yes: string;
  readonly command: ConfirmCommand;
}

export type ConfirmAsked = Pick<Confirm, "title" | "message" | "yes">;

export function resetTitle(role: string): string {
  return `Reset the ${role}?`;
}

export function resetMessage(role: string): string {
  const reread = role === PLANNER ? " with its role read again from .orbit/config.toml" : "";
  return `The ${role}'s conversation ends, and the next prompt starts a fresh one${reread}. Draft tasks stay.`;
}

export function confirmReset(role: string): Confirm {
  return {
    title: resetTitle(role),
    message: resetMessage(role),
    yes: RESET_YES,
    command: { type: "reset_conversation", agent: role },
  };
}

export function confirmRelease(holds: readonly MergeHold[]): Confirm {
  const sets = holds.filter((hold) => !hasFinding(hold)).map((hold) => hold.set);
  const lenses = holds.filter(hasFinding).map((hold) => hold.set);
  return {
    title: RELEASE_TITLE,
    message: `${wordUndone(sets, lenses)}.`,
    yes: RELEASE_YES,
    command: { type: "release_hold" },
  };
}

export function confirmStopNow(batch: BatchSummary): Confirm {
  return {
    title: STOP_NOW_TITLE,
    message: wordStopNow(batch),
    yes: STOP_NOW_YES,
    command: { type: "stop_batch", name: batch.name, mode: "now" },
  };
}

export function confirmDeleteBatch(name: string): Confirm {
  return {
    title: DELETE_BATCH_TITLE,
    message: wordDelete(name),
    yes: DELETE_BATCH_YES,
    command: { type: "delete_batch", name },
  };
}

export function confirmDeleteReport(report: ReportSummary): Confirm {
  return {
    title: DELETE_REPORT_TITLE,
    message: `Delete the report '${report.title}'? This can't be undone.`,
    yes: DELETE_REPORT_YES,
    command: { type: "delete_report", id: report.id },
  };
}

export function confirmDeleteSession(name: string, session: string, from: SessionSpot): Confirm {
  return {
    title: DELETE_TITLE,
    message: `Delete "${name}"? Its tasks and review state are gone for good.`,
    yes: DELETE_YES,
    command: { type: "delete_session", session_id: session, from },
  };
}

export function hasFinding(hold: MergeHold): boolean {
  return hold.finding !== null && hold.finding !== undefined;
}

export function wordUnpassed(sets: readonly string[]): string {
  const verb = wordByCount(sets.length, "hasn't", "haven't");
  return `${joinInWords(sets)} ${verb} passed`;
}

export function wordUnfixed(lenses: readonly string[]): string {
  if (lenses.length === 1) {
    return `the finding from ${lenses[0]} isn't fixed`;
  }
  return `the findings from ${joinInWords(lenses)} aren't fixed`;
}

export function wordUndone(sets: readonly string[], lenses: readonly string[] = []): string {
  const clauses = [
    ...(sets.length > 0 ? [wordUnpassed(sets)] : []),
    ...(lenses.length > 0 ? [wordUnfixed(lenses)] : []),
  ];
  return clauses.join(" and ");
}

export interface ConfirmNotice {
  readonly title: string;
  readonly message: string;
  readonly choices: readonly string[];
  readonly primary?: string;
}

export function findPrimaryChoice(notice: ConfirmNotice): string {
  return notice.primary ?? notice.choices[0] ?? "";
}

export function confirmHint(yes: string, no: string = CONFIRM_NO): string {
  return `y ${yes} · n/esc ${no}`;
}

/** Cancelling comes first, and so is focused, so `esc` and a stray `enter` cancel. */
export function noticeConfirm(confirm: ConfirmAsked): ConfirmNotice {
  return {
    title: confirm.title,
    message: wordKeyedTitle(confirm.message, confirmHint(confirm.yes)),
    choices: [CONFIRM_NO, confirm.yes],
    primary: confirm.yes,
  };
}

export const TAKE_OVER_TITLE = "The repository is free";

export const TAKE_OVER_MESSAGE =
  "The orbit that owned this repository has gone. Take over to run the work queued here and" +
  " what you run from now on; stay read-only to leave it for another orbit.";

export const TAKE_OVER_YES = "take over";

export const TAKE_OVER_NO = "stay read-only";

/** Staying read-only comes first, so `esc` and a stray `enter` keep it so. */
export const TAKE_OVER_NOTICE: ConfirmNotice = {
  title: TAKE_OVER_TITLE,
  message: wordKeyedTitle(TAKE_OVER_MESSAGE, confirmHint(TAKE_OVER_YES, TAKE_OVER_NO)),
  choices: [TAKE_OVER_NO, TAKE_OVER_YES],
  primary: TAKE_OVER_YES,
};
