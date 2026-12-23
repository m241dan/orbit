import type { AppState } from "../state/app";
import type { Entry } from "../state/conversation";
import { findAgentTask } from "./agents";
import { type Ink, parseAnsi, stripEscapes } from "./ansi";
import { NUMBERED_LINE, type NumberedEdit, numberEdits } from "./diffNumbers";
import { type Arguments, type Change, EDIT_SEPARATOR, fileDiff } from "./diffs";
import {
  findLanguage,
  highlightCode,
  highlightLines,
  JSON_LANGUAGE,
  type Segment,
} from "./highlight";
import type { ToolCall } from "./toolCalls";
import { textLines } from "./transcript";
import { countNoun } from "./wording";

export const DETAIL_LINE_LIMIT = 200;

export const DETAIL_TITLE = "Detail";
export const COPY_ALL_HINT = "y copies all";
export const NO_DETAILS = "No details for this entry";
export const WAITING = "waiting for output…";
export const EMPTY_DIFF = "no lines changed";
export const COPY_LABEL = "Copy";
export const COPY_OUTPUT_LABEL = "Copy the call's whole output";
export const CLOSE_LABEL = "Close the detail pane";
export const CLOSE_TITLE = "Close";

export type Tone = "plain" | "header" | "dim" | "error";

export interface Span {
  readonly text: string;
  readonly tone: Tone;
  readonly classes?: readonly string[];
  readonly ink?: Ink;
}

export type Row = { readonly kind: "rule" } | { readonly kind: "line"; readonly spans: Span[] };

type Render = (text: string) => Row[];
type View = (call: ToolCall) => Row[] | null;

const RULE: Row = { kind: "rule" };

function line(...spans: Span[]): Row {
  return { kind: "line", spans };
}

function span(text: string, tone: Tone = "plain"): Span {
  return { text, tone };
}

function drawSegment(segment: Segment): Span {
  return { text: segment.text, tone: "plain", classes: segment.classes };
}

function drawSegments(segments: readonly Segment[]): Span[] {
  return segments.length === 0 ? [span("")] : segments.map(drawSegment);
}

function drawCodeLine(segments: readonly Segment[]): Row {
  return line(...drawSegments(segments));
}

export function detailTitle(call: ToolCall | null): string {
  return call === null ? DETAIL_TITLE : `${DETAIL_TITLE} · ${call.summary}`;
}

export interface DetailHead {
  readonly tool: string | null;
  readonly title: string;
}

export function readDetailHead(call: ToolCall | null): DetailHead {
  if (call === null) {
    return { tool: null, title: DETAIL_TITLE };
  }
  const { name, summary } = call;
  const title = summary.startsWith(`${name} `) ? summary.slice(name.length + 1) : summary;
  return { tool: name, title: title === name ? "" : title };
}

export function wordDetailMaker(agent: string | null, task: string | null): string {
  return [agent, task].filter((each) => each !== null).join(" · ");
}

export interface Maker {
  readonly agent: string | null;
  readonly task: string | null;
  readonly role: string | null;
}

export function findMaker(state: AppState, entry: Entry | null): Maker {
  const agent = entry?.agent ?? null;
  return {
    agent,
    task: findAgentTask(state.agentsPane.rows, agent),
    role: agent === null ? null : (state.conversation.roles[agent] ?? null),
  };
}

/** Indented by two, as Python's `json.dumps(indent=2)` writes it. */
function dumpJson(value: unknown): string {
  return JSON.stringify(value, null, 2);
}

export function detailCopy(call: ToolCall | null): string | null {
  return call === null ? null : (diffCopy(call) ?? outputCopy(call));
}

function diffCopy(call: ToolCall): string | null {
  const diff = call.kind === "request" ? null : fileDiff(call.name, call.args);
  return diff === null || diff.lines.length === 0 ? null : diff.lines.join("\n");
}

function outputCopy(call: ToolCall): string {
  const waiting = call.status === "running" || call.status === "no_result";
  if (waiting || call.output === "") {
    return dumpJson(call.args);
  }
  return call.kind === "tool" && call.name === "Bash" ? stripEscapes(call.output) : call.output;
}

export function copiedNote(text: string): string {
  return `Copied ${countNoun(textLines(text).length, "line")}`;
}

export function copyFailedNote(error: unknown): string {
  return `Couldn't copy: ${String(error)}`;
}

