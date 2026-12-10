/**
 * The detail pane: the full content of a tool call or request to orbit, ported from
 * `orbit.tui.view.detail` and `orbit.tui.view.detail_views`: its title, what `y` copies, and
 * what it shows for each tool, as rows of styled text: its arguments in the form that suits the
 * tool, a rule, then its output, capped.
 */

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

/** The most lines of output the detail pane shows; longer output keeps its two ends. */
export const DETAIL_LINE_LIMIT = 200;

export const DETAIL_TITLE = "Detail";
export const COPY_ALL_HINT = "y copies all";
export const NO_DETAILS = "No details for this entry";
export const WAITING = "waiting for output…";
export const EMPTY_DIFF = "no lines changed";
/** What the inspector's copy button says. */
export const COPY_LABEL = "Copy";
/** What the inspector's copy button does, which its title names with its key. */
export const COPY_OUTPUT_LABEL = "Copy the call's whole output";
/** The label of the inspector's close button. */
export const CLOSE_LABEL = "Close the detail pane";
/** What the inspector's close button does, which its title names with its key. */
export const CLOSE_TITLE = "Close";

/** How a piece of the detail pane's text is drawn. */
export type Tone = "plain" | "header" | "dim" | "error";

/**
 * A piece of a row's `text`, drawn in its `tone`; in highlighted code, with the highlight.js
 * `classes` of the tokens it's in, and in a command's output, in the terminal's `ink`.
 */
export interface Span {
  readonly text: string;
  readonly tone: Tone;
  readonly classes?: readonly string[];
  readonly ink?: Ink;
}

/** A row of the detail pane: a rule, or a line of text in pieces. */
export type Row = { readonly kind: "rule" } | { readonly kind: "line"; readonly spans: Span[] };

type Render = (text: string) => Row[];
type View = (call: ToolCall) => Row[] | null;

const RULE: Row = { kind: "rule" };

/** A line of `spans`. */
function line(...spans: Span[]): Row {
  return { kind: "line", spans };
}

/** `text` drawn in `tone`. */
function span(text: string, tone: Tone = "plain"): Span {
  return { text, tone };
}

/** `segment` of highlighted code, drawn plain in its classes. */
function drawSegment(segment: Segment): Span {
  return { text: segment.text, tone: "plain", classes: segment.classes };
}

/** The pieces of a line of highlighted `segments`, or an empty piece when there are none. */
function drawSegments(segments: readonly Segment[]): Span[] {
  return segments.length === 0 ? [span("")] : segments.map(drawSegment);
}

/** A line of highlighted `segments`. */
function drawCodeLine(segments: readonly Segment[]): Row {
  return line(...drawSegments(segments));
}

/** The detail pane's title: `call`'s summary, if there's a call. */
export function detailTitle(call: ToolCall | null): string {
  return call === null ? DETAIL_TITLE : `${DETAIL_TITLE} · ${call.summary}`;
}

/** What heads the detail pane: the `tool` called, if there's a call, and the call's `title`. */
export interface DetailHead {
  readonly tool: string | null;
  readonly title: string;
}

/**
 * What heads the detail pane for `call`: its tool, and its summary without the tool's name, or
 * nothing when the summary is the name alone; `Detail` when there's no call.
 */
export function readDetailHead(call: ToolCall | null): DetailHead {
  if (call === null) {
    return { tool: null, title: DETAIL_TITLE };
  }
  const { name, summary } = call;
  const title = summary.startsWith(`${name} `) ? summary.slice(name.length + 1) : summary;
  return { tool: name, title: title === name ? "" : title };
}

/**
 * Who made the call the detail pane shows: its `agent`, and the `task` it works on, as words,
 * each if known.
 */
export function wordDetailMaker(agent: string | null, task: string | null): string {
  return [agent, task].filter((each) => each !== null).join(" · ");
}

/** Who made a call: its `agent`, the `task` it works on, worded, and the agent's `role`, where known. */
export interface Maker {
  readonly agent: string | null;
  readonly task: string | null;
  readonly role: string | null;
}

/**
 * Who made the call of `entry`, if any, in `state`: its agent, the task the agents pane says the
 * agent works on, and the agent's role.
 */
export function findMaker(state: AppState, entry: Entry | null): Maker {
  const agent = entry?.agent ?? null;
  return {
    agent,
    task: findAgentTask(state.agentsPane.rows, agent),
    role: agent === null ? null : (state.conversation.roles[agent] ?? null),
  };
}

/** `value` as JSON indented by two, as Python's `json.dumps(indent=2)` writes it. */
function dumpJson(value: unknown): string {
  return JSON.stringify(value, null, 2);
}

