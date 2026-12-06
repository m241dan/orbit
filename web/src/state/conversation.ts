/**
 * The conversation's log, ported from `orbit.tui.view.feed.ConversationFeed` for the one
 * timeline the web app shows: its entries by id, replaced whole by each `Snapshot`'s transcript
 * and extended by the viewed session's live events, with what they need to follow its turns.
 */

import type {
  AgentExited,
  AgentReply,
  AgentRequest,
  AgentStarted,
  AssistantMessage,
  ConsultationAnswered,
  ConsultationAsked,
  EventEnvelope,
  RunningAgent,
  Snapshot,
  StepState,
  TaskState,
  ToolCallFinished,
  ToolCallStarted,
  TurnFinished,
} from "../protocol";
import { progressEntry } from "../view/progress";
import { exitRule, finalAnswer, resetEntry, type TurnStep, turnRuleEntry } from "../view/rules";
import { toolCallLine } from "../view/toolCalls";
import {
  activityEntry,
  answeredEntry,
  askedEntry,
  type EntryKind,
  errorEntry,
  outputEntry,
  type Shown,
  speakerOf,
  titleOf,
} from "../view/transcript";

/**
 * An entry of the conversation, under its `id`: its `text`, the `kind` it's styled as, the
 * `agent` it's by, if any, and who it's spoken by, `speaker`. An agent's message thinking out
 * loud keeps the `turn` it's from, and is drawn dim, until it's found to be the turn's final
 * answer.
 */
export interface Entry {
  readonly id: number;
  readonly text: string;
  readonly kind: EntryKind;
  readonly agent: string | null;
  readonly turn: string | null;
  readonly speaker: string | null;
}

/** A tool call or request to orbit still running, by its agent, and whether it's a request. */
interface RunningCall {
  readonly agent: string | null;
  readonly request: boolean;
}

/**
 * The conversation: its `entries`, in order, the id the next one takes, the steps of each
 * running turn and the rule each running agent's last turn drew, the calls still running, the
 * entries of the consultations asked and not yet answered, by number, the role of each agent,
 * and the task list and verification steps that tasks' notes name.
 */
export interface Conversation {
  readonly entries: readonly Entry[];
  readonly nextId: number;
  readonly turns: Readonly<Record<string, readonly TurnStep[]>>;
  readonly drawn: Readonly<Record<string, TurnFinished>>;
  readonly calls: Readonly<Record<string, RunningCall>>;
  readonly asked: Readonly<Record<number, number>>;
  readonly roles: Readonly<Record<string, string>>;
  readonly tasks: readonly TaskState[];
  readonly steps: readonly StepState[];
}

/** The conversation before any session is viewed. */
export const NO_CONVERSATION: Conversation = {
  entries: [],
  nextId: 1,
  turns: {},
  drawn: {},
  calls: {},
  asked: {},
  roles: {},
  tasks: [],
  steps: [],
};

type Payload = EventEnvelope["payload"];

/** A turn by its agent and id: turn ids needn't be unique across agents. */
function turnKey(agent: string | null, turn: string): string {
  return JSON.stringify([agent, turn]);
}

/** A call by its agent and id, a request's apart from a tool call's. */
function callKey(agent: string | null, id: string, request: boolean): string {
  return JSON.stringify([agent, id, request]);
}

/** `record` without `key`. */
function without<Value>(
  record: Readonly<Record<string, Value>>,
  key: string,
): Readonly<Record<string, Value>> {
  return Object.fromEntries(Object.entries(record).filter(([each]) => each !== key));
}

/** `conversation` with `shown` added as an entry by `agent`, thinking in `turn` if given. */
function append(
  conversation: Conversation,
  shown: Shown,
  agent: string | null,
  turn: string | null = null,
): Conversation {
  const [text, kind] = shown;
  const speaker = speakerOf(agent, conversation.roles);
  const entry: Entry = { id: conversation.nextId, text, kind, agent, turn, speaker };
  return {
    ...conversation,
    entries: [...conversation.entries, entry],
    nextId: conversation.nextId + 1,
  };
}