export function capOutput(output: string, render: Render, limit = DETAIL_LINE_LIMIT): Row[] {
  const lines = textLines(output);
  if (lines.length <= limit) {
    return render(output);
  }
  const kept = Math.floor(limit / 2);
  const omitted = countNoun(lines.length - 2 * kept, "line");
  return [
    ...render(lines.slice(0, kept).join("\n")),
    line(span(`… ${omitted} omitted · ${COPY_ALL_HINT} …`, "dim")),
    ...render(lines.slice(-kept).join("\n")),
  ];
}

function inTone(tone: Tone): Render {
  return (text) => textLines(text).map((each) => line(span(each, tone)));
}

function shown(header: Row[] | null, call: ToolCall, render: Render): Row[] {
  return [...(header ?? []), RULE, ...drawOutput(call, render)];
}

function drawOutput(call: ToolCall, render: Render): Row[] {
  return call.status === "running" ? [line(span(WAITING, "dim"))] : capOutput(call.output, render);
}

function textAt(args: Arguments, key: string): string | null {
  const value = args[key];
  return typeof value === "string" ? value : null;
}

function readHeader(path: string, args: Arguments): Row[] {
  const keys = ["offset", "limit"].filter((key) => key in args);
  const given = keys.map((key) => `${key} ${String(args[key])}`).join(", ");
  return [line(span(path, "header"), ...(given === "" ? [] : [span(` (${given})`, "dim")]))];
}

function readView(call: ToolCall): Row[] | null {
  const path = textAt(call.args, "file_path");
  if (path === null) {
    return null;
  }
  const language = findLanguage(path);
  return shown(readHeader(path, call.args), call, (text) => readOutput(text, language));
}

export function readOutput(output: string, language: string | null = null): Row[] {
  const lines = textLines(output);
  const end = lines.findIndex((each) => !NUMBERED_LINE.test(each));
  const count = end === -1 ? lines.length : end;
  const matches = lines.slice(0, count).map((each) => NUMBERED_LINE.exec(each) as RegExpExecArray);
  const width = Math.max(0, ...matches.map((match) => String(match[1]).length));
  const code = matches.map((match) => String(match[2]));
  const highlighted =
    language === null ? code.map((text) => [{ text, classes: [] }]) : highlightCode(code, language);
  const numbered = matches.map((match, place) =>
    line(
      span(`${String(match[1]).padStart(width)} `, "dim"),
      ...drawSegments(highlighted[place] as Segment[]),
    ),
  );
  return [...numbered, ...lines.slice(count).map((each) => line(span(each)))];
}

function bashView(call: ToolCall): Row[] | null {
  const command = textAt(call.args, "command");
  if (command === null) {
    return null;
  }
  const header = [line(span(`$ ${command}`, "header"))];
  return shown(header, call, drawAnsi);
}

export function drawAnsi(output: string): Row[] {
  const lines = textLines(output);
  if (lines.length === 0) {
    return [];
  }
  const runs = parseAnsi(lines.join("\n"));
  const pieces = runs.flatMap((run) =>
    run.text.split("\n").map((text, place) => ({ text, ink: run.ink, breaks: place > 0 })),
  );
  return pieces
    .reduce<Span[][]>(
      (rows, piece) => {
        if (piece.breaks) {
          rows.push([]);
        }
        if (piece.text !== "") {
          (rows.at(-1) as Span[]).push({ text: piece.text, tone: "plain", ink: piece.ink });
        }
        return rows;
      },
      [[]],
    )
    .map((spans) => (spans.length === 0 ? line(span("")) : line(...spans)));
}

function searchView(call: ToolCall): Row[] | null {
  const pattern = textAt(call.args, "pattern");
  if (pattern === null) {
    return null;
  }
  const path = textAt(call.args, "path");
  const header = line(span(pattern, "header"), ...(path === null ? [] : [span(` in ${path}`)]));
  return shown([header], call, inTone("plain"));
}

function editView(call: ToolCall): Row[] | null {
  if (fileDiff(call.name, call.args) === null) {
    return null;
  }
  return call.status === "passed"
    ? []
    : drawOutput(call, inTone(call.status === "failed" ? "error" : "dim"));
}

export type DiffLineKind = "kept" | "added" | "removed" | "hunk";

/** `number` is a removed line's in the old file, the others' in the new; `null` when unsure. */
export interface DiffLine {
  readonly kind: DiffLineKind;
  readonly number: number | null;
  readonly text: string;
}

export interface DetailDiff {
  readonly path: string;
  readonly lines: readonly DiffLine[];
  readonly change: Change;
}

const DIFF_KINDS: Readonly<Record<string, DiffLineKind>> = { "-": "removed", "+": "added" };

