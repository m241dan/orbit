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
  habitat_changed: true,
  habitat_progress: true,
  pair_changed: true,
  contract_changed: true,
  peer_message_sent: true,
  snapshot: true,
  history_page: true,
  catalog: true,
  workspace_cloning: true,
  batch_changed: true,
  batch_deleted: true,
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
 * be skipped; throws `EventUnreadable` if it holds neither. The fields the app acts on are
 * checked: the envelope's `seq` and `workspace`, and the payloads of `welcome`, `catalog`,
 * `snapshot`, `agents_changed`, `session_state_changed`, `command_accepted` and
 * `command_refused`; the payloads of the other event types it
 * knows aren't acted on yet, so they're passed on as they are.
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
  checkEnvelope(envelope, kind as EventType);
  return envelope as unknown as EventEnvelope;
}

/**
 * Check `envelope`, holding a payload of the type `kind`, has the fields the app acts on; throws
 * `EventUnreadable` if it doesn't.
 */
function checkEnvelope(envelope: Record<string, unknown>, kind: EventType): void {
  if (!Number.isInteger(envelope.seq)) {
    throw new EventUnreadable("The envelope has no whole-number seq");
  }
  checkOptional(
    envelope.workspace ?? undefined,
    "string",
    "The envelope's workspace isn't a string",
  );
  PAYLOAD_CHECKS[kind]?.(envelope.payload as Record<string, unknown>);
}

/** Checks a payload of one type holds the fields the app acts on, throwing if it doesn't. */
type PayloadCheck = (payload: Record<string, unknown>) => void;

// The payloads the app acts on, by type; the rest it passes on unchecked.
const PAYLOAD_CHECKS: Readonly<Partial<Record<EventType, PayloadCheck>>> = {
  welcome: (payload) => checkString(payload.server_version, "welcome", "server_version"),
  catalog: checkCatalog,
  snapshot: (payload) => {
    const session = readObject(payload.session, "The snapshot has no session object");
    checkString(session.id, "snapshot", "session.id");
    checkString(session.name, "snapshot", "session.name");
  },
  agents_changed: (payload) => {
    for (const agent of readList(payload.agents, "The agents_changed's agents aren't a list")) {
      const ref = readObject(agent, "An agent isn't an object");
      checkString(ref.role, "agent", "role");
      checkString(ref.workspace, "agent", "workspace");
    }
  },
  session_state_changed: (payload) => {
    checkString(payload.session, "session_state_changed", "session");
    checkString(payload.state, "session_state_changed", "state");
    checkOptional(payload.active, "boolean", "A session_state_changed's active isn't a boolean");
    checkActivity(payload.activity);
  },
  command_accepted: (payload) => checkString(payload.command_id, "command_accepted", "command_id"),
  command_refused: (payload) => checkString(payload.command_id, "command_refused", "command_id"),
};

/** Check the catalog `payload` lists its workspaces as the app reads them. */
function checkCatalog(payload: Record<string, unknown>): void {
  for (const workspace of readList(payload.workspaces, "The catalog's workspaces aren't a list")) {
    checkWorkspace(readObject(workspace, "A catalog workspace isn't an object"));
  }
}

/** Check the catalog's `workspace` entry holds the fields the app lists. */
function checkWorkspace(workspace: Record<string, unknown>): void {
  checkString(workspace.id, "catalog workspace", "id");
  checkString(workspace.label, "catalog workspace", "label");
  checkOptional(workspace.path ?? undefined, "string", "A catalog workspace's path isn't a string");
  checkOptional(workspace.read_only, "boolean", "A catalog workspace's read_only isn't a boolean");
  checkOptional(workspace.managed, "boolean", "A catalog workspace's managed isn't a boolean");
  for (const session of readList(
    workspace.sessions,
    "A catalog workspace's sessions aren't a list",
  )) {
    checkSession(readObject(session, "A catalog session isn't an object"));
  }
}

/** Check the catalog's `session` summary holds the fields the app shows. */
function checkSession(session: Record<string, unknown>): void {
  checkString(session.id, "catalog session", "id");
  checkString(session.name, "catalog session", "name");
  checkOptional(session.active, "boolean", "A catalog session's active isn't a boolean");
  checkOptional(session.state, "string", "A catalog session's state isn't a string");
  checkActivity(session.activity);
}

/** Check `activity`, if given, lists what's in progress as the app reads it. */
function checkActivity(activity: unknown): void {
  if (activity === undefined) {
    return;
  }
  for (const each of readList(activity, "An activity isn't a list")) {
    const entry = readObject(each, "An activity entry isn't an object");
    checkString(entry.kind, "activity entry", "kind");
    checkOptional(entry.position ?? undefined, "number", "An activity's position isn't a number");
  }
}

/** `value` as a list; throws `EventUnreadable` with `message` if it isn't one. */
function readList(value: unknown, message: string): unknown[] {
  if (!Array.isArray(value)) {
    throw new EventUnreadable(message);
  }
  return value;
}

/** Check `value`, the `field` of a `what`, is a string; throws `EventUnreadable` if it isn't. */
function checkString(value: unknown, what: string, field: string): void {
  if (typeof value !== "string") {
    throw new EventUnreadable(`The ${what} has no string ${field}`);
  }
}

/**
 * Check `value` is absent or of the type `kind`; throws `EventUnreadable` with `message` if it
 * isn't.
 */
function checkOptional(
  value: unknown,
  kind: "string" | "boolean" | "number",
  message: string,
): void {
  if (value !== undefined && typeof value !== kind) {
    throw new EventUnreadable(message);
  }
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
