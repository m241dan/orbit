/**
 * Reading a batch file and its repository list in the browser. This mirrors
 * `orbit.protocol.batches`' `parse_repos_path`, `parse_repository_entries`, `classify_entry` and
 * `parse_batch_file`, with the rules of its `find_spec_problems` and the messages pydantic gives
 * `BatchSpec` and `StageSpec`, so a batch file is refused here for the reasons, and in the words,
 * the CLI and the TUI give; a change to those functions changes these with it.
 */

import { parse, TomlError } from "smol-toml";
import type { BatchSpec, StageSpec } from "../protocol";
import { isUrl, simplifyPath } from "./workspaces";

/** How many repositories a batch runs at once when its file doesn't say, as in `orbit.protocol.batches`. */
export const DEFAULT_PARALLEL = 4;
/** The placeholders a stage's handoff may use. */
const HANDOFF_PLACEHOLDERS: ReadonlySet<string> = new Set(["repo", "path", "summary"]);
const SCHEME = /^[A-Za-z][A-Za-z0-9+.-]*:\/\//;
const TOML_PREFIX = "Invalid TOML document: ";

/** The kind of a repository-list entry: a URL orbit can clone, another with a scheme, or a path. */
export type EntryKind = "clone_url" | "other_scheme" | "path";

/**
 * Why a batch file was refused: it isn't TOML (`not_toml`), or it's TOML that isn't a valid batch
 * (`invalid`), with the messages of the `problems` that say so, every one an error.
 */
export interface BatchFileError {
  readonly kind: "not_toml" | "invalid";
  readonly problems: readonly string[];
}

/** A batch's spec as a batch file gives it, every field filled in, as `BatchSpec` dumps it. */
export type ReadSpec = Required<Omit<BatchSpec, "stages">> & {
  readonly stages: Required<StageSpec>[];
};

/** A TOML table, as smol-toml reads one. */
type Table = Readonly<Record<string, unknown>>;

/** What reading TOML gives: the document's table, or why it isn't TOML. */
type ReadToml = { readonly kind: "table"; readonly table: Table } | BatchFileError;

/** A problem with a field: where it is, its keys and indexes in order, and its message. */
interface Problem {
  readonly where: readonly (string | number)[];
  readonly message: string;
}

/** What a field's rule makes of its value: the value it takes, or the problems refusing it. */
type Taken<T> =
  | { readonly kind: "taken"; readonly value: T }
  | { readonly kind: "refused"; readonly problems: readonly Problem[] };

/** A field of a model: its key, its rule, the value it has while absent or refused, and whether it's required. */
interface Field<T> {
  readonly key: string;
  readonly rule: (value: unknown) => Taken<T>;
  readonly fallback: T;
  readonly presence: "required" | "optional";
}

/** A model's value as its fields gave it, and the problems with them. */
interface Checked<T> {
  readonly value: T;
  readonly problems: readonly Problem[];
}

const SPEC_KEYS: readonly string[] = ["name", "repos", "parallel", "hub", "stages"];
const STAGE_KEYS: readonly string[] = ["title", "goal", "done", "handoff"];
const NO_STAGE: Required<StageSpec> = { title: "", goal: "", done: "", handoff: null };

/** The entries of the repository list `reposText`: its lines, stripped, but blank ones and comments. */
export function parseRepositoryEntries(reposText: string): string[] {
  return reposText
    .split(/\r\n|\r|\n/)
    .map((line) => line.trim())
    .filter((line) => line !== "" && !line.startsWith("#"));
}

/** The kind of the repository-list `entry`: a URL orbit can clone, another with a scheme, or a path. */
export function classifyEntry(entry: string): EntryKind {
  if (isUrl(entry)) {
    return "clone_url";
  }
  return SCHEME.test(entry) ? "other_scheme" : "path";
}

/** The repository list's path the batch file `text` names in `repos`, or why it can't be read from it. */
export function parseReposPath(text: string): string | BatchFileError {
  const read = parseToml(text);
  if (read.kind !== "table") {
    return read;
  }
  const repos = read.table.repos;
  if (typeof repos === "string" && repos !== "") {
    return repos;
  }
  return refuse("repos must name the repository list file, such as repos.txt.");
}

/**
 * The batch the batch file `text` describes, with the entries of the repository list `reposText`,
 * or why it's refused: it isn't TOML, isn't a valid batch, or breaks one of the batch's rules.
 */
