/**
 * The confirmations asked before a key's action, as `orbit.tui.view.confirm` words them, and the
 * modal each shows as.
 */

import type { MergeHold, ReleaseHold, ResetConversation } from "../protocol";
import { wordKeyedTitle } from "./keys";
import { PLANNER } from "./transcript";

/** What `y` does in the reset's confirmation. */
export const RESET_YES = "reset";

/** The title asking before releasing the merge hold. */
export const RELEASE_TITLE = "Release the merge hold?";

/** What `y` does in the release's confirmation. */
export const RELEASE_YES = "release";

/** What `n` and `esc` do in a confirmation. */
export const CONFIRM_NO = "cancel";

/** A confirmation: its `title` and `message`, what `y` does (`yes`), and the `command` it sends. */
export interface Confirm {
  readonly title: string;
  readonly message: string;
  readonly yes: string;
  readonly command: ResetConversation | ReleaseHold;
}

/** What a confirmation's modal shows: its `title` and `message`, and what `y` does (`yes`). */
export type ConfirmAsked = Pick<Confirm, "title" | "message" | "yes">;

/** The title asking before resetting the conversational `role`: `Reset the planner?`. */
export function resetTitle(role: string): string {
  return `Reset the ${role}?`;
}

/**
 * What resetting the conversational `role` does, as the confirmation says: only the planner's role
 * is read again.
 */
export function resetMessage(role: string): string {
  const reread = role === PLANNER ? " with its role read again from .orbit/config.toml" : "";
  return `The ${role}'s conversation ends, and the next prompt starts a fresh one${reread}. Draft tasks stay.`;
}

/** The confirmation asked before resetting the conversational `role`. */
export function confirmReset(role: string): Confirm {
  return {
    title: resetTitle(role),
    message: resetMessage(role),
    yes: RESET_YES,
    command: { type: "reset_conversation", agent: role },
  };
}

/** The confirmation asked before releasing `holds`, naming the sets and findings they leave undone. */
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

/** Whether `hold` is a blocking finding's, not a set's. */
export function hasFinding(hold: MergeHold): boolean {
  return hold.finding !== null && hold.finding !== undefined;
}

/** `words` joined in English, as `a`, `a and b` or `a, b and c`; empty for none. */
export function joinInWords(words: readonly string[]): string {
  if (words.length <= 1) {
    return words.join("");
  }
  return `${words.slice(0, -1).join(", ")} and ${words.at(-1)}`;
}

/** That the `sets` haven't passed: `stress hasn't passed`, `stress and soak haven't passed`. */
export function wordUnpassed(sets: readonly string[]): string {
  const verb = sets.length === 1 ? "hasn't" : "haven't";
  return `${joinInWords(sets)} ${verb} passed`;
}

/**
 * That the findings the `lenses` raised aren't fixed: `the finding from bugs-reviewer isn't
 * fixed`, `the findings from bugs-reviewer and security-reviewer aren't fixed`.
 */
export function wordUnfixed(lenses: readonly string[]): string {
  if (lenses.length === 1) {
    return `the finding from ${lenses[0]} isn't fixed`;
  }
  return `the findings from ${joinInWords(lenses)} aren't fixed`;
}

/**
 * What releasing the holds on merges of the `sets` and of the findings the `lenses` raised leaves
 * undone: `wordUnpassed`, `wordUnfixed`, or both joined with `and`.
 */
export function wordUndone(sets: readonly string[], lenses: readonly string[] = []): string {
  const clauses = [
    ...(sets.length > 0 ? [wordUnpassed(sets)] : []),
    ...(lenses.length > 0 ? [wordUnfixed(lenses)] : []),
  ];
  return clauses.join(" and ");
}

/**
 * A modal: its `title`, its `message` and its `choices`, the first picked on escape, and the
 * choice it shows as the `primary` one, if not its first.
 */
export interface ConfirmNotice {
  readonly title: string;
  readonly message: string;
  readonly choices: readonly string[];
  readonly primary?: string;
}

/** The choice `notice` shows as the primary one: its `primary`, else its first, else "". */
export function findPrimaryChoice(notice: ConfirmNotice): string {
  return notice.primary ?? notice.choices[0] ?? "";
}

/** The keys a confirmation shows, `no` cancelling unless it says otherwise: `y reset · n/esc cancel`. */
export function confirmHint(yes: string, no: string = CONFIRM_NO): string {
  return `y ${yes} · n/esc ${no}`;
}

/**
 * The modal `confirm` shows as: its title, its message with the keys it takes, and its choices,
 * cancelling first and focused, so `esc` and a stray `enter` cancel, what `y` does the primary one.
 */
export function noticeConfirm(confirm: ConfirmAsked): ConfirmNotice {
  return {
    title: confirm.title,
    message: wordKeyedTitle(confirm.message, confirmHint(confirm.yes)),
    choices: [CONFIRM_NO, confirm.yes],
    primary: confirm.yes,
  };
}

/** The title of the offer of a freed repository. */
export const TAKE_OVER_TITLE = "The repository is free";

/** What the offer of a freed repository says. */
export const TAKE_OVER_MESSAGE =
  "The orbit that owned this repository has gone. Take over to run the work queued here and" +
  " what you run from now on; stay read-only to leave it for another orbit.";

/** What `y` does in the offer of a freed repository. */
export const TAKE_OVER_YES = "take over";

/** What `n` and `esc` do in the offer of a freed repository. */
export const TAKE_OVER_NO = "stay read-only";

/**
 * The modal offering a freed repository, as `orbit.tui.takeover` asks it: staying read-only
 * first, so `esc` and a stray `enter` keep it so, taking over the primary one.
 */
export const TAKE_OVER_NOTICE: ConfirmNotice = {
  title: TAKE_OVER_TITLE,
  message: wordKeyedTitle(TAKE_OVER_MESSAGE, confirmHint(TAKE_OVER_YES, TAKE_OVER_NO)),
  choices: [TAKE_OVER_NO, TAKE_OVER_YES],
  primary: TAKE_OVER_YES,
};
