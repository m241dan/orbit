/**
 * The conversation's log, ported from `orbit.tui.view.feed.ConversationFeed` for the one
 * timeline the web app shows: its entries by id, replaced whole by each `Snapshot`'s transcript
 * and extended by the viewed session's live events, with what they need to follow its turns,
 * its calls and who runs. Times are milliseconds, as `Date.now()` gives them.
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
  TaskState,
  ToolCallFinished,
  ToolCallStarted,
  TurnFinished,
  Usage,
} from "../protocol";
import {
  followVerification,
  NO_VERIFICATION,
  type StepsReport,
  type Verification,
} from "../view/panels";
import { progressEntry } from "../view/progress";
import { exitRule, resetEntry, turnRuleEntry } from "../view/rules";
import {
  type Layout,
  NO_SEATING,
  pinnedKeys,
  type Seating,
  seatAgent,
  seatAgents,
  tabKey,
  taskTabKey,
  unseatAgent,
} from "../view/tabs";
import {
  type CallLine,
  callLine,
  endToolCall,
  finishToolCall,
  startToolCall,
  type ToolCall,
} from "../view/toolCalls";
import {
  activityEntry,
  answeredEntry,
  askedEntry,
  type EntryAction,
  type EntryKind,
  errorEntry,
  nameSpeaker,
  outputEntry,
  type Shown,
  titleConsultation,
} from "../view/transcript";
import {
  NO_TURNS,
  type Turns,
  turnOutput,
  exitAgent as turnsAfterExit,
  finishTurn as turnsAfterFinish,
  startAgent as turnsAfterStart,
  startTurn as turnsAfterTurnStart,
  turnsRunning,
  without,
} from "../view/turns";
import { addUsage } from "../view/usage";
import { listWorking, midTurnAgents, type StartedCall, type Working } from "../view/working";

/**
 * An entry of the conversation, under its `id`: its `text`, the `kind` it's styled as, the
 * `agent` it's by, if any, and who it's spoken by, `speaker`. An agent's message thinking out
 * loud keeps the `turn` it's from, and is drawn dim, until it's found to be the turn's final
 * answer. A call's line turns its spinner at `spinner`, its place in the text, while it runs,
 * and is inspected when chosen, as its `action` says, where any other entry collapses or expands;
 * it keeps its `call`, as it stands, for the detail pane. It goes under the tab keyed `tab`, and
 * All; under All alone when that's `null`.
 */
export interface Entry {
  readonly id: number;
  readonly text: string;
  readonly kind: EntryKind;
  readonly agent: string | null;
  readonly turn: string | null;
  readonly speaker: string | null;
  readonly spinner: number | null;
  readonly action: EntryAction;
  readonly call: ToolCall | null;
  readonly tab: string | null;
}

/**
 * A tool call or request to orbit still running, by its agent, since it started, shown as the
 * entry `entry`.
 */
interface RunningCall extends StartedCall {
  readonly entry: number;
}

/**
 * The conversation: its `entries`, in order, the id the next one takes, its running `turns`,
 * the calls still running, which together say who runs right now, the entries of the consultations
 * asked and not yet answered, by number, the role of each agent, and the task list and
 * verification that tasks' notes name its steps from and the verification panel shows. Its `generation` counts the Snapshots that replaced
 * it whole, so a view of it starts afresh with each, its entry ids restarting at 1. Its tabs
 * follow the layout the app gives, the agents running and where they write, its `seating`, and
 * which lanes are `busy`. What the session has `spent`, everything its agents' turns cost, starts
 * from what its Snapshot says it saved and adds each turn that finishes live.
 */
export interface Conversation {
  readonly generation: number;
  readonly entries: readonly Entry[];
  readonly nextId: number;
  readonly turns: Turns;
  readonly calls: Readonly<Record<string, RunningCall>>;
  readonly asked: Readonly<Record<number, number>>;
  readonly roles: Readonly<Record<string, string>>;
  readonly tasks: readonly TaskState[];
  readonly verification: Verification;
  readonly seating: Seating;
  readonly busy: Readonly<Record<string, boolean>>;
  readonly spent: Usage;
}

/** The conversation before any session is viewed. */
export const NO_CONVERSATION: Conversation = {
  generation: 0,
  entries: [],
  nextId: 1,
  turns: NO_TURNS,
  calls: {},
  asked: {},
  roles: {},
  tasks: [],
  verification: NO_VERIFICATION,
  seating: NO_SEATING,
  busy: {},
  spent: {},
};

