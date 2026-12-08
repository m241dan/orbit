/**
 * How each entry looks in the conversation's reading column: your prompts as bubbles, messages
 * under their speaker's heading, task headers as cards, orbit's notes as notices with a status
 * icon in place of their emoji, turn rules with their tokens apart, and tool output as plain
 * text; the timeline gathers calls into groups of their own.
 */

import type { TaskState } from "../protocol";
import type { ShownStatus } from "./status";
import { findStatus } from "./tasks";
import { type EntryAction, type EntryKind, PLANNER } from "./transcript";

/** The name heading the planner's messages. */
export const PLANNER_NAME = "Planner";

/** The role a task takes when it names none. */
const DEFAULT_ROLE = "coder";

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

/**
 * The heading over each of `entries`, in order: its speaker's name, the planner's as `Planner`,
 * for a message after an entry someone else speaks; none otherwise.
 */
export function nameHeadings(entries: readonly Voiced[]): (string | null)[] {
  const voices = entries.map(findVoice);
  return entries.map((entry, index) => {
    const voice = voices[index] ?? null;
    return entry.kind !== "assistant" || voice === voices[index - 1] ? null : voice;
  });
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

/** A notice's tone: plain, a warning, or an error. */
export type NoticeTone = "plain" | "warn" | "error";

/** A notice as it's drawn: the status its `icon` shows, if any, its `tone`, and its `words`. */
export interface NoticeShown {
  readonly icon: ShownStatus | null;
  readonly tone: NoticeTone;
  readonly words: string;
}

/** The glyphs notices' wording leads with, and the status icon each gives way to, if any. */
const GLYPHS: readonly (readonly [glyph: string, icon: ShownStatus | null])[] = [
  ["✅ ", "passed"],
  ["❌ ", "failed"],
  ["⇢ ", "completed"],
  ["🏳 ", "gave_up"],
  ["⏩ ", "skipped"],
  ["⚠ ", null],
  ["🔍 ", null],
  ["▶ ", null],
  ["📌 ", null],
  ["→ ", null],
  ["↩ ", null],
];

/**
 * The notice an entry of `kind` showing `text` draws: its leading glyph dropped for the status
 * icon it stands for, if any, in an error's tone, a warning's where it leads with `⚠`, else plain.
 */
export function readNotice(kind: EntryKind, text: string): NoticeShown {
  const found = GLYPHS.find(([glyph]) => text.startsWith(glyph));
  const words = found === undefined ? text : text.slice(found[0].length);
  const warned = found?.[0] === "⚠ ";
  const tone: NoticeTone = kind === "error" ? "error" : warned ? "warn" : "plain";
  return { icon: found?.[1] ?? null, tone, words };
}

/** A rule as it's drawn: its `words`, and the `tokens` its turn read and wrote, if it says. */
export interface RuleShown {
  readonly words: string;
  readonly tokens: string | null;
}

/** The rule `text` draws, its tokens, the last part when it starts with `↑`, set apart. */
export function readRule(text: string): RuleShown {
  const parts = text.split(" · ");
  const words = parts.slice(0, -1);
  const last = parts.slice(-1).join("");
  if (words.length === 0 || !last.startsWith("↑")) {
    return { words: text, tokens: null };
  }
  return { words: words.join(" · "), tokens: last };
}

/**
 * A task's header as its card draws it: the `status` of the task, while the list holds it, its
 * `id` (`Task 8`), its `title`, the rest of its header, and the `role` it takes, while known.
 */
export interface TaskCard {
  readonly status: ShownStatus | null;
  readonly id: string;
  readonly title: string;
  readonly role: string | null;
}

/**
 * The card of the task's `header`, its text and the task it heads, as the list holds that task
 * now, `state`, if it does.
 */
export function readTaskCard(
  header: { readonly text: string; readonly task: string | null },
  state: TaskState | null,
): TaskCard {
  const { text, task } = header;
  const id = task === null ? "Task" : `Task ${task}`;
  const rest = text.startsWith(id) ? text.slice(id.length) : text;
  return {
    status: state === null ? null : findStatus(state),
    id,
    title: rest.startsWith(": ") ? rest.slice(2) : rest,
    role: state === null ? null : (state.task.role ?? DEFAULT_ROLE),
  };
}

/** The task among `tasks` that `entry` heads, if it's a header the list holds the task of. */
export function findHeadedTask(
  entry: { readonly task: string | null },
  tasks: readonly TaskState[],
): TaskState | null {
  return entry.task === null ? null : (tasks.find((each) => each.id === entry.task) ?? null);
}
