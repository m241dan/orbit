import type {
  ApprovalDecided,
  ApprovalRequested,
  DecideApproval,
  DecideToolCall,
  ToolCallDecided,
  ToolCallHeld,
} from "../protocol";
import { countNoun, cutText } from "./wording";

export const APPROVAL_TITLE = "Consultation past the hourly limit";

export const TOOL_CALL_TITLE = "Tool call waiting for approval";

export type ApprovalDecision = DecideApproval["decision"];

export interface HeldChoice {
  readonly key: string;
  readonly decision: ApprovalDecision;
  readonly label: string;
}

export const APPROVAL_CHOICES: readonly HeldChoice[] = [
  { key: "a", decision: "allow", label: "Allow" },
  { key: "h", decision: "allow_hour", label: "Allow for the rest of the hour" },
  { key: "d", decision: "deny", label: "Deny" },
];

export const TOOL_CALL_CHOICES: readonly HeldChoice[] = [
  { key: "a", decision: "allow", label: "Allow" },
  { key: "d", decision: "deny", label: "Deny" },
];

export const ARGUMENT_LIMIT = 60;

export type HeldRequest = ApprovalRequested | ToolCallHeld;

export type HeldDecision = ApprovalDecided | ToolCallDecided;

export function askApproval(request: ApprovalRequested): string {
  return (
    `The ${request.asker} wants to ask the ${request.consultant}: '${request.title}'. ` +
    `It has asked ${countNoun(request.asked, "time")} this hour.`
  );
}

export function askToolCall(request: ToolCallHeld): string {
  return `The ${request.role} wants to call ${request.tool} with ${showArguments(request.arguments)}.`;
}

/** Spaced as Python's `json.dumps` spaces it, long values cut to `ARGUMENT_LIMIT`. */
export function showArguments(args: Readonly<Record<string, unknown>>): string {
  return dumpJson(
    Object.fromEntries(Object.entries(args).map(([key, value]) => [key, cut(value)])),
  );
}

function cut(value: unknown): unknown {
  const text = typeof value === "string" ? value : dumpJson(value);
  return [...text].length <= ARGUMENT_LIMIT ? value : cutText(text, ARGUMENT_LIMIT);
}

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

function isCall(request: HeldRequest): request is ToolCallHeld {
  return request.type === "tool_call_held";
}

export function nameHeld(request: HeldRequest): string {
  return isCall(request) ? TOOL_CALL_TITLE : APPROVAL_TITLE;
}

export function askHeld(request: HeldRequest): string {
  return isCall(request) ? askToolCall(request) : askApproval(request);
}

export function listHeldChoices(request: HeldRequest): readonly HeldChoice[] {
  return isCall(request) ? TOOL_CALL_CHOICES : APPROVAL_CHOICES;
}

export interface CardQuestion {
  readonly question: string;
  readonly input: string | null;
}

export function askHeldCard(request: HeldRequest): CardQuestion {
  if (!isCall(request)) {
    return { question: askApproval(request), input: null };
  }
  return {
    question: `The ${request.role} wants to call ${request.tool} with:`,
    input: showArguments(request.arguments),
  };
}

export function wordMoreHeld(waiting: number): string {
  return waiting === 0 ? "" : `+${waiting} more`;
}

export type HeldShow = "card" | "card and modal";

export type ConversationView = "shown" | "hidden";

export const CARD_IN_VIEW = 0.5;

/** The modal joins the card unless half of it is in view, so a request can't go unseen. */
export function placeHeld(ratio: number, conversation: ConversationView): HeldShow {
  return conversation === "shown" && ratio >= CARD_IN_VIEW ? "card" : "card and modal";
}

export function tellHeld(request: HeldRequest): string {
  return isCall(request) ? `tool_call ${request.call}` : `consultation ${request.consultation}`;
}

export function tellDecided(event: HeldDecision): string {
  return event.type === "tool_call_decided"
    ? `tool_call ${event.call}`
    : `consultation ${event.consultation}`;
}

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

export type HeldQueue = readonly HeldRequest[];

export const NOTHING_HELD: HeldQueue = [];

export function queueHeld(queue: HeldQueue, request: HeldRequest): HeldQueue {
  const key = tellHeld(request);
  return queue.some((each) => tellHeld(each) === key) ? queue : [...queue, request];
}

/** Keeps the request being asked first while it's still held, then the rest in order. */
export function followHeld(queue: HeldQueue, requests: readonly HeldRequest[]): HeldQueue {
  const [shown] = queue;
  const kept = requests.filter((each) => shown !== undefined && tellHeld(each) === tellHeld(shown));
  return requests.reduce(queueHeld, kept);
}

export function dropHeld(queue: HeldQueue, key: string): HeldQueue {
  return queue.filter((each) => tellHeld(each) !== key);
}
