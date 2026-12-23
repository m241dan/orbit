export const STORAGE_FAILED = "storage_failed";

export const HALT_TITLE = "Session stopped: storage failed";
export const HALT_HINT = "enter try again · esc close";
export const TRY_AGAIN_LABEL = "Try again";
export const CLOSE_HALT_LABEL = "Close";

const WRITES = ["event log", "session record", "review count"];

export function haltStatus(explanation: string): string {
  const [first = ""] = explanation.split("\n", 1);
  const failed = WRITES.find((write) => first.includes(write)) ?? "storage";
  return `Session stopped: ${failed} failed; see the transcript`;
}