/**
 * What `y` copies from the detail pane for `call`: the whole diff an edit makes, if it has
 * lines, else its whole output or reply, or its arguments as JSON while it runs or when it has
 * no output; `null` when there's no call.
 */
export function detailCopy(call: ToolCall | null): string | null {
  return call === null ? null : (diffCopy(call) ?? outputCopy(call));
}

/** The whole diff `call` makes, if it's an edit with lines. */
function diffCopy(call: ToolCall): string | null {
  const diff = call.kind === "request" ? null : fileDiff(call.name, call.args);
  return diff === null || diff.lines.length === 0 ? null : diff.lines.join("\n");
}

/**
 * `call`'s whole output, a command's without its terminal escapes, or its arguments as JSON while
 * it runs or when it has none.
 */
function outputCopy(call: ToolCall): string {
  const waiting = call.status === "running" || call.status === "no_result";
  if (waiting || call.output === "") {
    return dumpJson(call.args);
  }
  return call.kind === "tool" && call.name === "Bash" ? stripEscapes(call.output) : call.output;
}

/** The note that `text` was copied, counting its lines. */
export function copiedNote(text: string): string {
  return `Copied ${countNoun(textLines(text).length, "line")}`;
}

/** The note that copying failed, saying the browser's `error`. */
export function copyFailedNote(error: unknown): string {
  return `Couldn't copy: ${String(error)}`;
}

/**
 * `output` drawn by `render`; with more than `limit` lines, just its first and last halves of
 * that, each drawn on its own, with a dim line between them counting the lines left out and
 * saying `y` copies them all.
 */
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

/** How to draw text as rows, each line of it in `tone`. */
function inTone(tone: Tone): Render {
  return (text) => textLines(text).map((each) => line(span(each, tone)));
}

/**
 * `header`, if there is one, a rule, then `call`'s output capped and drawn by `render`, or a dim
 * note while it runs.
 */
function shown(header: Row[] | null, call: ToolCall, render: Render): Row[] {
  return [...(header ?? []), RULE, ...drawOutput(call, render)];
}

/** `call`'s output capped and drawn by `render`, or a dim note while it runs. */
function drawOutput(call: ToolCall, render: Render): Row[] {
  return call.status === "running" ? [line(span(WAITING, "dim"))] : capOutput(call.output, render);
}

/** The text at `key` in `args`, or `null` when it's missing or not text. */
function textAt(args: Arguments, key: string): string | null {
  const value = args[key];
  return typeof value === "string" ? value : null;
}

/** The Read call's path, then the `offset` and `limit` it gives, dim. */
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

/**
 * Read's `output`: its numbered lines, each after its number in a dim column, highlighted as
 * `language` if it's known, then any lines after them as plain text.
 */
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

/** A command's `output`, each line in pieces drawn in its terminal's colours. */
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

/**
 * What the detail pane shows under an edit's diff: nothing once it passed, else its output, dim,
 * or red if it failed, or a dim note while it runs; `null` when its arguments make no diff.
 */
function editView(call: ToolCall): Row[] | null {
  if (fileDiff(call.name, call.args) === null) {
    return null;
  }
  return call.status === "passed"
    ? []
    : drawOutput(call, inTone(call.status === "failed" ? "error" : "dim"));
}

/** How a line of an edit's diff is drawn: kept, added, removed, or a line between the others. */
export type DiffLineKind = "kept" | "added" | "removed" | "hunk";

/**
 * A line of an edit's diff, drawn as its `kind` says, with its `number` if it's sure, a removed
 * line's in the old file and the others' in the new, and its `text` without its marker.
 */
export interface DiffLine {
  readonly kind: DiffLineKind;
  readonly number: number | null;
  readonly text: string;
}

/**
 * The diff an edit makes to the file at `path`: its `lines`, capped, and how many lines it adds
 * and removes, its `change`.
 */
export interface DetailDiff {
  readonly path: string;
  readonly lines: readonly DiffLine[];
  readonly change: Change;
}

/** How each diff line's marker says how it's drawn. */
const DIFF_KINDS: Readonly<Record<string, DiffLineKind>> = { "-": "removed", "+": "added" };

/**
 * The diff `call` makes, if it's an edit whose arguments make one: its lines numbered as its
 * output shows them, none if it failed, each edit headed by its hunk header once its numbers are
 * known, else by a line between it and the edit before, with a note when it has none, and with more than
 * `limit` lines, just its first and last halves of that, a note between them counting the lines
 * left out and saying `y` copies them all.
 */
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

/** `edit` with no numbers, as though its output showed none. */
function forgetNumbers(edit: NumberedEdit): NumberedEdit {
  return { ...edit, start: null, numbers: edit.numbers.map(() => null) };
}

