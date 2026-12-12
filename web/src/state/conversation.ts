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
import { showPrompt } from "../view/attachments";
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
  type Scope,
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
  type EntryParts,
  errorEntry,
  nameSpeaker,
  outputEntry,
  type Shown,
  showNotice,
  showPlain,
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
import { findById } from "./ids";

/**
 * An entry of the conversation, under its `id`: its `text`, the `kind` it's styled as, the
 * `agent` it's by, if any, and who it's spoken by, `speaker`. An agent's message thinking out
 * loud keeps the `turn` it's from, and is drawn dim, until it's found to be the turn's final
 * answer. A call's line turns its spinner at `spinner`, its place in the text, while it runs,
 * and is inspected when chosen, as its `action` says, where any other entry collapses or expands;
 * it keeps its `call`, as it stands, for the detail pane. It goes under the tab keyed `tab`, and
 * All; under All alone when that's `null`. It notes the `seq` of the event that added it, so
 * paging back can ask again for the events before it once older entries are dropped; `null` for
 * one no event added, such as a refusal. A task's header names the `task` it heads, so it can
 * show where the task stands now; any other entry names none. A notice, rule or task header keeps
 * the `parts` it's drawn from beside its text; any other entry has none. Its `scope` says whether
 * it shows under All too, or, brought by a page of its role's own events, under its tab alone;
 * those confined to their tab sit above every other entry, in the order of their seqs.
 */
export interface Entry {
  readonly id: number;
  readonly seq: number | null;
  readonly text: string;
  readonly kind: EntryKind;
  readonly parts: EntryParts | null;
  readonly agent: string | null;
  readonly turn: string | null;
  readonly speaker: string | null;
  readonly spinner: number | null;
  readonly action: EntryAction;
  readonly call: ToolCall | null;
  readonly tab: string | null;
  readonly task: string | null;
  readonly scope: Scope;
}

/**
 * How many entries the conversation keeps. Appending past it drops the oldest, which paging
 * back asks for again; a page prepended past it drops the newest, so where the user reads, at
 * the top, stays put.
 */
export const MAX_ENTRIES = 3000;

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
 * from what its Snapshot says it saved and adds each turn that finishes live. The entries an
 * event adds note its `seq`, the seq of the event shown last; `null` before any, or once a
 * refusal is shown.
 */
export interface Conversation {
  readonly generation: number;
  readonly entries: readonly Entry[];
  readonly nextId: number;
  readonly seq: number | null;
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
  seq: null,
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
  const { text, kind, parts } = shown;
  const speaker = speakerIn(conversation, agent);
  const id = conversation.nextId;
  const entry: Entry = {
    id,
    seq: conversation.seq,
    text,
    kind,
    parts,
    agent,
    turn,
    speaker,
    spinner: null,
    action: "toggle",
    call: null,
    tab,
    task: null,
    scope: "all",
  };
  return dropOldest({
    ...conversation,
    entries: appendEntry(conversation.entries, entry),
    nextId: conversation.nextId + 1,
  });
}

/**
 * The entries arrays a build of the conversation from a log alone holds, which grow and change
 * in place while it runs, so building is linear in the events it shows.
 */
const BUILDING = new WeakSet<readonly Entry[]>();

/** A new, empty entries array, grown in place until `stopBuilding` hands it on. */
function startBuilding(): readonly Entry[] {
  const entries: Entry[] = [];
  BUILDING.add(entries);
  return entries;
}

/** `entries`, built, no longer grown in place, so it can be handed on as a value. */
function stopBuilding(entries: readonly Entry[]): readonly Entry[] {
  BUILDING.delete(entries);
  return entries;
}

/** `entries` with `entry` after them: in place while they're being built, else a copy. */
function appendEntry(entries: readonly Entry[], entry: Entry): readonly Entry[] {
  if (!BUILDING.has(entries)) {
    return [...entries, entry];
  }
  (entries as Entry[]).push(entry);
  return entries;
}

/** `entries` with the one at `index` replaced by `entry`: in place while they're being built. */
function replaceAt(entries: readonly Entry[], index: number, entry: Entry): readonly Entry[] {
  if (!BUILDING.has(entries)) {
    return entries.with(index, entry);
  }
  (entries as Entry[])[index] = entry;
  return entries;
}

/**
 * Where the entry `id` is among `conversation`'s entries; `-1` if they hold none. Entries
 * appended since the last page took their ids in order, so their place is found without a search.
 */
function findEntryIndex(conversation: Conversation, id: number): number {
  const { entries, nextId } = conversation;
  const guess = entries.length - (nextId - id);
  return entries[guess]?.id === id ? guess : entries.findIndex((entry) => entry.id === id);
}

