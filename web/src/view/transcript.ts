/**
 * What each piece of a conversation reads as, ported from `orbit.tui.view.transcript`: the kinds
 * entries are styled as, their text, who speaks them, and how a long prompt collapses.
 */

import type {
  AgentReply,
  AgentStarted,
  ConsultationAnswered,
  ConsultationAsked,
  ErrorOccurred,
  LogGap,
  Notice,
  ProgressNoted,
  StartupChecked,
  TaskGaveUp,
  TaskMerged,
  ToolCallFinished,
} from "../protocol";
import { countNoun, ordinal } from "./workspaces";

/** How an entry is styled, as the TUI's `EntryKind`. */
export type EntryKind =
  | "user"
  | "prompt"
  | "assistant"
  | "tool"
  | "verify"
  | "agent"
  | "request"
  | "error"
  | "rule"
  | "error_rule";

/** An entry's text and the kind it's styled as. */
export type Shown = readonly [text: string, kind: EntryKind];

/** The planner's role, whose agent's messages, and the user's prompts to it, are never headed. */
export const PLANNER = "planner";

/** The most lines a prompt of the user's starts expanded with. */
export const PROMPT_LINES_SHOWN = 15;

/** The marker in front of the user's prompts. */
export const PROMPT_MARKER = "❯";

/** `text`'s lines, split only at newlines; none for empty text, nor after a last newline. */
export function textLines(text: string): string[] {
  if (text === "") {
    return [];
  }
  const body = text.endsWith("\n") ? text.slice(0, -1) : text;
  return body.split("\n").map((line) => (line.endsWith("\r") ? line.slice(0, -1) : line));
}

/**
 * Whether an entry of `kind` showing `text` starts collapsed, as the TUI's `starts_collapsed`: tool
 * output of several lines, being long and rarely read, or a prompt of over 15 lines.
 */
export function startsCollapsed(kind: EntryKind, text: string): boolean {
  if (kind === "prompt") {
    return hasMoreLinesThan(text, PROMPT_LINES_SHOWN);
  }
  return kind === "tool" && text.includes("\n");
}

/**
 * Whether `text`, from `from` on, has over `limit` lines: at least `limit` newlines, counted only
 * until there are that many.
 */
function hasMoreLinesThan(text: string, limit: number, from = 0): boolean {
  if (limit === 0) {
    return true;
  }
  const newline = text.indexOf("\n", from);
  return newline !== -1 && hasMoreLinesThan(text, limit - 1, newline + 1);
}

/**
 * What choosing an entry does, as the TUI's `entry_action`: a tool call or request is inspected,
 * anything else is collapsed or expanded.
 */
export type EntryAction = "toggle" | "inspect";

/**
 * Whether an entry chosen to `action` showing `text` can collapse and expand: one of several
 * lines, but a tool call or request, which is inspected instead.
 */
export function isCollapsible(action: EntryAction, text: string): boolean {
  return action === "toggle" && text.includes("\n");
}

/** `text` collapsed to its first line and how many lines follow: `▸ first (+3 lines)`. */
export function collapsedLabel(text: string): string {
  const [first = "", ...rest] = text.split("\n");
  return `▸ ${first} (+${countNoun(rest.length, "line")})`;
}

/**
 * Who `agent`'s entries are spoken by, its role being `roles`' if it names one: the agent, but
 * none for the planner's agent, the user's prompts to the planner, and entries of no agent.
 */
export function nameSpeaker(
  agent: string | null,
  roles: Readonly<Record<string, string>>,
): string | null {
  if (agent === null || (roles[agent] ?? agent) === PLANNER) {
    return null;
  }
  return agent;
}

/**
 * The label row heading an entry of `kind` spoken by `current`: the speaker, for an agent's
 * message after an entry spoken by someone else, `previous`; none otherwise.
 */
export function speakerLabel(
  kind: EntryKind,
  current: string | null,
  previous: string | null,
): string | null {
  return kind !== "assistant" || current === null || current === previous ? null : current;
}

/** `shown` with its text prefixed by `agent`'s id, so agents can be told apart; else as it is. */
export function labelAgent(shown: Shown, agent: string | null): Shown {
  const [text, kind] = shown;
  return agent === null ? shown : [`${agent}: ${text}`, kind];
}

/** The output of a tool call whose start wasn't shown, labelled with its agent. */
export function outputEntry(event: ToolCallFinished): Shown {
  const kind = event.is_error === true ? "error" : "tool";
  return labelAgent([event.output, kind], event.agent_id ?? null);
}

/** `event`'s error message, labelled with its agent. */
export function errorEntry(event: ErrorOccurred): Shown {
  return labelAgent([event.message, "error"], event.agent_id ?? null);
}

/** Lines of a failed startup check's output the conversation quotes. */
const STARTUP_TAIL_LINES = 20;

