/**
 * Tool calls and agents' requests to orbit, summed up in a line, ported from
 * `orbit.tui.view.tool_calls`: what names a call, how it went, and what its result did.
 */

import type { AgentReply, AgentRequest, ToolCallFinished, ToolCallStarted } from "../protocol";
import { type Arguments, diffChange } from "./diffs";
import { type EntryKind, textLines } from "./transcript";
import { countNoun, cutText } from "./wording";

/** The most characters a tool call's summary line takes. */
export const TOOL_CALL_SUMMARY_LIMIT = 120;

/** The most characters of orbit's reply a request's line takes. */
export const REPLY_LIMIT = 60;

/**
 * Claude's prefix for orbit's tools, read only from a start that doesn't say which of orbit's
 * tools it calls: one an older orbit sent, or a session logged, before starts carried
 * `orbit_tool`.
 */
const ORBIT_TOOL_PREFIX = "mcp__orbit__";

/** The arguments of orbit's own tools that sum up a call, best first. */
const ORBIT_TOOL_FIELDS = ["summary", "title", "note", "reason", "name"];

/** How a tool call went: still running, finished or failed, or ended before a result came. */
export type ToolCallStatus = "running" | "passed" | "failed" | "no_result";

/** Whether a call is a tool's, or an agent's request to orbit, whose output is orbit's reply. */
export type CallKind = "tool" | "request";

/**
 * A tool call as its entry shows it: the `callId` its result comes back with, the tool's `name`,
 * orbit's own name for it as `orbitTool` when the backend said it's one of orbit's, its `summary`
 * and `status`, and its full `args` and `output`.
 */