/**
 * The line heading `edit`, the diff's edit at `index`: its hunk header once its start is known
 * and it has lines, just its new side's if it's one of `several` edits, else the line between
 * edits after the first, else none.
 */
function drawEditHead(edit: NumberedEdit, index: number, several: boolean): DiffLine[] {
  if (edit.start !== null && edit.lines.length > 0) {
    return [drawHunk(wordHunk(edit.lines, edit.start, several))];
  }
  return index ? [drawHunk(EDIT_SEPARATOR)] : [];
}

/**
 * The hunk header of an edit's `lines` starting at line `start`, as a unified diff's: where each
 * side starts and how many lines it has, context included (`@@ -23,2 +23,3 @@`); just the new
 * side (`@@ +40,1 @@`) if it's one of `several` edits, whose start comes from the file after
 * every edit, so the others may have moved its old side's, as they may a removed line's number.
 */
function wordHunk(lines: readonly string[], start: number, several: boolean): string {
  const counted = (marker: string) => lines.filter((each) => !each.startsWith(marker)).length;
  // A side with no lines starts, as in a unified diff, at the line before.
  const side = (count: number) => `${count === 0 ? start - 1 : start},${count}`;
  const fresh = `+${side(counted("-"))}`;
  return several ? `@@ ${fresh} @@` : `@@ -${side(counted("+"))} ${fresh} @@`;
}

/** The diff line `text`, numbered `number`: kept, added or removed. */
function drawDiffLine(text: string, number: number | null): DiffLine {
  return { kind: DIFF_KINDS[text.slice(0, 1)] ?? "kept", number, text: text.slice(1) };
}

/** A line between a diff's others, saying `text`. */
function drawHunk(text: string): DiffLine {
  return { kind: "hunk", number: null, text };
}

/**
 * `lines`, or a note that no lines changed when there are none, or with more than `limit`, just
 * its first and last halves of that and a note between them counting the lines left out.
 */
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

/** How many of a diff's `lines` are added and how many removed. */
function countChange(lines: readonly string[]): Change {
  const counted = (marker: string) => lines.filter((each) => each.startsWith(marker)).length;
  return [counted("+"), counted("-")];
}

/** `text` indented, if it's a JSON object or array, else `null`. */
export function prettyJson(text: string): string | null {
  try {
    const value: unknown = JSON.parse(text);
    return typeof value === "object" && value !== null ? dumpJson(value) : null;
  } catch {
    return null;
  }
}

/** `json`'s lines, highlighted. */
export function drawJson(json: string): Row[] {
  return highlightLines(json, JSON_LANGUAGE).map(drawCodeLine);
}

/**
 * `call`'s arguments as highlighted JSON; `null` when it has none, so its body begins with the
 * rule.
 */
function argumentRows(call: ToolCall): Row[] | null {
  return Object.keys(call.args).length === 0 ? null : drawJson(dumpJson(call.args));
}

/**
 * `call`'s arguments as highlighted JSON, if it has any, then its output, indented and
 * highlighted if it's a JSON object or array.
 */
function genericView(call: ToolCall): Row[] {
  const json = prettyJson(call.output);
  return json === null
    ? shown(argumentRows(call), call, inTone("plain"))
    : shown(argumentRows(call), { ...call, output: json }, drawJson);
}

/** A request's arguments as JSON, if it has any, then orbit's reply, red if it's an error. */
function requestView(call: ToolCall): Row[] {
  const reply = { ...call, output: `orbit: ${call.output}` };
  return shown(argumentRows(call), reply, inTone(call.status === "failed" ? "error" : "plain"));
}

/** How the detail pane shows the calls of the tools that have a view of their own. */
const TOOL_VIEWS: Readonly<Record<string, View>> = {
  Read: readView,
  Bash: bashView,
  Grep: searchView,
  Glob: searchView,
  Edit: editView,
  MultiEdit: editView,
  Write: editView,
};

/**
 * What the detail pane shows for `call`: a header in the form that suits its tool, a rule, then
 * its output or orbit's reply, or a dim note that it's still waiting; under an edit's diff, which
 * `readDetailDiff` gives, just its output; a dim note when there's no call. A call whose arguments don't suit its tool's view shows them as JSON, or nothing when it
 * has none, so its body begins with the rule.
 */
export function detailBody(call: ToolCall | null): Row[] {
  if (call === null) {
    return [line(span(NO_DETAILS, "dim"))];
  }
  return viewCall(call)(call) ?? genericView(call);
}

/** How the detail pane shows `call`: a request's view, else its tool's own, else as JSON. */
function viewCall(call: ToolCall): View {
  return call.kind === "request" ? requestView : (TOOL_VIEWS[call.name] ?? genericView);
}
