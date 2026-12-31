import type { TaskState } from "../protocol";
import { findById } from "../state/ids";
import type { ShownStatus } from "./status";
import { findRole, findStatus } from "./tasks";
import {
  type CallResult,
  describeCallArgument,
  findShell,
  type RequestReply,
  readCallResult,
  readRequestReply,
  type ToolCall,
} from "./toolCalls";
import {
  type EntryAction,
  type EntryKind,
  type EntryParts,
  type NoticeTone,
  PLANNER,
} from "./transcript";

const PLANNER_NAME = "Planner";

type EntryLook = "prompt" | "message" | "task" | "notice" | "rule" | "line";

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

interface Looked {
  readonly kind: EntryKind;
  readonly action: EntryAction;
  readonly task: string | null;
}

export function findLook(entry: Looked): EntryLook {
  if (entry.action === "inspect") {
    return "line";
  }
  const look = LOOKS[entry.kind];
  return look === "task" && entry.task === null ? "notice" : look;
}

interface Voiced {
  readonly kind: EntryKind;
  readonly speaker: string | null;
  readonly agent: string | null;
}

function findVoice(entry: Voiced): string | null {
  if (entry.speaker !== null) {
    return entry.speaker;
  }
  const planners = entry.kind === "assistant" || (entry.agent !== null && entry.kind !== "prompt");
  return planners ? PLANNER_NAME : null;
}

export type Headed = Voiced & Looked;

const CARRYING: ReadonlySet<EntryLook> = new Set(["message", "line"]);

function nameHeadings(entries: readonly Headed[]): (string | null)[] {
  const carried = entries.map((entry) => (CARRYING.has(findLook(entry)) ? findVoice(entry) : null));
  return entries.map((entry, index) => {
    const voice = findVoice(entry);
    return entry.kind !== "assistant" || voice === carried[index - 1] ? null : voice;
  });
}

export function nameHeadingsById(
  entries: readonly (Headed & { readonly id: number })[],
): ReadonlyMap<number, string | null> {
  const headings = nameHeadings(entries);
  return new Map(entries.map((entry, index) => [entry.id, headings[index] ?? null]));
}

type RequestAnswer =
  | { readonly form: "reply"; readonly reply: RequestReply }
  | { readonly form: "shell"; readonly command: string; readonly result: CallResult };

type RequestLine = {
  readonly asker: string;
  readonly words: string;
  readonly tool: string;
} & RequestAnswer;

function readRequestAnswer(call: ToolCall): RequestAnswer {
  return findShell(call) === null
    ? { form: "reply", reply: readRequestReply(call) }
    : {
        form: "shell",
        command: describeCallArgument(call.name, call.args, call.name),
        result: readCallResult(call),
      };
}

export function readRequestLine(entry: Voiced, call: ToolCall): RequestLine {
  const asker = findVoice(entry) ?? PLANNER_NAME;
  return {
    asker,
    words: `${asker} asked orbit`,
    tool: call.name,
    ...readRequestAnswer(call),
  };
}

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

interface NoticeShown {
  readonly icon: ShownStatus | null;
  readonly tone: NoticeTone;
  readonly words: string;
}

interface Parted {
  readonly text: string;
  readonly parts: EntryParts | null;
}

export function readNotice(entry: Parted): NoticeShown {
  const { text, parts } = entry;
  if (parts?.part !== "notice") {
    return { icon: null, tone: "plain", words: text };
  }
  return { icon: parts.status, tone: parts.tone, words: parts.words };
}

interface RuleShown {
  readonly words: string;
  readonly tokens: string | null;
}

export function readRule(entry: Parted): RuleShown {
  const { text, parts } = entry;
  return parts?.part === "rule"
    ? { words: parts.words, tokens: parts.tokens }
    : { words: text, tokens: null };
}

interface TaskCard {
  readonly status: ShownStatus | null;
  readonly id: string;
  readonly title: string;
  readonly role: string | null;
}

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

export function findHeadedTask(
  entry: { readonly task: string | null },
  tasks: readonly TaskState[],
): TaskState | null {
  return findById(tasks, entry.task);
}

export const COLLAPSE_LABEL = "Collapse";

export const REQUESTS_LABEL = "Requests to orbit";
