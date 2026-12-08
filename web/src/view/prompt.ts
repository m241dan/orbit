/**
 * The prompt's words and shape, as `orbit.tui.view.prompt`, `seats` and `transcript` say them:
 * whom it talks to, its title and placeholder, the warning when that role is busy, and how many
 * lines it shows.
 */

import type { AgentEntry } from "../protocol";
import { conversationLanes } from "./tabs";
import { PLANNER } from "./transcript";

/** The planner's label until the workspace lists it, as the backend always has one. */
export const PLANNER_LABEL = "Planner";

/** The prompt's mark while another orbit owns the repository. */
export const READ_ONLY_MARK = "read-only";

/** The label of the recipient chip, which talks to the next conversational role. */
export const RECIPIENT_LABEL = "Next conversation";

/** The label of the composer's send button. */
export const SEND_LABEL = "Send";

/** The most lines the prompt grows to before it scrolls. */
export const PROMPT_MAX_ROWS = 8;

/** A conversational role the prompt can talk to, by `name`, shown as `label`, answering in `lane`. */
export interface Seat {
  readonly name: string;
  readonly label: string;
  readonly lane: string;
}

/**
 * The seat the prompt talks to among the workspace's `agents`: that of the role whose tab, keyed
 * `shown`, is shown, if it's conversational, else the planner's.
 */
export function findSeat(agents: readonly AgentEntry[], shown: string | null): Seat {
  const lanes = conversationLanes(agents);
  const name = shown !== null && Object.hasOwn(lanes, shown) ? shown : PLANNER;
  const label = findLabel(agents, name) ?? PLANNER_LABEL;
  return { name, label, lane: lanes[name] as string };
}

/** The label of the role `name` among `agents`; none if they don't list it. */
export function findLabel(agents: readonly AgentEntry[], name: string): string | null {
  return agents.find((agent) => agent.name === name)?.label ?? null;
}

/**
 * What the empty prompt says while it talks to the role labelled `label`, as the TUI's
 * `prompt_placeholder` says it, the session viewed read-only or not.
 */
export function promptPlaceholder(label: string): string {
  return `Press i to talk to ${label}, esc to stop typing`;
}

/**
 * The prompt's title, naming the conversational `role` it talks to, whether that's `busy` and
 * whether another orbit owns the repository, `readOnly`: `Prompt · planner · busy`.
 */
export function promptTitle(role: string, busy: boolean, readOnly: boolean): string {
  const marks = [...(busy ? ["busy"] : []), ...(readOnly ? [READ_ONLY_MARK] : [])];
  return ["Prompt", role, ...marks].join(" · ");
}

/**
 * The warning when the user sends to the role labelled `label` while its lane is busy, naming
 * the role labelled `answering`, the one answering there, or else that role: `planner is busy`.
 */
export function busyNote(label: string, answering: string | null): string {
  return `${answering ?? label} is busy`;
}

/**
 * What sending the prompt does: nothing, a warning `note` by the prompt, or a message of `text`
 * to the role named `agent`, answering in `lane`.
 */
export type Submission =
  | { readonly kind: "none" }
  | { readonly kind: "warn"; readonly note: string }
  | {
      readonly kind: "send";
      readonly agent: string;
      readonly lane: string;
      readonly text: string;
    };

/**
 * The prompt as it's sent: its `text`, the `seat` it talks to, whether the session's viewed
 * `readOnly`, whether the seat's lane is `busy`, and the label of the role `answering` there, if
 * it's known.
 */
export interface Sending {
  readonly text: string;
  readonly seat: Seat;
  readonly readOnly: boolean;
  readonly busy: boolean;
  readonly answering: string | null;
}

/**
 * What sending the prompt as `sending` says does: nothing for blank text or a session viewed
 * read-only, a warning naming the role answering while the seat's lane is busy, else the text,
 * trimmed, to the seat's role.
 */
export function buildSubmission(sending: Sending): Submission {
  const text = sending.text.trim();
  if (text === "" || sending.readOnly) {
    return { kind: "none" };
  }
  const { seat } = sending;
  return sending.busy
    ? { kind: "warn", note: busyNote(seat.label, sending.answering) }
    : { kind: "send", agent: seat.name, lane: seat.lane, text };
}

/** How many lines the prompt shows for `text`: one per line it holds, from one up to eight. */
export function promptRows(text: string): number {
  return Math.min(text.split("\n").length, PROMPT_MAX_ROWS);
}
