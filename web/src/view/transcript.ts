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
import type { ShownStatus } from "./status";
import { countNoun } from "./wording";
import { ordinal } from "./workspaces";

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

/** A notice's tone: plain, a warning, or an error. */
export type NoticeTone = "plain" | "warn" | "error";

/**
 * What an entry is drawn from beside its text: a notice's `words`, its text without the glyph
 * leading it, the `status` its icon shows, if any, and its `tone`; a rule's `words` and the
 * `tokens` its turn read and wrote, if it says; a task header's `title`; or the chips of the
 * `files` a prompt of yours carried, `name · size`.
 */
export type EntryParts =
  | {
      readonly part: "notice";
      readonly words: string;
      readonly status: ShownStatus | null;
      readonly tone: NoticeTone;
    }
  | { readonly part: "rule"; readonly words: string; readonly tokens: string | null }
  | { readonly part: "header"; readonly title: string }
  | { readonly part: "files"; readonly files: readonly string[] };

/** An entry's `text`, the `kind` it's styled as, and the `parts` it's drawn from, if any. */
export interface Shown {
  readonly text: string;
  readonly kind: EntryKind;
  readonly parts: EntryParts | null;
}

/** An entry of `kind` showing `text`, drawn from no parts. */
export function showPlain(text: string, kind: EntryKind): Shown {
  return { text, kind, parts: null };
}

/** How a notice looks: the `glyph` its text leads with, the `status` its icon shows, its `tone`. */
export interface NoticeLook {
  readonly glyph?: string;
  readonly status?: ShownStatus;
  readonly tone?: NoticeTone;
}

/**
 * A notice of `kind` reading `words`, after the glyph `look` gives, if any, its icon showing
 * `look`'s status, if any, in `look`'s tone, else an error's for an error, else plain.
 */
export function showNotice(kind: EntryKind, words: string, look: NoticeLook = {}): Shown {
  const { glyph, status = null, tone = kind === "error" ? "error" : "plain" } = look;
  const text = glyph === undefined ? words : `${glyph} ${words}`;
  return { text, kind, parts: { part: "notice", words, status, tone } };
}

/** The planner's role, whose agent's entries, and the user's prompts to it, name no speaker. */
export const PLANNER = "planner";

/** The most lines a prompt of the user's starts expanded with. */
export const PROMPT_LINES_SHOWN = 15;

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

/** `text` collapsed to its first line and how many lines follow: `first (+3 lines)`. */
export function collapsedLabel(text: string): string {
  const [first = "", ...rest] = text.split("\n");
  return `${first} (+${countNoun(rest.length, "line")})`;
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

/** `text` prefixed by `agent`'s id, so agents can be told apart; else as it is. */
function labelAgent(text: string, agent: string | null): string {
  return agent === null ? text : `${agent}: ${text}`;
}

/** The output of a tool call whose start wasn't shown, labelled with its agent; a notice if failed. */
export function outputEntry(event: ToolCallFinished): Shown {
  const text = labelAgent(event.output, event.agent_id ?? null);
  return event.is_error === true ? showNotice("error", text) : showPlain(text, "tool");
}

/** `event`'s error message, labelled with its agent. */
export function errorEntry(event: ErrorOccurred): Shown {
  return showNotice("error", labelAgent(event.message, event.agent_id ?? null));
}

/** Lines of a failed startup check's output the conversation quotes. */
const STARTUP_TAIL_LINES = 20;

/** How the startup check went: passed, or which step failed, its output's end and the draft. */
function startupEntry(event: StartupChecked): Shown {
  if (event.passed) {
    return showNotice("verify", "Startup check passed", { glyph: "✅", status: "passed" });
  }
  const step = event.step ?? "";
  const tail = textLines(event.output ?? "")
    .slice(-STARTUP_TAIL_LINES)
    .join("\n");
  return showNotice(
    "error",
    `Startup check failed: ${step}\n\n${tail}\n\n` +
      `📝 Added a draft task: Fix failing check: ${step}. If the steps themselves are` +
      " wrong, work with the planner to change them.",
    { glyph: "❌", status: "failed" },
  );
}

/** What came of merging a task's work. */
export function mergedEntry(event: TaskMerged): Shown {
  if (event.result === "merged") {
    return showNotice("verify", "Merged into the base branch.", {
      glyph: "⇢",
      status: "completed",
    });
  }
  return showNotice("verify", `Not merged (${event.result}): ${event.detail ?? ""}`, {
    glyph: "⚠",
    tone: "warn",
  });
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
  agent_started: (event) =>
    showNotice("agent", `${event.agent_id} (${event.role}) started`, { glyph: "▶" }),
  task_gave_up: (event) =>
    showNotice("error", `${event.agent_id} gave up: ${event.reason}`, {
      glyph: "🏳",
      status: "gave_up",
    }),
  agent_reply: (event) =>
    showNotice(
      event.is_error === true ? "error" : "agent",
      `orbit → ${event.agent_id}: ${event.text}`,
    ),
  progress_noted: (event) => showNotice("agent", `${event.agent_id}: ${event.note}`),
  notice: (event) => showNotice("verify", event.message, { glyph: "📌" }),
  startup_checked: startupEntry,
  log_gap: (event) =>
    showNotice("error", `Events ${event.first_seq}–${event.last_seq} weren't saved`, {
      glyph: "⚠",
    }),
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
  return showNotice("agent", `Asked ${consultant}: ${title}${waiting}`, { glyph: "→" });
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
    return showNotice("agent", `${who}'s consultation '${title}' was interrupted: ${interrupted}`, {
      glyph: "↩",
    });
  }
  const lines = textLines(event.reply);
  const header = `${who}'s reply to '${title}' · ${countNoun(lines.length, "line")}`;
  return showNotice("agent", [header, ...lines.slice(0, REPLY_LINES_SHOWN)].join("\n"), {
    glyph: "↩",
  });
}