/** `conversation` with the entry `id` changed as `patch` says; as it is when it holds none. */
function patchEntry(conversation: Conversation, id: number, patch: Partial<Entry>): Conversation {
  const index = findEntryIndex(conversation, id);
  const entry = conversation.entries[index];
  if (entry === undefined) {
    return conversation;
  }
  return {
    ...conversation,
    entries: replaceAt(conversation.entries, index, { ...entry, ...patch }),
  };
}

/**
 * `conversation` with each entry `patches` holds changed as its patch says, in one pass over its
 * entries when it changes several of them live; the entries it doesn't hold are left out.
 */
function patchEntries(
  conversation: Conversation,
  patches: ReadonlyMap<number, Partial<Entry>>,
): Conversation {
  if (patches.size > 1 && !BUILDING.has(conversation.entries)) {
    const entries = conversation.entries.map((entry) => {
      const patch = patches.get(entry.id);
      return patch === undefined ? entry : { ...entry, ...patch };
    });
    return { ...conversation, entries };
  }
  return [...patches].reduce(
    (patched, [id, patch]) => patchEntry(patched, id, patch),
    conversation,
  );
}

/**
 * `conversation` holding its newest `MAX_ENTRIES` entries, what pointed at those it dropped
 * forgotten; as it is while it's being built, or holds no more.
 */
function dropOldest(conversation: Conversation): Conversation {
  const { entries } = conversation;
  if (entries.length <= MAX_ENTRIES || BUILDING.has(entries)) {
    return conversation;
  }
  const start = entries.length - MAX_ENTRIES;
  return forgetEntries({ ...conversation, entries: entries.slice(start) }, entries.slice(0, start));
}

/** `conversation` holding its oldest `MAX_ENTRIES` entries, what pointed at the others forgotten. */
function dropNewest(conversation: Conversation): Conversation {
  const { entries } = conversation;
  if (entries.length <= MAX_ENTRIES) {
    return conversation;
  }
  const kept = entries.slice(0, MAX_ENTRIES);
  return forgetEntries({ ...conversation, entries: kept }, entries.slice(MAX_ENTRIES));
}

/**
 * `conversation` once the entries `dropped` are: the calls they showed no longer running there,
 * so a call finishing later shows as output of its own, and the consultations they showed as
 * asked no longer updated there.
 */
function forgetEntries(conversation: Conversation, dropped: readonly Entry[]): Conversation {
  const ids = new Set(dropped.map((entry) => entry.id));
  const calls = Object.fromEntries(
    Object.entries(conversation.calls).filter(([, running]) => !ids.has(running.entry)),
  );
  const asked = Object.fromEntries(
    Object.entries(conversation.asked).filter(([, id]) => !ids.has(id)),
  );
  return { ...conversation, calls, asked };
}

/**
 * Whether entries were dropped from the front of `before`, the conversation's entries before a
 * live event, to give `after`, as appending past `MAX_ENTRIES` drops them.
 */
export function isOldestDropped(before: readonly Entry[], after: readonly Entry[]): boolean {
  const first = before[0];
  return first !== undefined && after[0]?.id !== first.id;
}

/**
 * The seq of the oldest event `entries` show under All (`null`), or under the tab keyed `tab`;
 * `null` when no event added any of them. Each tab shows its entries in the order of their seqs.
 */
export function findOldestSeq(entries: readonly Entry[], tab: string | null = null): number | null {
  const shows = (entry: Entry) => (tab === null ? entry.scope === "all" : entry.tab === tab);
  return entries.find((entry) => entry.seq !== null && shows(entry))?.seq ?? null;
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
  return append(
    { ...conversation, turns },
    showPlain(event.text, "assistant"),
    agent,
    event.turn_id,
  );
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
  const added = append({ ...conversation, calls }, showPlain("", "tool"), agent);
  return showCall(added, running);
}

/** `conversation` with the entry of `running` showing its call as it stands, if it holds it. */
function showCall(conversation: Conversation, running: RunningCall): Conversation {
  return patchEntry(conversation, running.entry, describeRunning(conversation, running));
}

