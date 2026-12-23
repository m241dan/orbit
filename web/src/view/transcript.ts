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

export type NoticeTone = "plain" | "warn" | "error";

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

export interface Shown {
  readonly text: string;
  readonly kind: EntryKind;
  readonly parts: EntryParts | null;
}

export function showPlain(text: string, kind: EntryKind): Shown {
  return { text, kind, parts: null };
}

export interface NoticeLook {
  readonly glyph?: string;
  readonly status?: ShownStatus;
  readonly tone?: NoticeTone;
}

export function showNotice(kind: EntryKind, words: string, look: NoticeLook = {}): Shown {
  const { glyph, status = null, tone = kind === "error" ? "error" : "plain" } = look;
  const text = glyph === undefined ? words : `${glyph} ${words}`;
  return { text, kind, parts: { part: "notice", words, status, tone } };
}

export const PLANNER = "planner";

export const PROMPT_LINES_SHOWN = 15;

export function textLines(text: string): string[] {
  if (text === "") {
    return [];
  }
  const body = text.endsWith("\n") ? text.slice(0, -1) : text;
  return body.split("\n").map((line) => (line.endsWith("\r") ? line.slice(0, -1) : line));
}

export function startsCollapsed(kind: EntryKind, text: string): boolean {
  if (kind === "prompt") {
    return hasMoreLinesThan(text, PROMPT_LINES_SHOWN);
  }
  return kind === "tool" && text.includes("\n");
}

function hasMoreLinesThan(text: string, limit: number, from = 0): boolean {
  if (limit === 0) {
    return true;
  }
  const newline = text.indexOf("\n", from);
  return newline !== -1 && hasMoreLinesThan(text, limit - 1, newline + 1);
}

export type EntryAction = "toggle" | "inspect";

export function isCollapsible(action: EntryAction, text: string): boolean {
  return action === "toggle" && text.includes("\n");
}

export function collapsedLabel(text: string): string {
  const [first = "", ...rest] = text.split("\n");
  return `${first} (+${countNoun(rest.length, "line")})`;
}

export function nameSpeaker(
  agent: string | null,
  roles: Readonly<Record<string, string>>,
): string | null {
  if (agent === null || (roles[agent] ?? agent) === PLANNER) {
    return null;
  }
  return agent;
}

function labelAgent(text: string, agent: string | null): string {
  return agent === null ? text : `${agent}: ${text}`;
}

export function outputEntry(event: ToolCallFinished): Shown {
  const text = labelAgent(event.output, event.agent_id ?? null);
  return event.is_error === true ? showNotice("error", text) : showPlain(text, "tool");
}

export function errorEntry(event: ErrorOccurred): Shown {
  return showNotice("error", labelAgent(event.message, event.agent_id ?? null));
}

const STARTUP_TAIL_LINES = 20;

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

export function activityEntry(event: AgentNote): Shown {
  const note = NOTES[event.type] as (event: AgentNote) => Shown;
  return note(event);
}

const REPLY_LINES_SHOWN = 3;

/** The generated types leave out `title`, as their generator drops properties named so. */
export function titleConsultation(event: ConsultationAsked | ConsultationAnswered): string {
  const { title } = event as { readonly title?: unknown };
  return typeof title === "string" ? title : "";
}

export function askedEntry(consultant: string, title: string, position: number): Shown {
  const waiting = position > 1 ? ` (${ordinal(position)} in line)` : "";
  return showNotice("agent", `Asked ${consultant}: ${title}${waiting}`, { glyph: "→" });
}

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
