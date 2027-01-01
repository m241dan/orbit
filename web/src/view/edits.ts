import type { TaskState } from "../protocol";
import { ACTIVE_STATUSES, findStatus } from "./tasks";

const BUSY = "busy";

const INVALID = "invalid";

interface EditRefusal {
  readonly code: string;
  readonly message: string;
}

function isOrbitReview(state: TaskState): boolean {
  return state.queued_as === "review";
}

/**
 * Mirrors `orbit.protocol.edits`, which the backend refuses by: keep the same checks, in the
 * same order, with the same codes and messages, as both sides' tests over `edits.cases.json` hold.
 */
export function findEditRefusal(state: TaskState): EditRefusal | null {
  if (ACTIVE_STATUSES.has(findStatus(state))) {
    return { code: BUSY, message: `Task ${quoteId(state.id)} can't be edited while it runs.` };
  }
  if (isOrbitReview(state)) {
    return { code: INVALID, message: "Reviews can't be edited; remove it instead." };
  }
  return null;
}

function quoteId(id: string): string {
  const escaped = id.replaceAll("\\", "\\\\");
  if (id.includes("'") && !id.includes('"')) {
    return `"${escaped}"`;
  }
  return `'${escaped.replaceAll("'", "\\'")}'`;
}
