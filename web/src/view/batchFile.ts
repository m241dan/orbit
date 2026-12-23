import { parse, TomlError } from "smol-toml";
import type { BatchSpec, StageSpec } from "../protocol";
import { isUrl, simplifyPath } from "./workspaces";

export const DEFAULT_PARALLEL = 4;
const HANDOFF_PLACEHOLDERS: ReadonlySet<string> = new Set(["repo", "path", "summary"]);
const SCHEME = /^[A-Za-z][A-Za-z0-9+.-]*:\/\//;
const TOML_PREFIX = "Invalid TOML document: ";

export type EntryKind = "clone_url" | "other_scheme" | "path";

export interface BatchFileError {
  readonly kind: "not_toml" | "invalid";
  readonly problems: readonly string[];
}

export type ReadSpec = Required<Omit<BatchSpec, "stages">> & {
  readonly stages: Required<StageSpec>[];
};

type Table = Readonly<Record<string, unknown>>;

type ReadToml = { readonly kind: "table"; readonly table: Table } | BatchFileError;

interface Problem {
  readonly where: readonly (string | number)[];
  readonly message: string;
}

type Taken<T> =
  | { readonly kind: "taken"; readonly value: T }
  | { readonly kind: "refused"; readonly problems: readonly Problem[] };

interface Field<T> {
  readonly key: string;
  readonly rule: (value: unknown) => Taken<T>;
  readonly fallback: T;
  readonly presence: "required" | "optional";
}

interface Checked<T> {
  readonly value: T;
  readonly problems: readonly Problem[];
}

const SPEC_KEYS: readonly string[] = ["name", "repos", "parallel", "hub", "stages"];
const STAGE_KEYS: readonly string[] = ["title", "goal", "done", "handoff"];
const NO_STAGE: Required<StageSpec> = { title: "", goal: "", done: "", handoff: null };

export function parseRepositoryEntries(reposText: string): string[] {
  return reposText
    .split(/\r\n|\r|\n/)
    .map((line) => line.trim())
    .filter((line) => line !== "" && !line.startsWith("#"));
}

export function classifyEntry(entry: string): EntryKind {
  if (isUrl(entry)) {
    return "clone_url";
  }
  return SCHEME.test(entry) ? "other_scheme" : "path";
}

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
 * Mirrors `orbit.protocol.batches`' `parse_batch_file` and `find_spec_problems`, so a file is
 * refused for the reasons, and in the words, `orbit batch` gives; change them together.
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

export function findSpecProblems(spec: ReadSpec): string[] {
  return [
    ...findShapeProblems(spec),
    ...spec.stages.flatMap((stage) => findStageProblems(stage, spec.hub)),
    ...findEntryProblems(spec),
  ];
}

export function refuse(...problems: string[]): BatchFileError {
  return { kind: "invalid", problems };
}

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

function isTable(value: unknown): value is Table {
  return (
    typeof value === "object" && value !== null && !Array.isArray(value) && !(value instanceof Date)
  );
}

function describeProblem(problem: Problem): string {
  return `${problem.where.join(".")}: ${problem.message}`;
}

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

function placeProblems(problems: readonly Problem[], where: string | number): Problem[] {
  return problems.map((problem) => ({ ...problem, where: [where, ...problem.where] }));
}

function findExtras(data: Table, known: readonly string[]): Problem[] {
  return Object.keys(data)
    .filter((key) => !known.includes(key))
    .map((key) => ({ where: [key], message: "Extra inputs are not permitted" }));
}

function take<T>(value: T): Taken<T> {
  return { kind: "taken", value };
}

function refuseValue<T>(message: string): Taken<T> {
  return { kind: "refused", problems: [{ where: [], message }] };
}

function takeString(value: unknown): Taken<string> {
  return typeof value === "string" ? take(value) : refuseValue("Input should be a valid string");
}

function takeText(value: unknown): Taken<string> {
  const text = takeString(value);
  if (text.kind === "taken" && text.value === "") {
    return refuseValue("String should have at least 1 character");
  }
  return text;
}

function takeParallel(value: unknown): Taken<number> {
  const integer = takeInteger(value);
  if (integer.kind === "taken" && integer.value < 1) {
    return refuseValue("Input should be greater than or equal to 1");
  }
  return integer;
}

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

function takeIntegerNumber(value: number): Taken<number> {
  if (!Number.isFinite(value)) {
    return refuseValue("Input should be a finite number");
  }
  return Number.isInteger(value)
    ? take(value)
    : refuseValue("Input should be a valid integer, got a number with a fractional part");
}

function takeIntegerText(text: string): Taken<number> {
  return /^\s*[+-]?\d+(?:\.0*)?\s*$/.test(text)
    ? take(Math.trunc(Number(text)))
    : refuseValue("Input should be a valid integer, unable to parse string as an integer");
}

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

function checkStageAt(value: unknown, index: number): Checked<Required<StageSpec>> {
  if (!isTable(value)) {
    const message = "Input should be a valid dictionary or instance of StageSpec";
    return { value: NO_STAGE, problems: [{ where: [index], message }] };
  }
  const stage = checkStage(value);
  return { value: stage.value, problems: placeProblems(stage.problems, index) };
}

function findShapeProblems(spec: ReadSpec): string[] {
  const emptyList = "The repository list is empty; add a path or URL per line.";
  const noStages = "The batch has no stages; add at least one [[stages]] table.";
  return [
    ...(spec.repos.length === 0 ? [emptyList] : []),
    ...(spec.stages.length === 0 ? [noStages] : []),
  ];
}

function findStageProblems(stage: Required<StageSpec>, hub: string | null): string[] {
  const noDone = `Stage ${stage.title} has no done; say when its goal is met.`;
  return [
    ...(stage.done.trim() === "" ? [noDone] : []),
    ...(stage.handoff === null ? [] : findHandoffProblems(stage, stage.handoff, hub)),
  ];
}

function findHandoffProblems(
  stage: Required<StageSpec>,
  handoff: string,
  hub: string | null,
): string[] {
  const noHub = `Stage ${stage.title} has a handoff, but the batch has no hub to hand it to.`;
  return [...(hub === null ? [noHub] : []), ...findPlaceholderProblems(stage.title, handoff)];
}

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

function findFieldEnd(text: string, from: number): number {
  const depths = [...text.slice(from)].reduce<{ readonly depth: number; readonly end: number }>(
    (scan, character, index) => stepField(scan, character, from + index),
    { depth: 1, end: -1 },
  );
  return depths.end;
}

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

function nameField(field: string): string {
  return field.replace(/[!:][\s\S]*$/, "");
}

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

function isHub(entry: string, hub: string | null): boolean {
  return (
    hub !== null &&
    entry.startsWith("/") &&
    hub.startsWith("/") &&
    simplifyPath(entry) === simplifyPath(hub)
  );
}