/** How the startup check went: passed, or which step failed, its output's end and the draft. */
function startupEntry(event: StartupChecked): Shown {
  if (event.passed) {
    return ["✅ Startup check passed", "verify"];
  }
  const step = event.step ?? "";
  const tail = textLines(event.output ?? "")
    .slice(-STARTUP_TAIL_LINES)
    .join("\n");
  return [
    `❌ Startup check failed: ${step}\n\n${tail}\n\n` +
      `📝 Added a draft task: Fix failing check: ${step}. If the steps themselves are` +
      " wrong, work with the planner to change them.",
    "error",
  ];
}

/** What came of merging a task's work. */
export function mergedEntry(event: TaskMerged): Shown {
  if (event.result === "merged") {
    return ["⇢ Merged into the base branch.", "verify"];
  }
  return [`⚠ Not merged (${event.result}): ${event.detail ?? ""}`, "verify"];
}

/** Events shown as one entry each: agents' activity, notices, the startup check, lost events. */
export type AgentNote =
  | AgentStarted
  | TaskGaveUp
  | AgentReply
  | ProgressNoted
  | Notice
  | StartupChecked
  | LogGap;

type Notes = {
  readonly [Type in AgentNote["type"]]: (event: Extract<AgentNote, { type: Type }>) => Shown;
};

const NOTES: Notes = {
  agent_started: (event) => [`▶ ${event.agent_id} (${event.role}) started`, "agent"],
  task_gave_up: (event) => [`🏳 ${event.agent_id} gave up: ${event.reason}`, "error"],
  agent_reply: (event) => [
    `orbit → ${event.agent_id}: ${event.text}`,
    event.is_error === true ? "error" : "agent",
  ],
  progress_noted: (event) => [`${event.agent_id}: ${event.note}`, "agent"],
  notice: (event) => [`📌 ${event.message}`, "verify"],
  startup_checked: startupEntry,
  log_gap: (event) => [`⚠ Events ${event.first_seq}–${event.last_seq} weren't saved`, "error"],
};

/** `event`, an agent's activity, a notice, the startup check or lost events, as its entry. */
export function activityEntry(event: AgentNote): Shown {
  const note = NOTES[event.type] as (event: AgentNote) => Shown;
  return note(event);
}

/** The most lines of a consultant's reply its entry shows. */
const REPLY_LINES_SHOWN = 3;

/**
 * The first line of the message a consultation asked, `title`; the generated types leave the
 * field out, as their generator drops properties named so.
 */
export function titleConsultation(event: ConsultationAsked | ConsultationAnswered): string {
  const { title } = event as { readonly title?: unknown };
  return typeof title === "string" ? title : "";
}

/**
 * A consultation asked of the role `consultant`, titled `title`, with its place in line while
 * it's `position` 2 or later.
 */
export function askedEntry(consultant: string, title: string, position: number): Shown {
  const waiting = position > 1 ? ` (${ordinal(position)} in line)` : "";
  return [`→ Asked ${consultant}: ${title}${waiting}`, "agent"];
}

/**
 * `event`'s answer: a header counting its reply's lines, then its first three; or, interrupted,
 * a line saying why.
 */
export function answeredEntry(event: ConsultationAnswered): Shown {
  const who = event.consultant.slice(0, 1).toUpperCase() + event.consultant.slice(1);
  const title = titleConsultation(event);
  const interrupted = event.interrupted ?? null;
  if (interrupted !== null) {
    return [`↩ ${who}'s consultation '${title}' was interrupted: ${interrupted}`, "agent"];
  }
  const lines = textLines(event.reply);
  const header = `↩ ${who}'s reply to '${title}' · ${countNoun(lines.length, "line")}`;
  return [[header, ...lines.slice(0, REPLY_LINES_SHOWN)].join("\n"), "agent"];
}

/** What a label row reads of an entry: its kind, and who it's spoken by. */
interface Spoken {
  readonly kind: EntryKind;
  readonly speaker: string | null;
}

/** The label row heading each of `entries`, in order, each after the entry before it. */
export function speakerLabels(entries: readonly Spoken[]): (string | null)[] {
  return entries.map((entry, index) =>
    speakerLabel(entry.kind, entry.speaker, entries[index - 1]?.speaker ?? null),
  );
}

/** Kinds whose entries show their text as markdown: messages, and the user's prompts. */
const MARKDOWN_KINDS: ReadonlySet<EntryKind> = new Set(["assistant", "prompt"]);

/** Kinds drawn as a rule across the conversation, their text set in it. */
const RULE_KINDS: ReadonlySet<EntryKind> = new Set(["rule", "error_rule"]);

/** How an entry of `kind` draws its text: as markdown, as a rule, or as plain text. */
export function entryBody(kind: EntryKind): "markdown" | "rule" | "plain" {
  if (MARKDOWN_KINDS.has(kind)) {
    return "markdown";
  }
  return RULE_KINDS.has(kind) ? "rule" : "plain";
}