/** How the entry of `running` shows its call in `conversation`, as it stands. */
function describeRunning(conversation: Conversation, running: RunningCall): Partial<Entry> {
  return describeCall(running.call, callLine(running.call, nameIn(conversation, running.agent)));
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
  const patches = new Map(
    ended.map((running) => [
      running.entry,
      describeRunning(conversation, { ...running, call: endToolCall(running.call) }),
    ]),
  );
  return patchEntries({ ...conversation, calls }, patches);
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
  const bright: Partial<Entry> = { turn: null };
  return patchEntries(conversation, new Map(answer.map((id) => [id, bright])));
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
  const { text, kind, parts } = shown;
  const latest = conversation.entries.findLast(
    (entry) => entry.agent === agent && (entry.kind === "rule" || entry.kind === "error_rule"),
  );
  return latest === undefined
    ? conversation
    : patchEntry(conversation, latest.id, { text, kind, parts });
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
  const entry = askedEntry(event.consultant, titleConsultation(event), event.position);
  const shown = conversation.asked[event.consultation];
  if (shown === undefined) {
    const asked = { ...conversation.asked, [event.consultation]: conversation.nextId };
    return append({ ...conversation, asked }, entry, null, null, event.asker);
  }
  return patchEntry(conversation, shown, { text: entry.text, parts: entry.parts });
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
  message_sent: (conversation, event) =>
    append(conversation, showPrompt(event.text, event.attachments ?? []), event.agent),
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

/**
 * `conversation` with a task run's progress noted, by nobody, under its task's tab in `layout`,
 * its header naming the task it heads.
 */
function noteProgress(
  conversation: Conversation,
  event: Parameters<typeof progressEntry>[0],
  _now: number,
  layout: Layout,
): Conversation {
  const { tasks, verification } = conversation;
  const tab = taskTabKey(findById(tasks, event.task_id), layout);
  const noted = append(
    conversation,
    progressEntry(event, tasks, verification.steps),
    null,
    null,
    tab,
  );
  return event.type === "task_started"
    ? patchEntry(noted, conversation.nextId, { task: event.task_id })
    : noted;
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
  busy_changed: (conversation, event) => markBusy(conversation, event.lane ?? "work", event.busy),
};

/** `conversation` with `lane` marked `busy`, or no longer. */
export function markBusy(conversation: Conversation, lane: string, busy: boolean): Conversation {
  return { ...conversation, busy: { ...conversation.busy, [lane]: busy } };
}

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
 * `conversation` with `envelope`, read from the session's log at `now`, shown if it's shown, its
 * tabs following `layout`.
 */
function logEvent(
  conversation: Conversation,
  envelope: EventEnvelope,
  now: number,
  layout: Layout,
): Conversation {
  const noted = { ...conversation, seq: envelope.seq };
  return made(SHOWS, noted, envelope.payload, now, layout) ?? conversation;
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
    entries: startBuilding(),
    roles: mapRoles(agents),
    tasks: listed(snapshot.tasks),
    verification: followVerification(NO_VERIFICATION, readSteps(snapshot), now),
    seating: seatAgents(agents, pinned, NO_SEATING),
    busy: snapshot.busy ?? {},
    spent: snapshot.session.usage ?? {},
  };
  const shown = listed(snapshot.transcript).reduce(
    (conversation, envelope) => logEvent(conversation, envelope, now, layout),
    start,
  );
  const running = new Set(agents.map((agent) => agent.agent_id));
  const ended = endCallsWhere(shown, (call) => call.agent === null || !running.has(call.agent));
  const stopped = dropOldest({ ...ended, entries: stopBuilding(ended.entries) });
  return {
    ...stopped,
    turns: turnsRunning(stopped.turns, midTurnAgents(snapshot), now),
    seating: seatAgents(agents, pinned, stopped.seating),
  };
}

/**
 * `conversation` once the session it shows sent `payload` live at `now`, at `seq` in its
 * stream: shown, its tabs following `layout`, or followed where it changes the tasks and steps
 * its notes name; the very same when it changes none of them. Past `MAX_ENTRIES`, its oldest
 * entries are dropped.
 */
export function applyToConversation(
  conversation: Conversation,
  payload: Payload,
  now: number,
  layout: Layout,
  seq: number | null = null,
): Conversation {
  const followed =
    made(FOLLOWS, conversation, payload, now, layout) ??
    made(SHOWS, { ...conversation, seq }, payload, now, layout) ??
    conversation;
  const spent = addSpent(followed.spent, payload);
  return spent === followed.spent ? followed : { ...followed, spent };
}

