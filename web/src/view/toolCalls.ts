import type { AgentReply, AgentRequest, ToolCallFinished, ToolCallStarted } from "../protocol";
import { type Arguments, diffChange } from "./diffs";
import { type EntryKind, textLines } from "./transcript";
import { countNoun, cutText } from "./wording";

export const TOOL_CALL_SUMMARY_LIMIT = 120;

export const REPLY_LIMIT = 60;

const ORBIT_TOOL_PREFIX = "mcp__orbit__";

const ORBIT_TOOL_FIELDS = ["summary", "title", "note", "reason", "name"];

export type ToolCallStatus = "running" | "passed" | "failed" | "no_result";

export type CallKind = "tool" | "request";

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

function squeezeText(text: string): string {
  return text.split(/\s+/).filter(Boolean).join(" ");
}

function textAt(args: Arguments, key: string): string | null {
  const value = args[key];
  return typeof value === "string" && value.trim() !== "" ? value : null;
}

function firstLine(text: string): string {
  const end = text.indexOf("\n");
  return end === -1 ? text : text.slice(0, end);
}

function commandLine(args: Arguments): string | null {
  const command = textAt(args, "command");
  return command === null ? null : firstLine(command.trimStart());
}

function describeSearch(args: Arguments): string | null {
  const pattern = textAt(args, "pattern");
  const path = textAt(args, "path");
  return pattern === null || path === null ? pattern : `${pattern} in ${path}`;
}

function todos(args: Arguments): string | null {
  const listed = args.todos;
  return Array.isArray(listed) ? `${listed.length} todos` : null;
}

const field = (key: string) => (args: Arguments) => textAt(args, key);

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

function findOrbitArgument(args: Arguments): string | null {
  const text = ORBIT_TOOL_FIELDS.map((key) => textAt(args, key)).find((each) => each !== null);
  return text === undefined ? null : squeezeText(text);
}

function orbitToolSummary(tool: string, args: Arguments): string {
  const text = findOrbitArgument(args);
  return text === null ? tool : `${tool} ${text}`;
}

function describeBuiltInArgument(name: string, args: Arguments): string {
  const key = KEY_ARGUMENTS[name]?.(args) ?? null;
  return key === null ? pythonJson(args) : squeezeText(key);
}

function builtInToolSummary(name: string, args: Arguments): string {
  return `${name} ${describeBuiltInArgument(name, args)}`;
}

function findOrbitTool(name: string, orbitTool?: string): string | null {
  if (orbitTool !== undefined) {
    return orbitTool;
  }
  return name.startsWith(ORBIT_TOOL_PREFIX) ? name.slice(ORBIT_TOOL_PREFIX.length) : null;
}

export function toolCallSummary(name: string, args: Arguments, orbitTool?: string): string {
  const tool = findOrbitTool(name, orbitTool);
  const summary = tool === null ? builtInToolSummary(name, args) : orbitToolSummary(tool, args);
  return cutText(summary, TOOL_CALL_SUMMARY_LIMIT);
}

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

export function toolCallTitle(name: string, args: Arguments, orbitTool?: string): string {
  return Object.keys(args).length === 0 ? name : toolCallSummary(name, args, orbitTool);
}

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

export function finishToolCall(call: ToolCall, event: ToolCallFinished | AgentReply): ToolCall {
  const output = event.type === "agent_reply" ? event.text : event.output;
  return { ...call, status: event.is_error === true ? "failed" : "passed", output };
}

export function endToolCall(call: ToolCall): ToolCall {
  return call.status === "running" ? { ...call, status: "no_result" } : call;
}

export function lineCount(text: string): string {
  return countNoun(textLines(text).length, "line");
}

const NO_MATCHES: ReadonlySet<string> = new Set(["No matches found", "No files found"]);

const SEARCH_NOTES: readonly RegExp[] = [
  /^Found \d+ /,
  /^\((?:Results are truncated\. |Showing \d+ of \d+ matching files; |Showing the first \d+ files; )/,
  /^(?:\[Showing results with pagination = |No entries at this offset\b)/,
];

const EXIT_CODE = /^Exit code (\d+)\b/m;

export type FinishedResult =
  | { readonly tone: "ok" | "err"; readonly words: string }
  | { readonly tone: "change"; readonly added: number; readonly removed: number | null };

export type CallResult =
  | { readonly tone: "running" }
  | { readonly tone: "plain"; readonly words: string }
  | FinishedResult;

const sayOk = (words: string): FinishedResult => ({ tone: "ok", words });

function describeChange(name: string, args: Arguments, output: string): FinishedResult {
  const change = diffChange(name, args);
  return change === null
    ? sayOk(lineCount(output))
    : { tone: "change", added: change[0], removed: change[1] };
}

function written(args: Arguments, output: string): FinishedResult {
  const change = diffChange("Write", args);
  return change === null
    ? sayOk(lineCount(output))
    : { tone: "change", added: change[0], removed: null };
}

function isMatch(line: string): boolean {
  return line.trim() !== "" && !SEARCH_NOTES.some((note) => note.test(line));
}

function found(output: string): FinishedResult {
  const lines = NO_MATCHES.has(output.trim()) ? [] : textLines(output);
  const count = lines.filter(isMatch).length;
  return sayOk(countNoun(count, "match", "matches"));
}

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

function readFailure(name: string, output: string): FinishedResult {
  if (name !== "Bash") {
    return { tone: "err", words: lineCount(output) };
  }
  const exit = EXIT_CODE.exec(output);
  return { tone: "err", words: exit === null ? "" : `exit ${exit[1]}` };
}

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

function markResult(result: FinishedResult): string {
  if (result.tone === "change") {
    return result.removed === null ? `✓ +${result.added}` : `✓ +${result.added} −${result.removed}`;
  }
  const mark = result.tone === "ok" ? "✓" : "✗";
  return result.words === "" ? mark : `${mark} ${result.words}`;
}

export function toolResultSummary(
  name: string,
  args: Arguments,
  output: string,
  outcome: "passed" | "failed",
): string {
  return markResult(readFinishedResult(name, args, output, outcome));
}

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

export interface RequestReply {
  readonly tone: "running" | "ok" | "err" | "plain";
  readonly words: string;
}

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

/** The spinner turns between `lead` and `text` while the call runs. */
export interface CallLine {
  readonly lead: string;
  readonly text: string;
  readonly kind: EntryKind;
}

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

function clipReplyLine(reply: string): string {
  return cutText(firstLine(reply.trim()).trim(), REPLY_LIMIT);
}

function addReply(mark: string, reply: string): string {
  const first = clipReplyLine(reply);
  return first === "" ? mark : `${mark} ${first}`;
}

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

export function callLine(call: ToolCall, agent: string | null): CallLine {
  return call.kind === "request" ? requestLine(call, agent) : toolLine(call, agent);
}
