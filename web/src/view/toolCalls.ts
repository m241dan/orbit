/**
 * Tool calls and agents' requests to orbit, summed up in a line, ported from
 * `orbit.tui.view.tool_calls`: what names a call, how it went, and what its result did.
 */

import type { AgentReply, AgentRequest, ToolCallFinished, ToolCallStarted } from "../protocol";
import { type Arguments, diffChange } from "./diffs";
import { type EntryKind, textLines } from "./transcript";
import { countNoun } from "./workspaces";

/** The most characters a tool call's summary line takes. */
export const TOOL_CALL_SUMMARY_LIMIT = 120;

/** The most characters of orbit's reply a request's line takes. */
export const REPLY_LIMIT = 60;

/** The prefix of orbit's own tools, as an agent calls them. */
const ORBIT_TOOL_PREFIX = "mcp__orbit__";

/** The arguments of orbit's own tools that sum up a call, best first. */
const ORBIT_TOOL_FIELDS = ["summary", "title", "note", "reason", "name"];

/** How a tool call went: still running, finished or failed, or ended before a result came. */
export type ToolCallStatus = "running" | "passed" | "failed" | "no_result";

/** Whether a call is a tool's, or an agent's request to orbit, whose output is orbit's reply. */
export type CallKind = "tool" | "request";

/**
 * A tool call as its entry shows it: the `callId` its result comes back with, the tool's `name`,
 * its `summary` and `status`, and its full `args` and `output`.
 */
export interface ToolCall {
  readonly callId: string;
  readonly name: string;
  readonly summary: string;
  readonly args: Arguments;
  readonly status: ToolCallStatus;
  readonly output: string;
  readonly kind: CallKind;
}

/** `text`, or as much of it as fits `limit` characters with an ellipsis after it. */
export function clipText(text: string, limit: number): string {
  const characters = [...text];
  return characters.length <= limit ? text : `${characters.slice(0, limit - 1).join("")}…`;
}

/** `text` with each run of whitespace, newlines included, as a single space. */
function squeezeText(text: string): string {
  return text.split(/\s+/).filter(Boolean).join(" ");
}

/** The text at `key` in `args`, or `null` when it's missing, not text or blank. */
function textAt(args: Arguments, key: string): string | null {
  const value = args[key];
  return typeof value === "string" && value.trim() !== "" ? value : null;
}

/** `text` up to its first newline. */
function firstLine(text: string): string {
  const end = text.indexOf("\n");
  return end === -1 ? text : text.slice(0, end);
}

/** A command's first line that isn't blank. */
function commandLine(args: Arguments): string | null {
  const command = textAt(args, "command");
  return command === null ? null : firstLine(command.trimStart());
}

/** A search's pattern, and where it searched if it says. */
function describeSearch(args: Arguments): string | null {
  const pattern = textAt(args, "pattern");
  const path = textAt(args, "path");
  return pattern === null || path === null ? pattern : `${pattern} in ${path}`;
}

/** How many todos a todo list holds. */
function todos(args: Arguments): string | null {
  const listed = args.todos;
  return Array.isArray(listed) ? `${listed.length} todos` : null;
}

const field = (key: string) => (args: Arguments) => textAt(args, key);

/** How to find the argument that sums up a call to each of Claude Code's built-in tools. */
const KEY_ARGUMENTS: Readonly<Record<string, (args: Arguments) => string | null>> = {
  Read: field("file_path"),
  Write: field("file_path"),
  Edit: field("file_path"),
  MultiEdit: field("file_path"),
  NotebookEdit: field("notebook_path"),
  Bash: commandLine,
  Grep: describeSearch,
  Glob: describeSearch,
  WebSearch: field("query"),
  WebFetch: field("url"),
  Task: field("description"),
  Agent: field("description"),
  TodoWrite: todos,
};

/** `value` as Python's `json.dumps` writes it, with a space after each comma and colon. */
export function pythonJson(value: unknown): string {
  if (Array.isArray(value)) {
    return `[${value.map(pythonJson).join(", ")}]`;
  }
  if (typeof value === "object" && value !== null) {
    const pairs = Object.entries(value).map(
      ([key, each]) => `${JSON.stringify(key)}: ${pythonJson(each)}`,
    );
    return `{${pairs.join(", ")}}`;
  }
  return JSON.stringify(value) ?? "null";
}

