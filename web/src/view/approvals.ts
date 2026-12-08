/**
 * What waits for the user's approval, and their decisions on it, as `orbit.tui.view.approvals`
 * words and queues them: consultations held past their asker's hourly limit, and agents' calls to
 * MCP tools whose servers hold them.
 */

import type {
  ApprovalDecided,
  ApprovalRequested,
  DecideApproval,
  DecideToolCall,
  ToolCallDecided,
  ToolCallHeld,
} from "../protocol";
import { clipText } from "./toolCalls";

/** The title of the modal asking about a consultation. */
export const APPROVAL_TITLE = "Consultation past the hourly limit";

/** The title of the modal asking about an agent's call. */
export const TOOL_CALL_TITLE = "Tool call waiting for approval";

/** A decision the user makes on what's held. */
export type ApprovalDecision = DecideApproval["decision"];

/** A choice the modal offers: its key, the decision and its label. */
export interface HeldChoice {
  readonly key: string;
  readonly decision: ApprovalDecision;
  readonly label: string;
}

/** Each choice the modal offers about a consultation. */
export const APPROVAL_CHOICES: readonly HeldChoice[] = [
  { key: "a", decision: "allow", label: "Allow" },
  { key: "h", decision: "allow_hour", label: "Allow for the rest of the hour" },
  { key: "d", decision: "deny", label: "Deny" },
];

/** Each choice the modal offers about an agent's call. */
export const TOOL_CALL_CHOICES: readonly HeldChoice[] = [
  { key: "a", decision: "allow", label: "Allow" },
  { key: "d", decision: "deny", label: "Deny" },
];

/** The most characters an argument of a held call is shown in. */
export const ARGUMENT_LIMIT = 60;

/** What the user is asked about: a consultation, or an agent's call, held for approval. */
export type HeldRequest = ApprovalRequested | ToolCallHeld;

/** The settling of what the user was asked about. */
export type HeldDecision = ApprovalDecided | ToolCallDecided;

/** What the modal asks about the consultation `request`. */
export function askApproval(request: ApprovalRequested): string {
  return (
    `The ${request.asker} wants to ask the ${request.consultant}: '${request.title}'. ` +
    `It has asked ${countTimes(request.asked)} this hour.`
  );
}

/** What the modal asks about the call `request` holds, its long arguments cut short. */
export function askToolCall(request: ToolCallHeld): string {
  return `The ${request.role} wants to call ${request.tool} with ${showArguments(request.arguments)}.`;
}

/** `count` times: `1 time`, `2 times`. */
function countTimes(count: number): string {
  return `${count} ${count === 1 ? "time" : "times"}`;
}

/**
 * `args` as JSON, spaced as Python's `json.dumps` spaces it, each value whose text is longer
 * than `ARGUMENT_LIMIT` characters cut short, as text.
 */
export function showArguments(args: Readonly<Record<string, unknown>>): string {
  return dumpJson(
    Object.fromEntries(Object.entries(args).map(([key, value]) => [key, cut(value)])),
  );
}

/** `value`, or its text cut to `ARGUMENT_LIMIT` characters if it's longer. */
function cut(value: unknown): unknown {
  const text = typeof value === "string" ? value : dumpJson(value);
  return [...text].length <= ARGUMENT_LIMIT ? value : clipText(text, ARGUMENT_LIMIT);
}

/** `value` as JSON, spaced as Python's `json.dumps` spaces it: `{"a": [1, 2]}`. */
function dumpJson(value: unknown): string {
  if (Array.isArray(value)) {
    return `[${value.map(dumpJson).join(", ")}]`;
  }
  if (value !== null && typeof value === "object") {
    const members = Object.entries(value).map(
      ([key, each]) => `${JSON.stringify(key)}: ${dumpJson(each)}`,
    );
    return `{${members.join(", ")}}`;
  }
  return JSON.stringify(value) ?? "null";
}

/** Whether `request` is an agent's call, not a consultation. */
function isCall(request: HeldRequest): request is ToolCallHeld {
  return request.type === "tool_call_held";
}

