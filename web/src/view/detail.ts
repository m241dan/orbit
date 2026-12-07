/**
 * The detail pane: the full content of a tool call or request to orbit, ported from
 * `orbit.tui.view.detail` and `orbit.tui.view.detail_views`: its title, what `y` copies, and
 * what it shows for each tool, as rows of styled text: its arguments in the form that suits the
 * tool, a rule, then its output, capped.
 */

import { type Ink, parseAnsi, stripEscapes } from "./ansi";
import { diffNumbers, NUMBERED_LINE, numberedDiff } from "./diffNumbers";
import { type Arguments, type FileDiff, fileDiff } from "./diffs";
import {
  findLanguage,
  highlightCode,
  highlightLines,
  JSON_LANGUAGE,
  type Segment,
} from "./highlight";
import type { ToolCall } from "./toolCalls";
import { textLines } from "./transcript";
import { countNoun } from "./workspaces";

/** The most lines of output the detail pane shows; longer output keeps its two ends. */
export const DETAIL_LINE_LIMIT = 200;

export const DETAIL_TITLE = "Detail";
export const COPY_HINT = "y copy";
export const COPY_ALL_HINT = "y copies all";
export const NO_DETAILS = "No details for this entry";
export const WAITING = "waiting for output…";
export const EMPTY_DIFF = "no lines changed";

/** The fewest lines the conversation's area may hold before the open pane covers all of it. */
export const DETAIL_COVER_BELOW = 20;

/**
 * Where the open pane sits in the conversation's area: below the entries, or covering them while
 * the area is too short for both.
 */
export type PaneFit = "below" | "covering";

/** Where the open pane sits in an area `height` high, holding lines `lineHeight` high. */
export function fitDetail(height: number, lineHeight: number): PaneFit {
  return height / lineHeight < DETAIL_COVER_BELOW ? "covering" : "below";
}

/** How a piece of the detail pane's text is drawn. */
export type Tone = "plain" | "header" | "dim" | "error" | "removed" | "added";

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

/** The detail pane's title: `call`'s summary and a hint that `y` copies it, if there's a call. */
export function detailTitle(call: ToolCall | null): string {
  return call === null ? DETAIL_TITLE : `${DETAIL_TITLE} · ${call.summary} · ${COPY_HINT}`;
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
  const output =
    call.status === "running" ? [line(span(WAITING, "dim"))] : capOutput(call.output, render);
  return [...(header ?? []), RULE, ...output];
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
 * The file's path, the diff `call` makes to it, its lines numbered where that's sure, or a dim
 * note when it has none, then its output, dim, or red if it failed.
 */
function diffView(call: ToolCall): Row[] | null {
  const diff = fileDiff(call.name, call.args);
  if (diff === null) {
    return null;
  }
  const header = [line(span(diff.path, "header")), RULE, ...diffRows(call, diff)];
  return shown(header, call, inTone(call.status === "failed" ? "error" : "dim"));
}

/** `diff`'s lines, numbered as `call`'s output shows them and capped, or a dim note without any. */
function diffRows(call: ToolCall, diff: FileDiff): Row[] {
  if (diff.lines.length === 0) {
    return [line(span(EMPTY_DIFF, "dim"))];
  }
  const numbers =
    call.status === "failed"
      ? diff.lines.map(() => null)
      : diffNumbers(call.name, diff.lines, call.output);
  const [numbered, gutter] = numberedDiff(diff.lines, numbers);
  return capOutput(numbered.join("\n"), (text) => diffText(text, gutter));
}

/** How a diff's removed and added lines are drawn; the rest are dim. */
const DIFF_TONES: Readonly<Record<string, Tone>> = { "-": "removed", "+": "added" };

/**
 * The lines of `diff`, each after a dim column `gutter` wide: removed ones red, added ones green
 * and the rest dim.
 */
export function diffText(diff: string, gutter = 0): Row[] {
  return textLines(diff).map((each) => {
    const body = each.slice(gutter);
    const numbers = gutter === 0 ? [] : [span(each.slice(0, gutter), "dim")];
    return line(...numbers, span(body, DIFF_TONES[body.slice(0, 1)] ?? "dim"));
  });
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
  Edit: diffView,
  MultiEdit: diffView,
  Write: diffView,
};

/**
 * What the detail pane shows for `call`: a header in the form that suits its tool, a rule, then
 * its output or orbit's reply, or a dim note that it's still waiting; a dim note when there's no
 * call. A call whose arguments don't suit its tool's view shows them as JSON, or nothing when it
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
