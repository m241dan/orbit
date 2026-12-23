import type { AgentEntry } from "../protocol";
import type { PromptFile } from "./attachments";
import { conversationLanes } from "./tabs";
import { PLANNER } from "./transcript";

export const PLANNER_LABEL = "Planner";

export const READ_ONLY_MARK = "read-only";

export const RECIPIENT_LABEL = "Next conversation";

export const SEND_LABEL = "Send";

export interface Seat {
  readonly name: string;
  readonly label: string;
  readonly lane: string;
}

export function findSeat(agents: readonly AgentEntry[], shown: string | null): Seat {
  const lanes = conversationLanes(agents);
  const name = shown !== null && Object.hasOwn(lanes, shown) ? shown : PLANNER;
  const label = findLabel(agents, name) ?? PLANNER_LABEL;
  return { name, label, lane: lanes[name] as string };
}

export function findLabel(agents: readonly AgentEntry[], name: string): string | null {
  return agents.find((agent) => agent.name === name)?.label ?? null;
}

export function promptPlaceholder(label: string): string {
  return `Press i to talk to ${label}, esc to stop typing`;
}

export function promptTitle(role: string, busy: boolean, readOnly: boolean): string {
  const marks = [...(busy ? ["busy"] : []), ...(readOnly ? [READ_ONLY_MARK] : [])];
  return ["Prompt", role, ...marks].join(" · ");
}

export function busyNote(label: string, answering: string | null): string {
  return `${answering ?? label} is busy`;
}

export type Submission =
  | { readonly kind: "none" }
  | { readonly kind: "warn"; readonly note: string }
  | {
      readonly kind: "send";
      readonly agent: string;
      readonly lane: string;
      readonly text: string;
      readonly files: readonly PromptFile[];
    };

export interface Sending {
  readonly text: string;
  readonly files: readonly PromptFile[];
  readonly seat: Seat;
  readonly readOnly: boolean;
  readonly busy: boolean;
  readonly answering: string | null;
}

export function buildSubmission(sending: Sending): Submission {
  const text = sending.text.trim();
  const { files, seat } = sending;
  if ((text === "" && files.length === 0) || sending.readOnly) {
    return { kind: "none" };
  }
  return sending.busy
    ? { kind: "warn", note: busyNote(seat.label, sending.answering) }
    : { kind: "send", agent: seat.name, lane: seat.lane, text, files };
}