/** The title of the modal asking about `request`. */
export function nameHeld(request: HeldRequest): string {
  return isCall(request) ? TOOL_CALL_TITLE : APPROVAL_TITLE;
}

/** What the modal asks about `request`. */
export function askHeld(request: HeldRequest): string {
  return isCall(request) ? askToolCall(request) : askApproval(request);
}

/** The choices the modal offers about `request`. */
export function listHeldChoices(request: HeldRequest): readonly HeldChoice[] {
  return isCall(request) ? TOOL_CALL_CHOICES : APPROVAL_CHOICES;
}

/** What a held request's card asks: its `question`, and a call's arguments, `input`, apart. */
export interface CardQuestion {
  readonly question: string;
  readonly input: string | null;
}

/**
 * What the card asking about `request` asks: a consultation as the modal does, with no input; a
 * call by who wants to call what, its arguments apart, long ones cut short, to show in a block.
 */
export function askHeldCard(request: HeldRequest): CardQuestion {
  if (!isCall(request)) {
    return { question: askApproval(request), input: null };
  }
  return {
    question: `The ${request.role} wants to call ${request.tool} with:`,
    input: showArguments(request.arguments),
  };
}

/** What the card says of the `waiting` held after the one it asks about: `+2 more`, or nothing. */
export function wordMoreHeld(waiting: number): string {
  return waiting === 0 ? "" : `+${waiting} more`;
}

/** How a held request shows: as a card at the end of the timeline, or the modal over it as well. */
export type HeldShow = "card" | "card and modal";

/** Whether the centre shows the conversation, the held request's card at the end of its timeline. */
export type ConversationView = "shown" | "hidden";

/** The least share of the card in view, as a request arrives, that shows it as a card alone. */
export const CARD_IN_VIEW = 0.5;

/**
 * How the request arriving shows, given the share of its card in view, `ratio`, from 0 to 1, and
 * whether the conversation is `shown`: as a card alone while the conversation shows at least half
 * of it, else with the modal as well, so a request can't go unseen.
 */
export function placeHeld(ratio: number, conversation: ConversationView): HeldShow {
  return conversation === "shown" && ratio >= CARD_IN_VIEW ? "card" : "card and modal";
}

/** What tells `request` apart from the others held: its kind and its number. */
export function tellHeld(request: HeldRequest): string {
  return isCall(request) ? `tool_call ${request.call}` : `consultation ${request.consultation}`;
}

/** What tells the request `event` settles apart from the others held. */
export function tellDecided(event: HeldDecision): string {
  return event.type === "tool_call_decided"
    ? `tool_call ${event.call}`
    : `consultation ${event.consultation}`;
}

/** The command sending the user's `decision` on `request`; a call is allowed only by `allow`. */
export function buildDecision(
  request: HeldRequest,
  decision: ApprovalDecision,
): DecideApproval | DecideToolCall {
  if (isCall(request)) {
    return {
      type: "decide_tool_call",
      call: request.call,
      decision: decision === "allow" ? "allow" : "deny",
    };
  }
  return { type: "decide_approval", consultation: request.consultation, decision };
}

/** The requests held for the user, the one asked first and those to ask after it in order. */
export type HeldQueue = readonly HeldRequest[];

/** Nothing held. */
export const NOTHING_HELD: HeldQueue = [];

/** `queue` asking `request` too, after those before it, unless it's asked or waiting already. */
export function queueHeld(queue: HeldQueue, request: HeldRequest): HeldQueue {
  const key = tellHeld(request);
  return queue.some((each) => tellHeld(each) === key) ? queue : [...queue, request];
}

/**
 * `queue` asking about `requests`, those held now, alone: the one asked kept first if it's
 * among them, then the rest in order.
 */
export function followHeld(queue: HeldQueue, requests: readonly HeldRequest[]): HeldQueue {
  const [shown] = queue;
  const kept = requests.filter((each) => shown !== undefined && tellHeld(each) === tellHeld(shown));
  return requests.reduce(queueHeld, kept);
}

/** `queue` no longer asking about the request `key` tells apart, as `tellHeld` gives it. */
export function dropHeld(queue: HeldQueue, key: string): HeldQueue {
  return queue.filter((each) => tellHeld(each) !== key);
}
