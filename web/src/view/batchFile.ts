import { parse, TomlError } from "smol-toml";
import type { BatchSpec, StageSpec } from "../protocol";
import { isUrl } from "./workspaces";

const SCHEME = /^[A-Za-z][A-Za-z0-9+.-]*:\/\//;
const TOML_PREFIX = "Invalid TOML document: ";

export type EntryKind = "clone_url" | "other_scheme" | "path";

export interface BatchFileError {
  readonly kind: "not_toml" | "invalid";
  readonly problems: readonly string[];
}

type Table = Readonly<Record<string, unknown>>;

export type BatchTable = Table & { readonly repos: string[] };

export type ReadBatch = { readonly kind: "read"; readonly table: BatchTable } | BatchFileError;

type ReadToml = { readonly kind: "table"; readonly table: Table } | BatchFileError;

const SPEC_FIELDS = {
  name: true,
  repos: true,
  parallel: true,
  hub: true,
  stages: true,
} satisfies Record<keyof BatchSpec, true>;
const STAGE_FIELDS = {
  title: true,
  goal: true,
  done: true,
  handoff: true,
} satisfies Record<keyof StageSpec, true>;

const SPEC_KEYS: readonly string[] = Object.keys(SPEC_FIELDS);
const STAGE_KEYS: readonly string[] = Object.keys(STAGE_FIELDS);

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

/** Refuses only what the server can't: it drops the keys a batch file doesn't have unread. */
export function parseBatchFile(text: string, reposText: string): ReadBatch {
  const read = parseToml(text);
  if (read.kind !== "table") {
    return read;
  }
  const extras = findExtras(read.table);
  if (extras.length > 0) {
    return refuse(...extras);
  }
  return { kind: "read", table: { ...read.table, repos: parseRepositoryEntries(reposText) } };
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

function findExtras(table: Table): string[] {
  const stages = Array.isArray(table.stages) ? table.stages : [];
  return [
    ...findExtraKeys(table, SPEC_KEYS, []),
    ...stages.flatMap((stage: unknown, index) =>
      isTable(stage) ? findExtraKeys(stage, STAGE_KEYS, ["stages", index]) : [],
    ),
  ];
}

function findExtraKeys(
  table: Table,
  known: readonly string[],
  where: readonly (string | number)[],
): string[] {
  return Object.keys(table)
    .filter((key) => !known.includes(key))
    .map((key) => `${[...where, key].join(".")}: Extra inputs are not permitted`);
}