/** `conversation` with `step` noted as a step of `agent`'s turn `turn`. */
function stepped(
  conversation: Conversation,
  agent: string | null,
  turn: string,
  step: TurnStep,
): Conversation {
  const key = turnKey(agent, turn);
  const steps = [...(conversation.turns[key] ?? []), step];
  return { ...conversation, turns: { ...conversation.turns, [key]: steps } };
}

/** `conversation` with `event`'s message added dim, as thinking out loud until its turn ends. */
function think(conversation: Conversation, event: AssistantMessage): Conversation {
  const agent = event.agent_id ?? null;
  const noted = stepped(conversation, agent, event.turn_id, "message");
  return append(noted, [event.text, "assistant"], agent, event.turn_id);
}

/** `conversation` with the call or request `event` starts added as its line, running. */
function addCall(conversation: Conversation, event: ToolCallStarted | AgentRequest): Conversation {
  const agent = event.agent_id ?? null;
  const request = event.type === "agent_request";
  const id = request ? event.request_id : event.call_id;
  const calls = { ...conversation.calls, [callKey(agent, id, request)]: { agent, request } };
  return append({ ...conversation, calls }, toolCallLine(event), agent);
}

/** `conversation` with `event`'s tool call started, as a step of its turn. */
function callStarted(conversation: Conversation, event: ToolCallStarted): Conversation {
  return addCall(stepped(conversation, event.agent_id ?? null, event.turn_id, "tool"), event);
}

/**
 * `conversation` once the call or request `event` finishes: no longer running if its line is
 * shown, else with `event` added as an entry of its own, as `shown` reads.
 */
function finishCall(
  conversation: Conversation,
  event: ToolCallFinished | AgentReply,
  shown: Shown,
): Conversation {
  const agent = event.agent_id ?? null;
  const request = event.type === "agent_reply";
  const key = callKey(agent, request ? event.request_id : event.call_id, request);
  if (!Object.hasOwn(conversation.calls, key)) {
    return append(conversation, shown, agent);
  }
  return { ...conversation, calls: without(conversation.calls, key) };
}

/** `conversation` with `agent`'s tool calls ended, and its requests to orbit too if `requests`. */
function endCalls(
  conversation: Conversation,
  agent: string | null,
  requests: boolean,
): Conversation {
  const calls = Object.entries(conversation.calls).filter(
    ([, call]) => call.agent !== agent || (call.request && !requests),
  );
  return { ...conversation, calls: Object.fromEntries(calls) };
}

/**
 * `conversation` with the messages `agent` thought out loud in `turn` at `places` among them
 * drawn at full brightness.
 */
function promote(
  conversation: Conversation,
  agent: string | null,
  turn: string,
  places: readonly number[],
): Conversation {
  const thinking = conversation.entries.filter(
    (entry) => entry.agent === agent && entry.turn === turn,
  );
  const promoted = new Set(
    places.flatMap((place) => thinking.slice(place, place + 1).map((entry) => entry.id)),
  );
  const entries = conversation.entries.map((entry) =>
    promoted.has(entry.id) ? { ...entry, turn: null } : entry,
  );
  return { ...conversation, entries };
}

/** `conversation` once `agent`'s turn `turn` starts: its last turn's rule no longer ends its run. */
function turnStarted(conversation: Conversation, agent: string | null): Conversation {
  return agent === null
    ? conversation
    : { ...conversation, drawn: without(conversation.drawn, agent) };
}

/**
 * `conversation` once `event`'s turn ends, however it ends: its calls ended, its final answer
 * brightened, and its rule drawn.
 */