export interface ToolCall {
  readonly callId: string;
  readonly name: string;
  readonly orbitTool?: string;
  readonly summary: string;
  readonly args: Arguments;
  readonly status: ToolCallStatus;
  readonly output: string;
  readonly kind: CallKind;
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

/** The first text field that sums up a call to orbit's tool with `args`, if it has one. */
function findOrbitArgument(args: Arguments): string | null {
  const text = ORBIT_TOOL_FIELDS.map((key) => textAt(args, key)).find((each) => each !== null);
  return text === undefined ? null : squeezeText(text);
}

/** A call to orbit's `tool`, by its name and its first text field that sums it up. */
function orbitToolSummary(tool: string, args: Arguments): string {
  const text = findOrbitArgument(args);
  return text === null ? tool : `${tool} ${text}`;
}

/** The key argument of a call to a built-in tool `name`, else all its `args`, as JSON. */
function describeBuiltInArgument(name: string, args: Arguments): string {
  const key = KEY_ARGUMENTS[name]?.(args) ?? null;
  return key === null ? pythonJson(args) : squeezeText(key);
}

/** A call to a built-in tool `name`, by its key argument, else all its `args`, as JSON. */
function builtInToolSummary(name: string, args: Arguments): string {
  return `${name} ${describeBuiltInArgument(name, args)}`;
}

/** Orbit's name for the tool `name`: `orbitTool` if given, else Claude's name less its prefix. */
function findOrbitTool(name: string, orbitTool?: string): string | null {
  if (orbitTool !== undefined) {
    return orbitTool;
  }
  return name.startsWith(ORBIT_TOOL_PREFIX) ? name.slice(ORBIT_TOOL_PREFIX.length) : null;
}

/**
 * The tool `name` and the argument that sums up its call, clipped to one short line; a call to
 * orbit's tool `orbitTool`, or else to one Claude names as orbit's, by orbit's name.
 */
export function toolCallSummary(name: string, args: Arguments, orbitTool?: string): string {
  const tool = findOrbitTool(name, orbitTool);
  const summary = tool === null ? builtInToolSummary(name, args) : orbitToolSummary(tool, args);
  return cutText(summary, TOOL_CALL_SUMMARY_LIMIT);
}

/**
 * The argument that sums up a call to the tool `name` with `args`, without the tool, clipped to
 * one short line: a built-in tool's key argument, else its `args` as JSON; the first text field
 * of a call to orbit's tool, `orbitTool` or one Claude names as orbit's; nothing without `args`.
 */
export function describeCallArgument(name: string, args: Arguments, orbitTool?: string): string {
  if (Object.keys(args).length === 0) {
    return "";
  }
  const argument =
    findOrbitTool(name, orbitTool) === null
      ? describeBuiltInArgument(name, args)
      : (findOrbitArgument(args) ?? "");
  return cutText(argument, TOOL_CALL_SUMMARY_LIMIT);
}

/**
 * The line summing up a call to the tool `name`, orbit's `orbitTool` if it's one of orbit's: the
 * tool alone without `args`, else its summary.
 */
export function toolCallTitle(name: string, args: Arguments, orbitTool?: string): string {
  return Object.keys(args).length === 0 ? name : toolCallSummary(name, args, orbitTool);
}

/** The call `event` starts, running: a tool call, or an agent's request to orbit. */
export function startToolCall(event: ToolCallStarted | AgentRequest): ToolCall {
  const base = { args: event.arguments, status: "running", output: "" } as const;
  if (event.type === "agent_request") {
    const summary = cutText(orbitToolSummary(event.tool, event.arguments), TOOL_CALL_SUMMARY_LIMIT);
    return { ...base, callId: event.request_id, name: event.tool, summary, kind: "request" };
  }
  const orbitTool = event.orbit_tool ?? undefined;
  const summary = toolCallTitle(event.name, event.arguments, orbitTool);
  const call = { ...base, callId: event.call_id, name: event.name, summary, kind: "tool" } as const;
  return orbitTool === undefined ? call : { ...call, orbitTool };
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

/** What a finished call did, as its line words it: lines added and removed, or plain words. */
export type FinishedResult =
  | { readonly tone: "ok" | "err"; readonly words: string }
  | { readonly tone: "change"; readonly added: number; readonly removed: number | null };

/** How a call stands, as its line words it: still running, finished, or ended with no result. */
export type CallResult =
  | { readonly tone: "running" }
  | { readonly tone: "plain"; readonly words: string }
  | FinishedResult;

/** `words` that went well. */
const sayOk = (words: string): FinishedResult => ({ tone: "ok", words });

/** An edit's lines added and removed, or its output's lines when its arguments don't fit. */
function describeChange(name: string, args: Arguments, output: string): FinishedResult {
  const change = diffChange(name, args);
  return change === null
    ? sayOk(lineCount(output))
    : { tone: "change", added: change[0], removed: change[1] };
}

/** A write's lines added, or its output's lines when its arguments don't fit. */
function written(args: Arguments, output: string): FinishedResult {
  const change = diffChange("Write", args);
  return change === null
    ? sayOk(lineCount(output))
    : { tone: "change", added: change[0], removed: null };
}

/** Whether `line` of a Grep or Glob output is a match, not a blank or a note about them. */
function isMatch(line: string): boolean {
  return line.trim() !== "" && !SEARCH_NOTES.some((note) => note.test(line));
}

/** How many matches a search's `output` lists. */
function found(output: string): FinishedResult {
  const lines = NO_MATCHES.has(output.trim()) ? [] : textLines(output);
  const count = lines.filter(isMatch).length;
  return sayOk(countNoun(count, "match", "matches"));
}

/** How to sum up what a call to each of Claude Code's built-in tools did, when it succeeds. */
const RESULT_SUMMARIES: Readonly<
  Record<string, (args: Arguments, output: string) => FinishedResult>
> = {
  Edit: (args, output) => describeChange("Edit", args, output),
  MultiEdit: (args, output) => describeChange("MultiEdit", args, output),
  Write: written,
  Bash: () => sayOk(""),
  Grep: (_, output) => found(output),
  Glob: (_, output) => found(output),
};

/** What a failed call to the tool `name` says: a command's exit code, else the output's lines. */
function readFailure(name: string, output: string): FinishedResult {
  if (name !== "Bash") {
    return { tone: "err", words: lineCount(output) };
  }
  const exit = EXIT_CODE.exec(output);
  return { tone: "err", words: exit === null ? "" : `exit ${exit[1]}` };
}

/**
 * What a finished call to the tool `name` did: lines added and removed for an edit, matches for
 * a search, lines for the rest; a failed command's exit code, or a failure's output's lines.
 */
function readFinishedResult(
  name: string,
  args: Arguments,
  output: string,
  outcome: "passed" | "failed",
): FinishedResult {
  if (outcome === "failed") {
    return readFailure(name, output);
  }
  return RESULT_SUMMARIES[name]?.(args, output) ?? sayOk(lineCount(output));
}

/** `result` after its mark, ticked or crossed: `✓ 12 lines`, `✓ +3 −1`, `✗ exit 1`, `✓`. */
function markResult(result: FinishedResult): string {
  if (result.tone === "change") {
    return result.removed === null ? `✓ +${result.added}` : `✓ +${result.added} −${result.removed}`;
  }
  const mark = result.tone === "ok" ? "✓" : "✗";
  return result.words === "" ? mark : `${mark} ${result.words}`;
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
  return markResult(readFinishedResult(name, args, output, outcome));
}

/**
 * How `call` stands, as its line in a group words it, without marks: running, what it did once
 * it finished, or `no result` once it ended without one.
 */
export function readCallResult(call: ToolCall): CallResult {
  switch (call.status) {
    case "running":
      return { tone: "running" };
    case "no_result":
      return { tone: "plain", words: "no result" };
    default:
      return readFinishedResult(call.name, call.args, call.output, call.status);
  }
}

/**
 * How a request to orbit stands, as its line words it: `waiting…` while the agent waits, then
 * the first line of orbit's reply, clipped, in the error tone if it failed, or `no reply`.
 */
export interface RequestReply {
  readonly tone: "running" | "ok" | "err" | "plain";
  readonly words: string;
}

/** How the request `call` to orbit stands, as `RequestReply` says. */
export function readRequestReply(call: ToolCall): RequestReply {
  switch (call.status) {
    case "running":
      return { tone: "running", words: "waiting…" };
    case "passed":
      return { tone: "ok", words: clipReplyLine(call.output) };
    case "failed":
      return { tone: "err", words: clipReplyLine(call.output) };
    case "no_result":
      return { tone: "plain", words: "no reply" };
  }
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

/** The first line of `reply`, clipped to `REPLY_LIMIT` characters. */
function clipReplyLine(reply: string): string {
  return cutText(firstLine(reply.trim()).trim(), REPLY_LIMIT);
}

/** `mark` followed by the first line of `reply`, clipped, if it has one. */
function addReply(mark: string, reply: string): string {
  const first = clipReplyLine(reply);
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