export function readDetailDiff(
  call: ToolCall | null,
  limit = DETAIL_LINE_LIMIT,
): DetailDiff | null {
  const diff = call === null || call.kind === "request" ? null : fileDiff(call.name, call.args);
  if (call === null || diff === null) {
    return null;
  }
  const edits = numberEdits(call.name, diff.lines, call.output);
  const sure = call.status === "failed" ? edits.map(forgetNumbers) : edits;
  const lines = sure.flatMap((edit, index) => [
    ...drawEditHead(edit, index, sure.length > 1),
    ...edit.lines.map((each, place) => drawDiffLine(each, edit.numbers[place] ?? null)),
  ]);
  return { path: diff.path, lines: capDiff(lines, limit), change: countChange(diff.lines) };
}

function forgetNumbers(edit: NumberedEdit): NumberedEdit {
  return { ...edit, start: null, numbers: edit.numbers.map(() => null) };
}

function drawEditHead(edit: NumberedEdit, index: number, several: boolean): DiffLine[] {
  if (edit.start !== null && edit.lines.length > 0) {
    return [drawHunk(wordHunk(edit.lines, edit.start, several))];
  }
  return index ? [drawHunk(EDIT_SEPARATOR)] : [];
}

/**
 * One of `several` edits gets just its new side, as its start is in the file after every edit,
 * whose others may have moved its old side's.
 */
function wordHunk(lines: readonly string[], start: number, several: boolean): string {
  const counted = (marker: string) => lines.filter((each) => !each.startsWith(marker)).length;
  const startOfEmptySide = start - 1;
  const side = (count: number) => `${count === 0 ? startOfEmptySide : start},${count}`;
  const fresh = `+${side(counted("-"))}`;
  return several ? `@@ ${fresh} @@` : `@@ -${side(counted("+"))} ${fresh} @@`;
}

function drawDiffLine(text: string, number: number | null): DiffLine {
  return { kind: DIFF_KINDS[text.slice(0, 1)] ?? "kept", number, text: text.slice(1) };
}

function drawHunk(text: string): DiffLine {
  return { kind: "hunk", number: null, text };
}

function capDiff(lines: readonly DiffLine[], limit: number): DiffLine[] {
  if (lines.length === 0) {
    return [drawHunk(EMPTY_DIFF)];
  }
  if (lines.length <= limit) {
    return [...lines];
  }
  const kept = Math.floor(limit / 2);
  const omitted = countNoun(lines.length - 2 * kept, "line");
  return [
    ...lines.slice(0, kept),
    drawHunk(`… ${omitted} omitted · ${COPY_ALL_HINT} …`),
    ...lines.slice(-kept),
  ];
}

function countChange(lines: readonly string[]): Change {
  const counted = (marker: string) => lines.filter((each) => each.startsWith(marker)).length;
  return [counted("+"), counted("-")];
}

export function prettyJson(text: string): string | null {
  try {
    const value: unknown = JSON.parse(text);
    return typeof value === "object" && value !== null ? dumpJson(value) : null;
  } catch {
    return null;
  }
}

export function drawJson(json: string): Row[] {
  return highlightLines(json, JSON_LANGUAGE).map(drawCodeLine);
}

function argumentRows(call: ToolCall): Row[] | null {
  return Object.keys(call.args).length === 0 ? null : drawJson(dumpJson(call.args));
}

function genericView(call: ToolCall): Row[] {
  const json = prettyJson(call.output);
  return json === null
    ? shown(argumentRows(call), call, inTone("plain"))
    : shown(argumentRows(call), { ...call, output: json }, drawJson);
}

function requestView(call: ToolCall): Row[] {
  const reply = { ...call, output: `orbit: ${call.output}` };
  return shown(argumentRows(call), reply, inTone(call.status === "failed" ? "error" : "plain"));
}

const TOOL_VIEWS: Readonly<Record<string, View>> = {
  Read: readView,
  Bash: bashView,
  Grep: searchView,
  Glob: searchView,
  Edit: editView,
  MultiEdit: editView,
  Write: editView,
};

/** For an edit, just what shows under its diff, which `readDetailDiff` gives. */
export function detailBody(call: ToolCall | null): Row[] {
  if (call === null) {
    return [line(span(NO_DETAILS, "dim"))];
  }
  return viewCall(call)(call) ?? genericView(call);
}

function viewCall(call: ToolCall): View {
  return call.kind === "request" ? requestView : (TOOL_VIEWS[call.name] ?? genericView);
}