function turnFinished(conversation: Conversation, event: TurnFinished): Conversation {
  const agent = event.agent_id ?? null;
  const key = turnKey(agent, event.turn_id);
  const answer = finalAnswer(conversation.turns[key] ?? []);
  const ended = promote(endCalls(conversation, agent, false), agent, event.turn_id, answer);
  const drawn = agent === null ? ended.drawn : { ...ended.drawn, [agent]: event };
  const finished = { ...ended, turns: without(ended.turns, key), drawn };
  return append(finished, turnRuleEntry(event, speakerOf(agent, finished.roles)), agent);
}

/**
 * `conversation` once `event`'s agent exits: its calls and requests ended, the final answers
 * of the turns it left open brightened, and its run ended in one rule.
 */
function agentExited(conversation: Conversation, event: AgentExited): Conversation {
  const agent = event.agent_id;
  const open = Object.entries(conversation.turns).flatMap(([key, steps]) => {
    const [owner, turn] = JSON.parse(key) as [string | null, string];
    return owner === agent ? [{ key, turn, steps }] : [];
  });
  const promoted = open.reduce(
    (shown, { turn, steps }) => promote(shown, agent, turn, finalAnswer(steps)),
    endCalls(conversation, agent, true),
  );
  const turns = open.reduce((left, { key }) => without(left, key), promoted.turns);
  const exited = { ...promoted, turns, drawn: without(promoted.drawn, agent) };
  const rule = exitRule(event, conversation.drawn[agent] ?? null, speakerOf(agent, exited.roles));
  if (rule === null) {
    return exited;
  }
  return rule.replaces ? replaceRule(exited, agent, rule.shown) : append(exited, rule.shown, agent);
}

/** `conversation` with `agent`'s latest rule reading as `shown`; as it is without one. */
function replaceRule(conversation: Conversation, agent: string, shown: Shown): Conversation {
  const [text, kind] = shown;
  const rules = conversation.entries.filter(
    (entry) => entry.agent === agent && (entry.kind === "rule" || entry.kind === "error_rule"),
  );
  const latest = rules.at(-1)?.id;
  const entries = conversation.entries.map((entry) =>
    entry.id === latest ? { ...entry, text, kind } : entry,
  );
  return { ...conversation, entries };
}

/**
 * `conversation` once `event`'s agent starts: the calls and requests of any earlier run under
 * its id ended, its role known, and its start noted.
 */
function agentStarted(conversation: Conversation, event: AgentStarted): Conversation {
  const ended = endCalls(conversation, event.agent_id, true);
  const roles = { ...ended.roles, [event.agent_id]: event.role };
  return append({ ...ended, roles }, activityEntry(event), event.agent_id);
}

/** `conversation` with the consultation `event` asks added, or its place in line updated. */
function consultationAsked(conversation: Conversation, event: ConsultationAsked): Conversation {
  const [text] = askedEntry(event.consultant, titleOf(event), event.position);
  const shown = conversation.asked[event.consultation];
  if (shown === undefined) {
    const asked = { ...conversation.asked, [event.consultation]: conversation.nextId };
    return append({ ...conversation, asked }, [text, "agent"], null);
  }
  const entries = conversation.entries.map((entry) =>
    entry.id === shown ? { ...entry, text } : entry,
  );
  return { ...conversation, entries };
}

/** `conversation` with the answer `event` brings: its reply's start, or why it was interrupted. */
function consultationAnswered(
  conversation: Conversation,
  event: ConsultationAnswered,
): Conversation {
  const asked = without(conversation.asked, String(event.consultation));
  return append({ ...conversation, asked }, answeredEntry(event), null);
}

type Shows = {
  readonly [Type in Payload["type"]]?: (
    conversation: Conversation,
    payload: Extract<Payload, { type: Type }>,
  ) => Conversation;
};

