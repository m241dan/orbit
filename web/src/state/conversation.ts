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
  TaskListChanged,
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
  endToolCall,
  finishToolCall,
  readCallKind,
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

export interface Entry {
  readonly id: number;
  readonly seq: number | null;
  readonly text: string;
  readonly kind: EntryKind;
  readonly parts: EntryParts | null;
  readonly agent: string | null;
  readonly turn: string | null;
  readonly speaker: string | null;
  readonly action: EntryAction;
  readonly call: ToolCall | null;
  readonly tab: string | null;
  readonly task: string | null;
  readonly scope: Scope;
}

export const MAX_ENTRIES = 3000;

interface RunningCall extends StartedCall {
  readonly entry: number;
}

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

function callKey(agent: string | null, id: string, kind: ToolCall["kind"]): string {
  return JSON.stringify([agent, id, kind]);
}

function speakerIn(conversation: Conversation, agent: string | null): string | null {
  const speaker = nameSpeaker(agent, conversation.roles);
  return speaker === null ? null : (conversation.seating.names[speaker] ?? speaker);
}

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

/** Entries arrays still being built, grown in place so building is linear in the events shown. */
const BUILDING = new WeakSet<readonly Entry[]>();

function startBuilding(): readonly Entry[] {
  const entries: Entry[] = [];
  BUILDING.add(entries);
  return entries;
}

function stopBuilding(entries: readonly Entry[]): readonly Entry[] {
  BUILDING.delete(entries);
  return entries;
}

function appendEntry(entries: readonly Entry[], entry: Entry): readonly Entry[] {
  if (!BUILDING.has(entries)) {
    return [...entries, entry];
  }
  (entries as Entry[]).push(entry);
  return entries;
}

function replaceAt(entries: readonly Entry[], index: number, entry: Entry): readonly Entry[] {
  if (!BUILDING.has(entries)) {
    return entries.with(index, entry);
  }
  (entries as Entry[])[index] = entry;
  return entries;
}

function findEntryIndex(conversation: Conversation, id: number): number {
  const { entries, nextId } = conversation;
  const guess = entries.length - (nextId - id);
  return entries[guess]?.id === id ? guess : entries.findIndex((entry) => entry.id === id);
}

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

function dropOldest(conversation: Conversation): Conversation {
  const { entries } = conversation;
  if (entries.length <= MAX_ENTRIES || BUILDING.has(entries)) {
    return conversation;
  }
  const start = entries.length - MAX_ENTRIES;
  return forgetEntries({ ...conversation, entries: entries.slice(start) }, entries.slice(0, start));
}

function dropNewest(conversation: Conversation): Conversation {
  const { entries } = conversation;
  if (entries.length <= MAX_ENTRIES) {
    return conversation;
  }
  const kept = entries.slice(0, MAX_ENTRIES);
  return forgetEntries({ ...conversation, entries: kept }, entries.slice(MAX_ENTRIES));
}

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

export function isOldestDropped(before: readonly Entry[], after: readonly Entry[]): boolean {
  const first = before[0];
  return first !== undefined && after[0]?.id !== first.id;
}

export function findOldestSeq(entries: readonly Entry[], tab: string | null = null): number | null {
  const shows = (entry: Entry) => (tab === null ? entry.scope === "all" : entry.tab === tab);
  return entries.find((entry) => entry.seq !== null && shows(entry))?.seq ?? null;
}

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

function showCall(conversation: Conversation, running: RunningCall): Conversation {
  return patchEntry(conversation, running.entry, inspectCall(running.call));
}

function inspectCall(call: ToolCall): Pick<Entry, "kind" | "action" | "call"> {
  return { kind: readCallKind(call), action: "inspect", call };
}

function startCall(conversation: Conversation, event: ToolCallStarted, now: number): Conversation {
  const turns = turnOutput(conversation.turns, event.agent_id ?? null, event.turn_id, "tool");
  return addCall({ ...conversation, turns }, event, now);
}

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

function endCallsWhere(
  conversation: Conversation,
  ending: (running: RunningCall) => boolean,
): Conversation {
  const ended = Object.values(conversation.calls).filter(ending);
  const calls = Object.fromEntries(
    Object.entries(conversation.calls).filter(([, running]) => !ending(running)),
  );
  const patches = new Map(
    ended.map((running) => [running.entry, inspectCall(endToolCall(running.call))]),
  );
  return patchEntries({ ...conversation, calls }, patches);
}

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

function promote(conversation: Conversation, answer: readonly number[]): Conversation {
  const bright: Partial<Entry> = { turn: null };
  return patchEntries(conversation, new Map(answer.map((id) => [id, bright])));
}

function startTurn(
  conversation: Conversation,
  agent: string | null,
  turn: string,
  now: number,
): Conversation {
  const ended = endCalls(conversation, agent, false);
  return { ...ended, turns: turnsAfterTurnStart(conversation.turns, agent, turn, now) };
}

function finishTurn(conversation: Conversation, event: TurnFinished, now: number): Conversation {
  const agent = event.agent_id ?? null;
  const [turns, finished] = turnsAfterFinish(conversation.turns, event, now);
  const ended = promote(endCalls(conversation, agent, false), finished.answer);
  const rule = turnRuleEntry(event, finished.elapsed, speakerIn(ended, agent));
  return append({ ...ended, turns }, rule, agent);
}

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

