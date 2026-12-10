/**
 * How each entry looks in the conversation's reading column: your prompts as bubbles, messages
 * under their speaker's heading, task headers as cards, orbit's notes as notices with a status
 * icon in place of their emoji, turn rules with their tokens apart, and tool output as plain
 * text; the timeline gathers calls into groups of their own.
 */

import type { TaskState } from "../protocol";
import type { ShownStatus } from "./status";
import { findRole, findStatus } from "./tasks";
import { type RequestReply, readRequestReply, type ToolCall } from "./toolCalls";
import {
  type EntryAction,
  type EntryKind,
  type EntryParts,
  type NoticeTone,
  PLANNER,
} from "./transcript";

/** The name heading the planner's messages. */
export const PLANNER_NAME = "Planner";

/**
 * How an entry is drawn: a `prompt` bubble, a `message` row under its speaker, a `task` card, a
 * `notice` line, a `rule` across the column, or a `line` of tool output, or of a call outside a
 * group.
 */
export type EntryLook = "prompt" | "message" | "task" | "notice" | "rule" | "line";

/** The look of each kind of entry that isn't a call. */
const LOOKS: Readonly<Record<EntryKind, EntryLook>> = {
  prompt: "prompt",
  assistant: "message",
  user: "task",
  verify: "notice",
  agent: "notice",
  error: "notice",
  rule: "rule",
  error_rule: "rule",
  tool: "line",
  request: "line",
};

/** What the look reads of an entry: its kind, what choosing it does, and the task it heads. */
export interface Looked {
  readonly kind: EntryKind;
  readonly action: EntryAction;
  readonly task: string | null;
}

/**
 * How `entry` is drawn: a call, inspected, as its one line, a task's header naming no task as a
 * notice, anything else as its kind is.
 */
export function findLook(entry: Looked): EntryLook {
  if (entry.action === "inspect") {
    return "line";
  }
  const look = LOOKS[entry.kind];
  return look === "task" && entry.task === null ? "notice" : look;
}

/** What a heading reads of an entry: its kind, who it's spoken by, and the agent it's by. */
export interface Voiced {
  readonly kind: EntryKind;
  readonly speaker: string | null;
  readonly agent: string | null;
}

/**
 * Who speaks `entry`, as headings tell speakers apart: its speaker, else the planner for a
 * message or anything by an agent but your prompts; nobody for your prompts to the planner and
 * entries of no agent.
 */
function findVoice(entry: Voiced): string | null {
  if (entry.speaker !== null) {
    return entry.speaker;
  }
  const planners = entry.kind === "assistant" || (entry.agent !== null && entry.kind !== "prompt");
  return planners ? PLANNER_NAME : null;
}

/** What a heading reads of an entry: who speaks it, and how it's drawn. */
export type Headed = Voiced & Looked;

/** The looks that carry their speaker on to the next message, so it isn't headed again. */
const CARRYING: ReadonlySet<EntryLook> = new Set(["message", "line"]);

/**
 * The heading over each of `entries`, in order: its speaker's name, the planner's as `Planner`,
 * for a message after an entry someone else speaks, or one drawn as neither a message nor a
 * line, such as a notice; none otherwise.
 */
export function nameHeadings(entries: readonly Headed[]): (string | null)[] {
  const carried = entries.map((entry) => (CARRYING.has(findLook(entry)) ? findVoice(entry) : null));
  return entries.map((entry, index) => {
    const voice = findVoice(entry);
    return entry.kind !== "assistant" || voice === carried[index - 1] ? null : voice;
  });
}

/** The heading over each of `entries` that has one, by the entry's id, as `nameHeadings` says. */
export function nameHeadingsById(
  entries: readonly (Headed & { readonly id: number })[],
): ReadonlyMap<number, string | null> {
  const headings = nameHeadings(entries);
  return new Map(entries.map((entry, index) => [entry.id, headings[index] ?? null]));
}

/**
 * A request to orbit as its line words it: who `asker` is, its `words`, `<asker> asked orbit`,
 * the `tool` it asks, and how orbit's `reply` stands.
 */