// What each event the conversation shows, logged or live, makes of it; it shows no others.
const SHOWS: Shows = {
  message_sent: (conversation, event) => append(conversation, [event.text, "prompt"], event.agent),
  assistant_message: think,
  tool_call_started: callStarted,
  tool_call_finished: (conversation, event) => finishCall(conversation, event, outputEntry(event)),
  turn_started: (conversation, event) => turnStarted(conversation, event.agent_id ?? null),
  turn_finished: turnFinished,
  error_occurred: (conversation, event) =>
    append(conversation, errorEntry(event), event.agent_id ?? null),
  agent_started: agentStarted,
  agent_request: addCall,
  agent_reply: (conversation, event) => finishCall(conversation, event, activityEntry(event)),
  agent_exited: agentExited,
  progress_noted: (conversation, event) =>
    append(conversation, activityEntry(event), event.agent_id),
  task_gave_up: (conversation, event) => append(conversation, activityEntry(event), event.agent_id),
  notice: (conversation, event) => append(conversation, activityEntry(event), null),
  startup_checked: (conversation, event) => append(conversation, activityEntry(event), null),
  log_gap: (conversation, event) => append(conversation, activityEntry(event), null),
  task_started: noteProgress,
  verification_started: noteProgress,
  verification_skipped: noteProgress,
  verification_finished: noteProgress,
  task_merged: noteProgress,
  consultation_asked: consultationAsked,
  consultation_answered: consultationAnswered,
  conversation_reset: (conversation, event) =>
    append(conversation, resetEntry(event.agent), event.agent),
};

/** `conversation` with a task run's progress noted, by nobody. */
function noteProgress(
  conversation: Conversation,
  event: Parameters<typeof progressEntry>[0],
): Conversation {
  return append(conversation, progressEntry(event, conversation.tasks, conversation.steps), null);
}

// What each event about the state tasks' notes read makes of it, live; the log's leave it be.
const FOLLOWS: Shows = {
  tasks_changed: (conversation, event) => ({ ...conversation, tasks: event.tasks }),
  task_changed: (conversation, { task }) => ({
    ...conversation,
    tasks: conversation.tasks.map((each) => (each.id === task.id ? task : each)),
  }),
  verification_changed: (conversation, event) => ({ ...conversation, steps: event.steps }),
};

/** What `table` makes of `conversation` once `payload` comes; `null` if it makes nothing. */
function made(table: Shows, conversation: Conversation, payload: Payload): Conversation | null {
  const take = table[payload.type] as
    | ((conversation: Conversation, payload: Payload) => Conversation)
    | undefined;
  return take === undefined ? null : take(conversation, payload);
}

/** The role of each of the `agents` running, by id. */
function rolesOf(agents: readonly RunningAgent[]): Readonly<Record<string, string>> {
  return Object.fromEntries(agents.map((agent) => [agent.agent_id, agent.role]));
}

/** `conversation` with `payload`, read from the session's log, shown if it's shown. */
function logged(conversation: Conversation, payload: Payload): Conversation {
  return made(SHOWS, conversation, payload) ?? conversation;
}

/** `items`, or none where a peer left them out. */
function listed<Item>(items: readonly Item[] | undefined): readonly Item[] {
  return items ?? [];
}

/**
 * The conversation `snapshot` shows: its transcript's events, as they were shown when they
 * happened, its tasks and steps named as it lists them, and its running agents' roles known.
 */
export function conversationOf(snapshot: Snapshot): Conversation {
  const start: Conversation = {
    ...NO_CONVERSATION,
    roles: rolesOf(listed(snapshot.agents)),
    tasks: listed(snapshot.tasks),
    steps: listed(snapshot.steps),
  };
  return listed(snapshot.transcript).reduce(
    (conversation, envelope) => logged(conversation, envelope.payload),
    start,
  );
}

/**
 * `conversation` once the session it shows sent `payload` live: shown, or followed where it
 * changes the tasks and steps its notes name; the very same when it does neither.
 */
export function conversationAfter(conversation: Conversation, payload: Payload): Conversation {
  return made(FOLLOWS, conversation, payload) ?? logged(conversation, payload);
}