/** A call to orbit's `tool`, by its name and its first text field that sums it up. */
function orbitToolSummary(tool: string, args: Arguments): string {
  const text = ORBIT_TOOL_FIELDS.map((key) => textAt(args, key)).find((each) => each !== null);
  return text === undefined ? tool : `${tool} ${squeezeText(text)}`;
}

/** A call to a built-in tool `name`, by its key argument, else all its `args`, as JSON. */
function builtInToolSummary(name: string, args: Arguments): string {
  const key = KEY_ARGUMENTS[name]?.(args) ?? null;
  return key === null ? `${name} ${pythonJson(args)}` : `${name} ${squeezeText(key)}`;
}

/** The tool `name` and the argument that sums up its call, clipped to one short line. */
export function toolCallSummary(name: string, args: Arguments): string {
  const summary = name.startsWith(ORBIT_TOOL_PREFIX)
    ? orbitToolSummary(name.slice(ORBIT_TOOL_PREFIX.length), args)
    : builtInToolSummary(name, args);
  return clipText(summary, TOOL_CALL_SUMMARY_LIMIT);
}

/** The line summing up a call to the tool `name`: the tool alone without `args`, else its summary. */
export function toolCallTitle(name: string, args: Arguments): string {
  return Object.keys(args).length === 0 ? name : toolCallSummary(name, args);
}

/** The call `event` starts, running: a tool call, or an agent's request to orbit. */
export function startToolCall(event: ToolCallStarted | AgentRequest): ToolCall {
  const base = { args: event.arguments, status: "running", output: "" } as const;
  if (event.type === "agent_request") {
    const summary = clipText(
      orbitToolSummary(event.tool, event.arguments),
      TOOL_CALL_SUMMARY_LIMIT,
    );
    return { ...base, callId: event.request_id, name: event.tool, summary, kind: "request" };
  }
  const summary = toolCallTitle(event.name, event.arguments);
  return { ...base, callId: event.call_id, name: event.name, summary, kind: "tool" };
}

/** `call` finished with `event`'s output or reply, failed if it's an error. */
export function finishToolCall(call: ToolCall, event: ToolCallFinished | AgentReply): ToolCall {
  const output = event.type === "agent_reply" ? event.text : event.output;
  return { ...call, status: event.is_error === true ? "failed" : "passed", output };
}

/** `call` once its turn, or its agent, has ended: with no result if it was still running. */
export function endToolCall(call: ToolCall): ToolCall {
  return call.status === "running" ? { ...call, status: "no_result" } : call;
}

/** How many lines `text` has, as read: `0 lines`, `1 line`, `2 lines`. */
export function lineCount(text: string): string {
  return countNoun(textLines(text).length, "line");
}

/** What Claude Code's Grep and Glob say when they find nothing. */
const NO_MATCHES: ReadonlySet<string> = new Set(["No matches found", "No files found"]);