export function parseBatchFile(text: string, reposText: string): ReadSpec | BatchFileError {
  const read = parseToml(text);
  if (read.kind !== "table") {
    return read;
  }
  const checked = checkSpec(read.table, parseRepositoryEntries(reposText));
  if (checked.problems.length > 0) {
    return refuse(...checked.problems.map(describeProblem));
  }
  const problems = findSpecProblems(checked.value);
  return problems.length > 0 ? refuse(...problems) : checked.value;
}

/**
 * The messages of the problems with `spec` by itself: no repositories or stages, a stage without
 * `done`, a handoff without a hub or with an unknown placeholder, the hub in the repository list,
 * or an entry that looks like a URL but isn't one orbit can clone.
 */
export function findSpecProblems(spec: ReadSpec): string[] {
  return [
    ...findShapeProblems(spec),
    ...spec.stages.flatMap((stage) => findStageProblems(stage, spec.hub)),
    ...findEntryProblems(spec),
  ];
}

/** The error saying a batch file that's TOML is refused for `problems`. */
export function refuse(...problems: string[]): BatchFileError {
  return { kind: "invalid", problems };
}

/** The table the TOML `text` holds, or the error saying it isn't TOML, as tomllib words it. */
function parseToml(text: string): ReadToml {
  try {
    return { kind: "table", table: parse(text) };
  } catch (error) {
    if (!(error instanceof TomlError)) {
      throw error;
    }
    const [first = ""] = error.message.split("\n");
    const reason = `${first.replace(TOML_PREFIX, "")} (at line ${error.line}, column ${error.column})`;
    return { kind: "not_toml", problems: [`The batch file isn't TOML: ${reason}`] };
  }
}

/** Whether `value` is a TOML table, rather than an array, a date or a plain value. */
function isTable(value: unknown): value is Table {
  return (
    typeof value === "object" && value !== null && !Array.isArray(value) && !(value instanceof Date)
  );
}

/**
 * `problem` as pydantic words it: where it is, then its message. Every problem is under a key, as
 * TOML's document is always a table.
 */
function describeProblem(problem: Problem): string {
  return `${problem.where.join(".")}: ${problem.message}`;
}

/** The batch the table `data` gives, with the entries `repos` in place of its own `repos`. */
function checkSpec(data: Table, repos: readonly string[]): Checked<ReadSpec> {
  const name = checkField(data, {
    key: "name",
    rule: takeText,
    fallback: "",
    presence: "required",
  });
  const parallel = checkField(data, {
    key: "parallel",
    rule: takeParallel,
    fallback: DEFAULT_PARALLEL,
    presence: "optional",
  });
  const hub = checkField<string | null>(data, {
    key: "hub",
    rule: takeString,
    fallback: null,
    presence: "optional",
  });
  const stages = checkField(data, {
    key: "stages",
    rule: takeStages,
    fallback: [],
    presence: "optional",
  });
  return {
    value: {
      name: name.value,
      repos: [...repos],
      parallel: parallel.value,
      hub: hub.value,
      stages: stages.value,
    },
    problems: [
      ...name.problems,
      ...parallel.problems,
      ...hub.problems,
      ...stages.problems,
      ...findExtras(data, SPEC_KEYS),
    ],
  };
}

/** The stage the table `data` gives. */
function checkStage(data: Table): Checked<Required<StageSpec>> {
  const title = checkField(data, {
    key: "title",
    rule: takeText,
    fallback: "",
    presence: "required",
  });
  const goal = checkField(data, {
    key: "goal",
    rule: takeText,
    fallback: "",
    presence: "required",
  });
  const done = checkField(data, {
    key: "done",
    rule: takeString,
    fallback: "",
    presence: "optional",
  });
  const handoff = checkField<string | null>(data, {
    key: "handoff",
    rule: takeString,
    fallback: null,
    presence: "optional",
  });
  return {
    value: { title: title.value, goal: goal.value, done: done.value, handoff: handoff.value },
    problems: [
      ...title.problems,
      ...goal.problems,
      ...done.problems,
      ...handoff.problems,
      ...findExtras(data, STAGE_KEYS),
    ],
  };
}