type Payload = EventEnvelope["payload"];

/** A call by its agent and id, a request's apart from a tool call's. */
function callKey(agent: string | null, id: string, kind: ToolCall["kind"]): string {
  return JSON.stringify([agent, id, kind]);
}

/**
 * Who `agent`'s entries are spoken by in `conversation`: its numbered role in a trigger's tab,
 * else the agent, but none for the planner's.
 */
function speakerIn(conversation: Conversation, agent: string | null): string | null {
  const speaker = nameSpeaker(agent, conversation.roles);
  return speaker === null ? null : (conversation.seating.names[speaker] ?? speaker);
}

/** The name labelling `agent`'s calls in `conversation`: its numbered role in a trigger's tab. */
function nameIn(conversation: Conversation, agent: string | null): string | null {
  return agent === null ? null : (conversation.seating.names[agent] ?? agent);
}

/**
 * `conversation` with `shown` added as an entry by `agent`, thinking in `turn` if given, under
 * the tab keyed `tab`, its agent's unless given.
 */
function append(
  conversation: Conversation,
  shown: Shown,
  agent: string | null,
  turn: string | null = null,
  tab: string | null = tabKey(agent, conversation.seating),
): Conversation {
  const [text, kind] = shown;
  const speaker = speakerIn(conversation, agent);
  const id = conversation.nextId;
  const entry: Entry = {
    id,
    text,
    kind,
    agent,
    turn,
    speaker,
    spinner: null,
    action: "toggle",
    call: null,
    tab,
  };
  return {
    ...conversation,
    entries: [...conversation.entries, entry],
    nextId: conversation.nextId + 1,
  };
}

/**
 * The text, kind and spinner of the entry showing `line`, the spinner turning while `call` runs,
 * inspected when chosen, and keeping `call`.
 */
function describeCall(
  call: ToolCall,
  line: CallLine,
): Pick<Entry, "text" | "kind" | "spinner" | "action" | "call"> {
  const spinner = call.status === "running" ? line.lead.length : null;
  return { text: `${line.lead}${line.text}`, kind: line.kind, spinner, action: "inspect", call };
}

/** `conversation` with `event`'s message added dim, as thinking out loud until its turn ends. */
function think(conversation: Conversation, event: AssistantMessage): Conversation {
  const agent = event.agent_id ?? null;
  const turns = turnOutput(conversation.turns, agent, event.turn_id, conversation.nextId);
  return append({ ...conversation, turns }, [event.text, "assistant"], agent, event.turn_id);
}

/** `conversation` with the call or request `event` starts at `now` added as its line, running. */
function addCall(
  conversation: Conversation,
  event: ToolCallStarted | AgentRequest,
  now: number,
): Conversation {
  const agent = event.agent_id ?? null;
  const call = startToolCall(event);
  const running = { agent, call, since: now, entry: conversation.nextId };
  const calls = { ...conversation.calls, [callKey(agent, call.callId, call.kind)]: running };
  const added = append({ ...conversation, calls }, ["", "tool"], agent);
  return showCall(added, running);
}

/** `conversation` with the entry of `running` showing its call as it stands. */
function showCall(conversation: Conversation, running: RunningCall): Conversation {
  const shown = describeCall(
    running.call,
    callLine(running.call, nameIn(conversation, running.agent)),
  );
  const entries = conversation.entries.map((entry) =>
    entry.id === running.entry ? { ...entry, ...shown } : entry,
  );
  return { ...conversation, entries };
}

/** `conversation` with `event`'s tool call started at `now`, as a step of its turn. */
function startCall(conversation: Conversation, event: ToolCallStarted, now: number): Conversation {
  const turns = turnOutput(conversation.turns, event.agent_id ?? null, event.turn_id, "tool");
  return addCall({ ...conversation, turns }, event, now);
}

/**
 * `conversation` once the call or request `event` finishes: its line showing how it went if
 * it's shown running, else with `event` added as an entry of its own, as `shown` reads.
 */
