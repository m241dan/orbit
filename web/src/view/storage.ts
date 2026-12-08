/**
 * How a session halted because storage failed is shown, ported from `orbit.tui.view.storage`:
 * the halt's modal, and its banner over the composer naming the write that failed.
 */

/** The code of an error, or a refusal, saying the session is halted because storage failed. */
export const STORAGE_FAILED = "storage_failed";

export const HALT_TITLE = "Session stopped: storage failed";
export const HALT_HINT = "enter try again · esc close";
/** The label of the halt's button trying again. */
export const TRY_AGAIN_LABEL = "Try again";
/** The label of the halt's button closing it. */
export const CLOSE_HALT_LABEL = "Close";

/** The writes a halt's explanation names, as the halt's banner names them. */
const WRITES = ["event log", "session record", "review count"];

/**
 * The halt's banner over the composer while halted, naming the write that failed as the first
 * line of `explanation` names it, or storage when it names none.
 */
export function haltStatus(explanation: string): string {
  const [first = ""] = explanation.split("\n", 1);
  const failed = WRITES.find((write) => first.includes(write)) ?? "storage";
  return `Session stopped: ${failed} failed; see the transcript`;
}