/** The value `field` takes in `data`, its fallback while it's absent or refused, with its problems. */
function checkField<T>(data: Table, field: Field<T>): Checked<T> {
  if (!Object.hasOwn(data, field.key)) {
    const missing =
      field.presence === "required" ? [{ where: [field.key], message: "Field required" }] : [];
    return { value: field.fallback, problems: missing };
  }
  const taken = field.rule(data[field.key]);
  if (taken.kind === "taken") {
    return { value: taken.value, problems: [] };
  }
  return { value: field.fallback, problems: placeProblems(taken.problems, field.key) };
}

/** `problems`, each placed under `where`. */
function placeProblems(problems: readonly Problem[], where: string | number): Problem[] {
  return problems.map((problem) => ({ ...problem, where: [where, ...problem.where] }));
}

/** The problems with the keys of `data` that aren't among `known`, in its order. */
function findExtras(data: Table, known: readonly string[]): Problem[] {
  return Object.keys(data)
    .filter((key) => !known.includes(key))
    .map((key) => ({ where: [key], message: "Extra inputs are not permitted" }));
}

/** `value`, taken. */
function take<T>(value: T): Taken<T> {
  return { kind: "taken", value };
}

/** The refusal of a value for `message`, where the value is. */
function refuseValue<T>(message: string): Taken<T> {
  return { kind: "refused", problems: [{ where: [], message }] };
}

/** `value` if it's a string. */
function takeString(value: unknown): Taken<string> {
  return typeof value === "string" ? take(value) : refuseValue("Input should be a valid string");
}

/** `value` if it's a string of at least one character. */
function takeText(value: unknown): Taken<string> {
  const text = takeString(value);
  if (text.kind === "taken" && text.value === "") {
    return refuseValue("String should have at least 1 character");
  }
  return text;
}

/** `value` as an integer of at least 1. */
function takeParallel(value: unknown): Taken<number> {
  const integer = takeInteger(value);
  if (integer.kind === "taken" && integer.value < 1) {
    return refuseValue("Input should be greater than or equal to 1");
  }
  return integer;
}

/** `value` as an integer, as pydantic's lax mode takes one from a bool, a number or a string. */
function takeInteger(value: unknown): Taken<number> {
  if (typeof value === "boolean") {
    return take(Number(value));
  }
  if (typeof value === "string") {
    return takeIntegerText(value);
  }
  return typeof value === "number"
    ? takeIntegerNumber(value)
    : refuseValue("Input should be a valid integer");
}

/** The number `value` as an integer, if it's a finite whole one. */
function takeIntegerNumber(value: number): Taken<number> {
  if (!Number.isFinite(value)) {
    return refuseValue("Input should be a finite number");
  }
  return Number.isInteger(value)
    ? take(value)
    : refuseValue("Input should be a valid integer, got a number with a fractional part");
}

/** The integer the string `text` says, such as `3` or ` 3 `. */
function takeIntegerText(text: string): Taken<number> {
  return /^\s*[+-]?\d+(?:\.0*)?\s*$/.test(text)
    ? take(Math.trunc(Number(text)))
    : refuseValue("Input should be a valid integer, unable to parse string as an integer");
}

/** `value` as the stages it lists, each a table. */
function takeStages(value: unknown): Taken<Required<StageSpec>[]> {
  if (!Array.isArray(value)) {
    return refuseValue("Input should be a valid tuple");
  }
  const stages = value.map((each, index) => checkStageAt(each, index));
  const problems = stages.flatMap((stage) => stage.problems);
  return problems.length > 0
    ? { kind: "refused", problems }
    : take(stages.map((stage) => stage.value));
}

/** The stage `value` gives, at `index` among the stages. */
function checkStageAt(value: unknown, index: number): Checked<Required<StageSpec>> {
  if (!isTable(value)) {
    const message = "Input should be a valid dictionary or instance of StageSpec";
    return { value: NO_STAGE, problems: [{ where: [index], message }] };
  }
  const stage = checkStage(value);
  return { value: stage.value, problems: placeProblems(stage.problems, index) };
}

/** The errors for a `spec` with no repositories or no stages. */
function findShapeProblems(spec: ReadSpec): string[] {
  const emptyList = "The repository list is empty; add a path or URL per line.";
  const noStages = "The batch has no stages; add at least one [[stages]] table.";
  return [
    ...(spec.repos.length === 0 ? [emptyList] : []),
    ...(spec.stages.length === 0 ? [noStages] : []),
  ];
}