/** `conversation` showing why a command was refused, `message`, as an error that's no agent's. */
export function showRefusal(conversation: Conversation, message: string): Conversation {
  return append({ ...conversation, seq: null }, showNotice("error", message), null);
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
 * Who runs in `conversation` under the tab keyed `key`, as the TUI's working row shows them:
 * everyone under All (`null`), else the agents whose entries go under that tab.
 */
export function listTabWorking(conversation: Conversation, key: string | null): Working {
  const working = workingIn(conversation);
  return key === null
    ? working
    : working.filter((running) => tabKey(running.agent, conversation.seating) === key);
}

/**
 * The entries `envelopes`, events of the session `conversation` shows, read from its log at
 * `now`, show as they were shown when they happened, its tabs following `layout`, their calls
 * still running shown as having no result; with the id the next entry takes after them.
 */
function buildEarlier(
  conversation: Conversation,
  envelopes: readonly EventEnvelope[],
  now: number,
  layout: Layout,
): Pick<Conversation, "entries" | "nextId"> {
  const start: Conversation = {
    ...conversation,
    entries: startBuilding(),
    turns: NO_TURNS,
    calls: {},
    asked: {},
  };
  const shown = envelopes.reduce(
    (earlier, envelope) => logEvent(earlier, envelope, now, layout),
    start,
  );
  const earlier = endCallsWhere(shown, () => true);
  return { entries: stopBuilding(earlier.entries), nextId: earlier.nextId };
}

/** The seq `entry` sorts by among those confined to their tab: first when no event added it. */
function findSortingSeq(entry: Entry): number {
  return entry.seq ?? Number.MIN_SAFE_INTEGER;
}

/** Where the first of `entries` that shows under All too sits; past them all when none does. */
function findFirstShared(entries: readonly Entry[]): number {
  const index = entries.findIndex((entry) => entry.scope === "all");
  return index === -1 ? entries.length : index;
}

/**
 * `conversation` with `envelopes`, the events of the session it shows before every one it shows
 * under All, read from its log at `now`, shown as they were shown when they happened, its tabs
 * following `layout`; their calls still running shown as having no result, since their results,
 * if any, are shown already. What follows its turns and calls is its own. They go below the
 * entries confined to their tab, those of which from the oldest of `envelopes` on they replace,
 * so no event shows twice in a tab. Past `MAX_ENTRIES`, its newest entries are dropped, leaving
 * those the user pages back through.
 */
export function conversationWithEarlier(
  conversation: Conversation,
  envelopes: readonly EventEnvelope[],
  now: number,
  layout: Layout,
): Conversation {
  const earlier = buildEarlier(conversation, envelopes, now, layout);
  const { entries } = conversation;
  const split = findFirstShared(entries);
  const oldest = envelopes[0]?.seq ?? Number.POSITIVE_INFINITY;
  const confined = entries
    .slice(0, split)
    .filter((entry) => entry.seq === null || entry.seq < oldest);
  return dropNewest({
    ...conversation,
    entries: [...confined, ...earlier.entries, ...entries.slice(split)],
    nextId: earlier.nextId,
  });
}

/** The events a conversation shows: under All from the seq `shared` on, and `confined` to tabs. */
interface ShownSeqs {
  readonly shared: number;
  readonly confined: ReadonlySet<number | null>;
}

/** The seqs `entries`, whose first shown under All too sits at `split`, show already. */
function findShownSeqs(entries: readonly Entry[], split: number): ShownSeqs {
  return {
    shared: findOldestSeq(entries) ?? Number.POSITIVE_INFINITY,
    confined: new Set(entries.slice(0, split).map((entry) => entry.seq)),
  };
}

/** Whether `entry`, added by an event, shows an event `shown` holds already. */
function isShownAlready(entry: Entry, shown: ShownSeqs): boolean {
  return entry.seq !== null && (entry.seq >= shown.shared || shown.confined.has(entry.seq));
}

/**
 * `conversation` with `envelopes`, the events of the conversational role `role` before every one
 * its tab shows, read from its log at `now` as `conversationWithEarlier` reads them, shown under
 * its tab alone, above every entry shown under All, in the order of their seqs among the others
 * confined to their tab; those its tab rule puts under another tab, as from a peer that doesn't
 * page by role, show nowhere. Those of events it shows already, under All or confined to a tab,
 * are dropped, so no event shows twice in a tab. Past `MAX_ENTRIES`, its newest entries are
 * dropped.
 */
export function prependRoleEarlier(
  conversation: Conversation,
  role: string,
  envelopes: readonly EventEnvelope[],
  now: number,
  layout: Layout,
): Conversation {
  const earlier = buildEarlier(conversation, envelopes, now, layout);
  const { entries } = conversation;
  const split = findFirstShared(entries);
  const shown = findShownSeqs(entries, split);
  const brought = earlier.entries
    .filter((entry) => entry.tab === role && !isShownAlready(entry, shown))
    .map((entry): Entry => ({ ...entry, scope: "tab" }));
  const confined = [...brought, ...entries.slice(0, split)].sort(
    (one, other) => findSortingSeq(one) - findSortingSeq(other),
  );
  return dropNewest({
    ...conversation,
    entries: [...confined, ...entries.slice(split)],
    nextId: earlier.nextId,
  });
}