function finishCall(
  conversation: Conversation,
  event: ToolCallFinished | AgentReply,
  shown: Shown,
): Conversation {
  const agent = event.agent_id ?? null;
  const key =
    event.type === "agent_reply"
      ? callKey(agent, event.request_id, "request")
      : callKey(agent, event.call_id, "tool");
  const running = conversation.calls[key];
  if (running === undefined) {
    return append(conversation, shown, agent);
  }
  const finished = { ...running, call: finishToolCall(running.call, event) };
  return showCall({ ...conversation, calls: without(conversation.calls, key) }, finished);
}

/**
 * `conversation` with the running calls `ending` picks shown as having no result, and no
 * longer running.
 */
function endCallsWhere(
  conversation: Conversation,
  ending: (running: RunningCall) => boolean,
): Conversation {
  const ended = Object.values(conversation.calls).filter(ending);
  const calls = Object.fromEntries(
    Object.entries(conversation.calls).filter(([, running]) => !ending(running)),
  );
  return ended.reduce(
    (shown, running) => showCall(shown, { ...running, call: endToolCall(running.call) }),
    { ...conversation, calls },
  );
}

/** `conversation` with `agent`'s tool calls ended, and its requests to orbit too if `requests`. */
function endCalls(
  conversation: Conversation,
  agent: string | null,
  requests: boolean,
): Conversation {
  return endCallsWhere(
    conversation,
    (running) => running.agent === agent && (requests || running.call.kind === "tool"),
  );
}

/** `conversation` with the messages thought out loud under the entry ids `answer` drawn bright. */
function promote(conversation: Conversation, answer: readonly number[]): Conversation {
  const promoted = new Set(answer);
  const entries = conversation.entries.map((entry) =>
    promoted.has(entry.id) ? { ...entry, turn: null } : entry,
  );
  return { ...conversation, entries };
}

/**
 * `conversation` once `agent`'s turn `turn` starts at `now`: the tool calls its turns left open
 * ended, and its last turn's rule no longer ending its run.
 */
function startTurn(
  conversation: Conversation,
  agent: string | null,
  turn: string,
  now: number,
): Conversation {
  const ended = endCalls(conversation, agent, false);
  return { ...ended, turns: turnsAfterTurnStart(conversation.turns, agent, turn, now) };
}

/**
 * `conversation` once `event`'s turn ends at `now`, however it ends: its calls ended, its final
 * answer brightened, and its rule drawn, timed from its start.
 */
function finishTurn(conversation: Conversation, event: TurnFinished, now: number): Conversation {
  const agent = event.agent_id ?? null;
  const [turns, finished] = turnsAfterFinish(conversation.turns, event, now);
  const ended = promote(endCalls(conversation, agent, false), finished.answer);
  const rule = turnRuleEntry(event, finished.elapsed, speakerIn(ended, agent));
  return append({ ...ended, turns }, rule, agent);
}

/**
 * `conversation` once `event`'s agent exits at `now`, its tabs following `layout`: its calls and
 * requests ended, the final answers of the turns it left open brightened, and its run ended in
 * one rule.
 */