function replaceRule(conversation: Conversation, agent: string, shown: Shown): Conversation {
  const { text, kind, parts } = shown;
  const latest = conversation.entries.findLast(
    (entry) => entry.agent === agent && (entry.kind === "rule" || entry.kind === "error_rule"),
  );
  return latest === undefined
    ? conversation
    : patchEntry(conversation, latest.id, { text, kind, parts });
}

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

function askConsultation(conversation: Conversation, event: ConsultationAsked): Conversation {
  const entry = askedEntry(event.consultant, titleConsultation(event), event.position);
  const shown = conversation.asked[event.consultation];
  if (shown === undefined) {
    const asked = { ...conversation.asked, [event.consultation]: conversation.nextId };
    return append({ ...conversation, asked }, entry, null, null, event.asker);
  }
  return patchEntry(conversation, shown, { text: entry.text, parts: entry.parts });
}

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

const FOLLOWS_LIVE_ONLY: Shows = {
  tasks_changed: (conversation, event) => ({ ...conversation, tasks: event.tasks }),
  task_list_changed: (conversation, event) => ({
    ...conversation,
    tasks: applyListChange(conversation.tasks, event),
  }),
  task_changed: (conversation, { task }) => showTasks(conversation, [task]),
  verification_changed: (conversation, event, now) => ({
    ...conversation,
    verification: followVerification(conversation.verification, event, now),
  }),
  busy_changed: (conversation, event) => markBusy(conversation, event.lane ?? "work", event.busy),
};

function replaceTask(tasks: readonly TaskState[], task: TaskState): readonly TaskState[] {
  return tasks.map((each) => (each.id === task.id ? task : each));
}

/** `tasks` as `change` leaves them: its order's tasks, each its changed one or else the one
 * `tasks` holds, leaving out any id neither holds. */
export function applyListChange(
  tasks: readonly TaskState[],
  change: TaskListChanged,
): readonly TaskState[] {
  const known = new Map([...tasks, ...(change.changed ?? [])].map((task) => [task.id, task]));
  return change.order.flatMap((id) => known.get(id) ?? []);
}

export function showTasks(conversation: Conversation, tasks: readonly TaskState[]): Conversation {
  return { ...conversation, tasks: tasks.reduce(replaceTask, conversation.tasks) };
}

export function markBusy(conversation: Conversation, lane: string, busy: boolean): Conversation {
  return { ...conversation, busy: { ...conversation.busy, [lane]: busy } };
}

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

function mapRoles(agents: readonly RunningAgent[]): Readonly<Record<string, string>> {
  return Object.fromEntries(agents.map((agent) => [agent.agent_id, agent.role]));
}

function logEvent(
  conversation: Conversation,
  envelope: EventEnvelope,
  now: number,
  layout: Layout,
): Conversation {
  const noted = { ...conversation, seq: envelope.seq };
  return made(SHOWS, noted, envelope.payload, now, layout) ?? conversation;
}

function readSteps(snapshot: Snapshot): StepsReport {
  const { steps_title: title, steps_output: output } = snapshot;
  return { steps: listed(snapshot.steps), title, output };
}

function listed<Item>(items: readonly Item[] | undefined): readonly Item[] {
  return items ?? [];
}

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

export function applyToConversation(
  conversation: Conversation,
  payload: Payload,
  now: number,
  layout: Layout,
  seq: number | null = null,
): Conversation {
  const followed =
    made(FOLLOWS_LIVE_ONLY, conversation, payload, now, layout) ??
    made(SHOWS, { ...conversation, seq }, payload, now, layout) ??
    conversation;
  const spent = addSpent(followed.spent, payload);
  return spent === followed.spent ? followed : { ...followed, spent };
}

export function showRefusal(conversation: Conversation, message: string): Conversation {
  return append({ ...conversation, seq: null }, showNotice("error", message), null);
}

function addSpent(spent: Usage, payload: Payload): Usage {
  return payload.type === "turn_finished" && payload.usage ? addUsage(spent, payload.usage) : spent;
}

function workingIn(conversation: Conversation): Working {
  return listWorking(conversation.turns.started, Object.values(conversation.calls));
}

export function listTabWorking(conversation: Conversation, key: string | null): Working {
  const working = workingIn(conversation);
  return key === null
    ? working
    : working.filter((running) => tabKey(running.agent, conversation.seating) === key);
}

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

function findSortingSeq(entry: Entry): number {
  return entry.seq ?? Number.MIN_SAFE_INTEGER;
}

function findFirstShared(entries: readonly Entry[]): number {
  const index = entries.findIndex((entry) => entry.scope === "all");
  return index === -1 ? entries.length : index;
}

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

interface ShownSeqs {
  readonly shared: number;
  readonly confined: ReadonlySet<number | null>;
}

function findShownSeqs(entries: readonly Entry[], split: number): ShownSeqs {
  return {
    shared: findOldestSeq(entries) ?? Number.POSITIVE_INFINITY,
    confined: new Set(entries.slice(0, split).map((entry) => entry.seq)),
  };
}

function isShownAlready(entry: Entry, shown: ShownSeqs): boolean {
  return entry.seq !== null && (entry.seq >= shown.shared || shown.confined.has(entry.seq));
}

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
