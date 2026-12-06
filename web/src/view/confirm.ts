/**
 * The confirmations asked before a key's action, as `orbit.tui.view.confirm` words them, and the
 * modal each shows as.
 */

import type { MergeHold, ReleaseHold, ResetConversation } from "../protocol";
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

/** A modal: its `title`, its `message` and its `choices`, the first picked on escape. */
export interface ConfirmNotice {
  readonly title: string;
  readonly message: string;
  readonly choices: readonly string[];
}

/** The keys a confirmation shows: `y reset · n/esc cancel`. */
export function confirmHint(yes: string): string {
  return `y ${yes} · n/esc ${CONFIRM_NO}`;
}

/**
 * The modal `confirm` shows as: its title, its message with the keys it takes, and its choices,
 * cancelling first, so `esc` and a stray `enter` cancel.
 */
export function noticeConfirm(confirm: Confirm): ConfirmNotice {
  return {
    title: confirm.title,
    message: `${confirm.message} (${confirmHint(confirm.yes)})`,
    choices: [CONFIRM_NO, confirm.yes],
  };
}