export interface RequestLine {
  readonly asker: string;
  readonly words: string;
  readonly tool: string;
  readonly reply: RequestReply;
}

/**
 * The line of `entry`'s request `call` to orbit, its asker named as headings name its speaker:
 * its speaker, else the planner, as `Planner`.
 */
export function readRequestLine(entry: Voiced, call: ToolCall): RequestLine {
  const asker = findVoice(entry) ?? PLANNER_NAME;
  return {
    asker,
    words: `${asker} asked orbit`,
    tool: call.name,
    reply: readRequestReply(call),
  };
}

/**
 * The role tag beside `heading`, over an entry by `agent`: its role, while `roles` know it; none
 * for no heading, the planner's, or an agent of no known role.
 */
export function findRoleTag(
  heading: string | null,
  agent: string | null,
  roles: Readonly<Record<string, string>>,
): string | null {
  if (heading === null || heading === PLANNER_NAME || agent === null) {
    return null;
  }
  return roles[agent] ?? null;
}

/**
 * The role of the speaker an entry by `agent` is headed by, as `roles` know it: the planner for
 * no agent, else its role, or its `speaker`'s name while its role isn't known.
 */
export function findHeadingRole(
  agent: string | null,
  speaker: string | null,
  roles: Readonly<Record<string, string>>,
): string {
  if (agent === null) {
    return PLANNER;
  }
  return roles[agent] ?? speaker ?? PLANNER;
}

/** A notice as it's drawn: the status its `icon` shows, if any, its `tone`, and its `words`. */
export interface NoticeShown {
  readonly icon: ShownStatus | null;
  readonly tone: NoticeTone;
  readonly words: string;
}

/** What the drawing of a notice, rule or card reads of an entry: its text and its parts. */
export interface Parted {
  readonly text: string;
  readonly parts: EntryParts | null;
}

/**
 * The notice `entry` draws: its parts' words, in their tone, with their status's icon, if any;
 * its text, plain, without a notice's parts.
 */
export function readNotice(entry: Parted): NoticeShown {
  const { text, parts } = entry;
  if (parts?.part !== "notice") {
    return { icon: null, tone: "plain", words: text };
  }
  return { icon: parts.status, tone: parts.tone, words: parts.words };
}

/** A rule as it's drawn: its `words`, and the `tokens` its turn read and wrote, if it says. */
export interface RuleShown {
  readonly words: string;
  readonly tokens: string | null;
}

/** The rule `entry` draws: its parts' words and tokens; its text alone without a rule's parts. */
export function readRule(entry: Parted): RuleShown {
  const { text, parts } = entry;
  return parts?.part === "rule"
    ? { words: parts.words, tokens: parts.tokens }
    : { words: text, tokens: null };
}

/**
 * A task's header as its card draws it: the `status` of the task, while the list holds it, its
 * `id` (`Task 8`), its `title`, and the `role` it takes, while known.
 */
export interface TaskCard {
  readonly status: ShownStatus | null;
  readonly id: string;
  readonly title: string;
  readonly role: string | null;
}

/**
 * The card of the task's `header`, titled by its parts, else its text, naming the task it heads,
 * as the list holds that task now, `state`, if it does.
 */
export function readTaskCard(
  header: Parted & { readonly task: string | null },
  state: TaskState | null,
): TaskCard {
  const { text, parts, task } = header;
  return {
    status: state === null ? null : findStatus(state),
    id: task === null ? "Task" : `Task ${task}`,
    title: parts?.part === "header" ? parts.title : text,
    role: state === null ? null : findRole(state),
  };
}

/** The task among `tasks` that `entry` heads, if it's a header the list holds the task of. */
export function findHeadedTask(
  entry: { readonly task: string | null },
  tasks: readonly TaskState[],
): TaskState | null {
  return entry.task === null ? null : (tasks.find((each) => each.id === entry.task) ?? null);
}

/** The name of the caret button of an entry expanded, which collapses it. */
export const COLLAPSE_LABEL = "Collapse";

/** The accessible name of the list of a group's requests to orbit. */
export const REQUESTS_LABEL = "Requests to orbit";