/** The starts of the lines where Claude Code's Grep and Glob note things about their matches. */
const SEARCH_NOTES: readonly RegExp[] = [
  /^Found \d+ /,
  /^\((?:Results are truncated\. |Showing \d+ of \d+ matching files; |Showing the first \d+ files; )/,
  /^(?:\[Showing results with pagination = |No entries at this offset\b)/,
];

/** The line where Claude Code says what a failed command exited with. */
const EXIT_CODE = /^Exit code (\d+)\b/m;

/** An edit's `+N −M`, or `null` when its arguments don't fit. */
function describeChange(name: string, args: Arguments): string | null {
  const change = diffChange(name, args);
  return change === null ? null : `✓ +${change[0]} −${change[1]}`;
}

/** A write's `+N`, or `null` when its arguments don't fit. */
function written(args: Arguments): string | null {
  const change = diffChange("Write", args);
  return change === null ? null : `✓ +${change[0]}`;
}

/** Whether `line` of a Grep or Glob output is a match, not a blank or a note about them. */
function isMatch(line: string): boolean {
  return line.trim() !== "" && !SEARCH_NOTES.some((note) => note.test(line));
}

/** How many matches a search's `output` lists. */
function found(output: string): string {
  const lines = NO_MATCHES.has(output.trim()) ? [] : textLines(output);
  const count = lines.filter(isMatch).length;
  return `✓ ${count} ${count === 1 ? "match" : "matches"}`;
}

/** How to sum up what a call to each of Claude Code's built-in tools did, when it succeeds. */
const RESULT_SUMMARIES: Readonly<
  Record<string, (args: Arguments, output: string) => string | null>
> = {
  Read: (_, output) => `✓ ${lineCount(output)}`,
  Edit: (args) => describeChange("Edit", args),
  MultiEdit: (args) => describeChange("MultiEdit", args),
  Write: written,
  Bash: () => "✓",
  Grep: (_, output) => found(output),
  Glob: (_, output) => found(output),
};

/** What a failed call to the tool `name` says: a command's exit code, else the output's lines. */
function failureSummary(name: string, output: string): string {
  if (name !== "Bash") {
    return `✗ ${lineCount(output)}`;
  }
  const exit = EXIT_CODE.exec(output);
  return exit === null ? "✗" : `✗ exit ${exit[1]}`;
}

/**
 * What a finished call to the tool `name` did: ticked with lines added and removed for an edit,
 * matches for a search, lines for the rest; crossed with a command's exit code, or the output's
 * lines.
 */
export function toolResultSummary(
  name: string,
  args: Arguments,
  output: string,
  outcome: "passed" | "failed",
): string {
  if (outcome === "failed") {
    return failureSummary(name, output);
  }
  return RESULT_SUMMARIES[name]?.(args, output) ?? `✓ ${lineCount(output)}`;
}

/**
 * A call's line: its `lead`, before which nothing turns, then its `text`, the spinner turning
 * between them while it runs; and the kind it's shown as.
 */
export interface CallLine {
  readonly lead: string;
  readonly text: string;
  readonly kind: EntryKind;
}

/** `call`'s tool call line, labelled with its `agent`: its summary, then how it went. */
function toolLine(call: ToolCall, agent: string | null): CallLine {
  const lead = agent === null ? "" : `${agent}: `;
  const result = (outcome: "passed" | "failed") =>
    toolResultSummary(call.name, call.args, call.output, outcome);
  switch (call.status) {
    case "running":
      return { lead, text: call.summary, kind: "tool" };
    case "passed":
      return { lead, text: `→ ${call.summary} ${result("passed")}`, kind: "tool" };
    case "failed":
      return { lead, text: `→ ${call.summary} ${result("failed")}`, kind: "error" };
    case "no_result":
      return { lead, text: `→ ${call.summary} ⊘ no result`, kind: "tool" };
  }
}

/** `mark` followed by the first line of `reply`, clipped, if it has one. */
function addReply(mark: string, reply: string): string {
  const first = clipText(firstLine(reply.trim()).trim(), REPLY_LIMIT);
  return first === "" ? mark : `${mark} ${first}`;
}

/** `agent`'s request `call` to orbit: its summary, then how it went and orbit's reply, clipped. */
function requestLine(call: ToolCall, agent: string | null): CallLine {
  const head = `${agent ?? ""} → orbit ${call.summary}`;
  switch (call.status) {
    case "running":
      return { lead: "", text: head, kind: "request" };
    case "passed":
      return { lead: "", text: `${head} ${addReply("✓", call.output)}`, kind: "request" };
    case "failed":
      return { lead: "", text: `${head} ${addReply("✗", call.output)}`, kind: "error" };
    case "no_result":
      return { lead: "", text: `${head} ⊘ no reply`, kind: "tool" };
  }
}

/**
 * `call` by `agent` as its entry's one line: a tool call labelled with the agent like the rest
 * of its output, a request to orbit naming the agent as it asks.
 */
export function callLine(call: ToolCall, agent: string | null): CallLine {
  return call.kind === "request" ? requestLine(call, agent) : toolLine(call, agent);
}