/** The errors for `stage` in a batch whose hub is `hub`. */
function findStageProblems(stage: Required<StageSpec>, hub: string | null): string[] {
  const noDone = `Stage ${stage.title} has no done; say when its goal is met.`;
  return [
    ...(stage.done.trim() === "" ? [noDone] : []),
    ...(stage.handoff === null ? [] : findHandoffProblems(stage, stage.handoff, hub)),
  ];
}

/** The errors for `stage`'s `handoff`, in a batch whose hub is `hub`. */
function findHandoffProblems(
  stage: Required<StageSpec>,
  handoff: string,
  hub: string | null,
): string[] {
  const noHub = `Stage ${stage.title} has a handoff, but the batch has no hub to hand it to.`;
  return [...(hub === null ? [noHub] : []), ...findPlaceholderProblems(stage.title, handoff)];
}

/** The errors for placeholders in the handoff `handoff` of the stage `title` but those it may use. */
function findPlaceholderProblems(title: string, handoff: string): string[] {
  const fields = listPlaceholders(handoff, 0);
  if (fields === null) {
    return [
      `Stage ${title}'s handoff has a brace that doesn't pair; write {{ or }} for a brace itself.`,
    ];
  }
  const unknown = [
    ...new Set(fields.filter((field) => field !== "" && !HANDOFF_PLACEHOLDERS.has(field))),
  ];
  return unknown.map(
    (field) => `Stage ${title}'s handoff uses {${field}}; it may use {repo}, {path} and {summary}.`,
  );
}

/**
 * The names of the `{…}` placeholders in `text` from `from` on, in order, as Python's
 * `string.Formatter().parse` finds them: `{{` and `}}` are braces themselves, and a name ends at
 * `!` or `:`; none for a brace that doesn't pair.
 */
function listPlaceholders(text: string, from: number): string[] | null {
  const found = /[{}]/.exec(text.slice(from));
  if (found === null) {
    return [];
  }
  const at = from + found.index;
  if (text[at + 1] === found[0]) {
    return listPlaceholders(text, at + 2);
  }
  const end = found[0] === "{" ? findFieldEnd(text, at + 1) : -1;
  const rest = end === -1 ? null : listPlaceholders(text, end + 1);
  return rest === null ? null : [nameField(text.slice(at + 1, end)), ...rest];
}

/** Where the placeholder starting at `from` in `text` closes, braces nesting in it; -1 if it doesn't. */
function findFieldEnd(text: string, from: number): number {
  const depths = [...text.slice(from)].reduce<{ readonly depth: number; readonly end: number }>(
    (scan, character, index) => stepField(scan, character, from + index),
    { depth: 1, end: -1 },
  );
  return depths.end;
}

/** The scan for a placeholder's end once `character`, at `index`, follows. */
function stepField(
  scan: { readonly depth: number; readonly end: number },
  character: string,
  index: number,
): { readonly depth: number; readonly end: number } {
  if (scan.end !== -1 || (character !== "{" && character !== "}")) {
    return scan;
  }
  const depth = character === "{" ? scan.depth + 1 : scan.depth - 1;
  return { depth, end: depth === 0 ? index : -1 };
}

/** The name of the placeholder `field`: up to its conversion or format spec. */
function nameField(field: string): string {
  return field.replace(/[!:][\s\S]*$/, "");
}

/** The errors for the hub in `spec`'s repository list, and for entries that look like URLs orbit can't clone. */
function findEntryProblems(spec: ReadSpec): string[] {
  const inList = spec.repos
    .filter((entry) => isHub(entry, spec.hub))
    .map((entry) => `The hub ${entry} is in the repository list.`);
  const badUrls = spec.repos
    .filter((entry) => classifyEntry(entry) === "other_scheme")
    .map(
      (entry) =>
        `${entry} isn't a URL orbit can clone; use https://, ssh://, file:// or user@host:path.`,
    );
  return [...inList, ...badUrls];
}

/** Whether `entry` and `hub` are the same absolute path. */
function isHub(entry: string, hub: string | null): boolean {
  return (
    hub !== null &&
    entry.startsWith("/") &&
    hub.startsWith("/") &&
    simplifyPath(entry) === simplifyPath(hub)
  );
}