function exitAgent(
  conversation: Conversation,
  event: AgentExited,
  now: number,
  layout: Layout,
): Conversation {
  const agent = event.agent_id;
  const [turns, exited] = turnsAfterExit(conversation.turns, event, now);
  const ended = endCalls(conversation, agent, true);
  const seating = unseatAgent(ended.seating, agent, pinnedKeys(layout));
  const promoted = exited.answers.reduce((shown, [, answer]) => promote(shown, answer), {
    ...ended,
    turns,
    seating,
  });
  const speaker = speakerIn(promoted, agent);
  const rule = exitRule(event, exited.drawn, exited.elapsed, speaker);
  if (rule === null) {
    return promoted;
  }
  return rule.replaces
    ? replaceRule(promoted, agent, rule.shown)
    : append(promoted, rule.shown, agent);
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
 * `conversation` once `event`'s agent starts at `now`, its tabs following `layout`: the calls and
 * requests of any earlier run under its id ended, its role and tab known, and its start noted.
 */
function startAgent(
  conversation: Conversation,
  event: AgentStarted,
  now: number,
  layout: Layout,
): Conversation {
  const ended = endCalls(conversation, event.agent_id, true);
  const roles = { ...ended.roles, [event.agent_id]: event.role };
  const turns = turnsAfterStart(ended.turns, event.agent_id, now);
  const seating = seatAgent(ended.seating, event, pinnedKeys(layout));
  return append({ ...ended, roles, turns, seating }, activityEntry(event), event.agent_id);
}

/** `conversation` with the consultation `event` asks added, or its place in line updated. */
function askConsultation(conversation: Conversation, event: ConsultationAsked): Conversation {
  const [text] = askedEntry(event.consultant, titleConsultation(event), event.position);
  const shown = conversation.asked[event.consultation];
  if (shown === undefined) {
    const asked = { ...conversation.asked, [event.consultation]: conversation.nextId };
    return append({ ...conversation, asked }, [text, "agent"], null, null, event.asker);
  }
  const entries = conversation.entries.map((entry) =>
    entry.id === shown ? { ...entry, text } : entry,
  );
  return { ...conversation, entries };
}

/** `conversation` with the answer `event` brings: its reply's start, or why it was interrupted. */
function answerConsultation(conversation: Conversation, event: ConsultationAnswered): Conversation {
  const asked = without(conversation.asked, String(event.consultation));
  return append({ ...conversation, asked }, answeredEntry(event), null, null, event.asker);
}

type Shows = {
  readonly [Type in Payload["type"]]?: (
    conversation: Conversation,
    payload: Extract<Payload, { type: Type }>,
    now: number,
    layout: Layout,
  ) => Conversation;
};

// What each event the conversation shows, logged or live, makes of it; it shows no others.
const SHOWS: Shows = {
  message_sent: (conversation, event) => append(conversation, [event.text, "prompt"], event.agent),
  assistant_message: think,
  tool_call_started: startCall,
  tool_call_finished: (conversation, event) => finishCall(conversation, event, outputEntry(event)),
  turn_started: (conversation, event, now) =>
    startTurn(conversation, event.agent_id ?? null, event.turn_id, now),
  turn_finished: finishTurn,
  error_occurred: (conversation, event) =>
    append(conversation, errorEntry(event), event.agent_id ?? null),
  agent_started: startAgent,
  agent_request: addCall,
  agent_reply: (conversation, event) => finishCall(conversation, event, activityEntry(event)),
  agent_exited: exitAgent,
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
  consultation_asked: askConsultation,
  consultation_answered: answerConsultation,
  conversation_reset: (conversation, event) =>
    append(conversation, resetEntry(event.agent), event.agent),
};

/** `conversation` with a task run's progress noted, by nobody, under its task's tab in `layout`. */
function noteProgress(
  conversation: Conversation,
  event: Parameters<typeof progressEntry>[0],
  _now: number,
  layout: Layout,
): Conversation {
  const { tasks, verification } = conversation;
  const tab = taskTabKey(
    tasks.find((each) => each.id === event.task_id),
    layout,
  );
  return append(conversation, progressEntry(event, tasks, verification.steps), null, null, tab);
}

// What each event about the state tasks' notes read makes of it, live; the log's leave it be.
const FOLLOWS: Shows = {
  tasks_changed: (conversation, event) => ({ ...conversation, tasks: event.tasks }),
  task_changed: (conversation, { task }) => ({
    ...conversation,
    tasks: conversation.tasks.map((each) => (each.id === task.id ? task : each)),
  }),
  verification_changed: (conversation, event, now) => ({
    ...conversation,
    verification: followVerification(conversation.verification, event, now),
  }),
  busy_changed: (conversation, event) => ({
    ...conversation,
    busy: { ...conversation.busy, [event.lane ?? "work"]: event.busy },
  }),
};

/**
 * What `table` makes of `conversation` once `payload` comes at `now`, its tabs following
 * `layout`; `null` if it makes nothing.
 */
function made(
  table: Shows,
  conversation: Conversation,
  payload: Payload,
  now: number,
  layout: Layout,
): Conversation | null {
  const take = table[payload.type] as
    | ((conversation: Conversation, payload: Payload, now: number, layout: Layout) => Conversation)
    | undefined;
  return take === undefined ? null : take(conversation, payload, now, layout);
}

/** The role of each of the `agents` running, by id. */
function mapRoles(agents: readonly RunningAgent[]): Readonly<Record<string, string>> {
  return Object.fromEntries(agents.map((agent) => [agent.agent_id, agent.role]));
}

/**
 * `conversation` with `payload`, read from the session's log at `now`, shown if it's shown, its
 * tabs following `layout`.
 */
function logEvent(
  conversation: Conversation,
  payload: Payload,
  now: number,
  layout: Layout,
): Conversation {
  return made(SHOWS, conversation, payload, now, layout) ?? conversation;
}

/** The verification steps `snapshot` reports, under its title and with its output. */
function readSteps(snapshot: Snapshot): StepsReport {
  const { steps_title: title, steps_output: output } = snapshot;
  return { steps: listed(snapshot.steps), title, output };
}

/** `items`, or none where a peer left them out. */
function listed<Item>(items: readonly Item[] | undefined): readonly Item[] {
  return items ?? [];
}

/**
 * The conversation `snapshot` shows at `now`: its transcript's events, as they were shown when
 * they happened, the calls of agents no longer running shown as having no result, its tasks and
 * steps named as it lists them, its running agents' roles known, and only those mid-turn running
 * turns, timed from `now` where its transcript holds none open, its busy lanes, a generation
 * after the conversation it's `replacing`, its running agents placed in the tabs `layout` gives
 * before and after its transcript.
 */
export function buildConversation(
  snapshot: Snapshot,
  now: number,
  replacing: Conversation,
  layout: Layout,
): Conversation {
  const agents = listed(snapshot.agents);
  const pinned = pinnedKeys(layout);
  const start: Conversation = {
    ...NO_CONVERSATION,
    generation: replacing.generation + 1,
    roles: mapRoles(agents),
    tasks: listed(snapshot.tasks),
    verification: followVerification(NO_VERIFICATION, readSteps(snapshot), now),
    seating: seatAgents(agents, pinned, NO_SEATING),
    busy: snapshot.busy ?? {},
    spent: snapshot.session.usage ?? {},
  };
  const shown = listed(snapshot.transcript).reduce(
    (conversation, envelope) => logEvent(conversation, envelope.payload, now, layout),
    start,
  );
  const running = new Set(agents.map((agent) => agent.agent_id));
  const stopped = endCallsWhere(shown, (call) => call.agent === null || !running.has(call.agent));
  return {
    ...stopped,
    turns: turnsRunning(stopped.turns, midTurnAgents(snapshot), now),
    seating: seatAgents(agents, pinned, stopped.seating),
  };
}

/**
 * `conversation` once the session it shows sent `payload` live at `now`: shown, its tabs
 * following `layout`, or followed where it changes the tasks and steps its notes name; the very
 * same when it changes none of them.
 */
export function applyToConversation(
  conversation: Conversation,
  payload: Payload,
  now: number,
  layout: Layout,
): Conversation {
  const followed =
    made(FOLLOWS, conversation, payload, now, layout) ??
    logEvent(conversation, payload, now, layout);
  const spent = addSpent(followed.spent, payload);
  return spent === followed.spent ? followed : { ...followed, spent };
}

/** `conversation` showing why a command was refused, `message`, as an error that's no agent's. */
export function showRefusal(conversation: Conversation, message: string): Conversation {
  return append(conversation, [message, "error"], null);
}

/**
 * What the session has spent once `payload` comes live: `spent` with the usage of a turn that
 * finished with one added; the very same otherwise.
 */
export function addSpent(spent: Usage, payload: Payload): Usage {
  return payload.type === "turn_finished" && payload.usage ? addUsage(spent, payload.usage) : spent;
}

/**
 * Who runs in `conversation` right now: the agents of its running turns, oldest first, with
 * their running tool calls.
 */
export function workingIn(conversation: Conversation): Working {
  return listWorking(conversation.turns.started, Object.values(conversation.calls));
}

/**
 * `conversation` with `envelopes`, the events of the session it shows before every one it shows,
 * read from its log at `now`, shown above its entries as they were shown when they happened, its
 * tabs following `layout`; their calls still running shown as having no result, since their
 * results, if any, are shown already. What follows its turns and calls is its own.
 */
export function conversationWithEarlier(
  conversation: Conversation,
  envelopes: readonly EventEnvelope[],
  now: number,
  layout: Layout,
): Conversation {
  const start: Conversation = {
    ...conversation,
    entries: [],
    turns: NO_TURNS,
    calls: {},
    asked: {},
  };
  const shown = envelopes.reduce(
    (earlier, envelope) => logEvent(earlier, envelope.payload, now, layout),
    start,
  );
  const earlier = endCallsWhere(shown, () => true);
  return {
    ...conversation,
    entries: [...earlier.entries, ...conversation.entries],
    nextId: earlier.nextId,
  };
}
