import type { CommandEnvelope, EventEnvelope } from "../protocol";

/** An event that can't be read, as the message says. */
export class EventUnreadable extends Error {
  override readonly name = "EventUnreadable";
}

type EventType = EventEnvelope["payload"]["type"];

// Every event type the protocol names, held to the generated types both ways.
const EVENT_TYPES: Readonly<Record<EventType, true>> = {
  settings_changed: true,
  planner_depth_changed: true,
  turn_started: true,
  assistant_message: true,
  reasoning_message: true,
  tool_call_started: true,
  tool_call_finished: true,
  turn_finished: true,
  busy_changed: true,
  tasks_changed: true,
  task_changed: true,
  task_started: true,
  verification_changed: true,
  startup_checked: true,
  verification_started: true,
  verification_skipped: true,
  verification_finished: true,
  error_occurred: true,
  agent_started: true,
  agent_request: true,
  agent_reply: true,
  progress_noted: true,
  task_gave_up: true,
  agent_exited: true,
  task_merged: true,
  notice: true,
  review_status: true,
  usage_changed: true,
  message_sent: true,
  conversation_reset: true,
  auto_ended: true,
  consultation_asked: true,
  consultation_answered: true,
  approval_requested: true,
  approval_decided: true,
  tool_call_held: true,
  tool_call_decided: true,
  log_gap: true,
  ownership_offered: true,
  ownership_taken: true,
  ownership_declined: true,
  session_state_changed: true,
  snapshot: true,
  history_page: true,
  catalog: true,
  workspace_cloning: true,
  batches_changed: true,
  batch_finished: true,
  agents_changed: true,
  usage_totals: true,
  directory_listing: true,
  reports_listed: true,
  report_shown: true,
  welcome: true,
  command_accepted: true,
  command_refused: true,
};

/** `envelope` as the text frame it's sent in. */
export function encode(envelope: CommandEnvelope): string {
  return JSON.stringify(envelope);
}

/**
 * The event envelope `text` holds, or `null` for one of an event type this app doesn't know, to
 * be skipped; throws `EventUnreadable` if it holds neither.
 */
export function decodeEvent(text: string): EventEnvelope | null {
  const envelope = readObject(parseJson(text), "Not a JSON object");
  const kind = readObject(envelope.payload, "The envelope has no payload object").type;
  if (typeof kind !== "string") {
    throw new EventUnreadable("The payload has no type");
  }
  if (!Object.hasOwn(EVENT_TYPES, kind)) {
    return null;
  }
  if (!Number.isInteger(envelope.seq)) {
    throw new EventUnreadable("The envelope has no whole-number seq");
  }
  return envelope as unknown as EventEnvelope;
}

/** The value the JSON `text` holds; throws `EventUnreadable` if it isn't JSON. */
function parseJson(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch (error) {
    throw new EventUnreadable(`Not JSON: ${(error as Error).message}`);
  }
}

/** `value` as an object; throws `EventUnreadable` with `message` if it isn't one. */
function readObject(value: unknown, message: string): Record<string, unknown> {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    throw new EventUnreadable(message);
  }
  return value as Record<string, unknown>;
}
