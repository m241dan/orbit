import type { BatchUpdate, StartBatch } from "../protocol";
import {
  type BatchFileError,
  classifyEntry,
  parseBatchFile,
  parseReposPath,
  type ReadSpec,
  refuse,
} from "./batchFile";
import { countNoun } from "./wording";

export const START_BATCH_LABEL = "Start a batch from a file…";
export const START_BATCH_TITLE = "Start a batch";
export const CHOOSE_FILES_LABEL = "Batch file and repository list";
export const START_LABEL = "Start";
export const BACK_LABEL = "Back";
export const START_BATCH_HINT = "enter start · esc back";
export const CHOOSE_NOTE =
  "Choose the batch file and the repository list it names, together, or drop them here.";

export interface ChosenFile {
  readonly name: string;
  readonly text: string;
}

export type ChosenBatch =
  | { readonly kind: "nothing" }
  | { readonly kind: "missing"; readonly name: string }
  | { readonly kind: "refused"; readonly error: BatchFileError }
  | { readonly kind: "ready"; readonly spec: ReadSpec };

export function keepChosen(
  held: readonly ChosenFile[],
  chosen: readonly ChosenFile[],
): ChosenFile[] {
  const names = new Set(chosen.map((file) => file.name));
  return [...chosen, ...held.filter((file) => !names.has(file.name))];
}

export function readChosen(chosen: readonly ChosenFile[]): ChosenBatch {
  const batchFile = pickBatchFile(chosen);
  if (batchFile === undefined) {
    return { kind: "nothing" };
  }
  const reposPath = parseReposPath(batchFile.text);
  if (typeof reposPath !== "string") {
    return { kind: "refused", error: reposPath };
  }
  const name = nameFile(reposPath);
  const list = chosen.find((file) => file.name === name);
  return list === undefined ? { kind: "missing", name } : readSpec(batchFile.text, list.text);
}

function pickBatchFile(chosen: readonly ChosenFile[]): ChosenFile | undefined {
  const toml = chosen.find((file) => file.name.endsWith(".toml"));
  if (toml !== undefined) {
    return toml;
  }
  const batchFiles = chosen.filter((file) => typeof parseReposPath(file.text) === "string");
  const named = new Set(batchFiles.map((file) => nameFile(String(parseReposPath(file.text)))));
  return batchFiles.find((file) => !named.has(file.name)) ?? chosen[0];
}

function readSpec(text: string, reposText: string): ChosenBatch {
  const spec = parseBatchFile(text, reposText);
  if ("problems" in spec) {
    return { kind: "refused", error: spec };
  }
  const unanchored = findUnanchored(spec.repos);
  return unanchored.length > 0
    ? { kind: "refused", error: refuse(...unanchored) }
    : { kind: "ready", spec };
}

function nameFile(path: string): string {
  return path.replace(/^.*[/\\]/, "");
}

/** Relative and `~` entries: only the side that knows where the list is could make them absolute. */
export function findUnanchored(entries: readonly string[]): string[] {
  return entries
    .filter((entry) => classifyEntry(entry) === "path" && !entry.startsWith("/"))
    .map((entry) => `${entry}: give an absolute path on the server's host or a URL`);
}

export function wordChosen(batch: ChosenBatch): string {
  switch (batch.kind) {
    case "nothing":
      return CHOOSE_NOTE;
    case "missing":
      return `The batch file names its repository list ${batch.name}; choose it too.`;
    case "refused":
      return wordFileError(batch.error);
    case "ready":
      return wordChecked(batch.spec);
  }
}

export function wordFileError(error: BatchFileError): string {
  return error.problems.map((problem) => `error: ${problem}`).join("\n");
}

export function wordChecked(spec: ReadSpec): string {
  const repos = countNoun(spec.repos.length, "repository", "repositories");
  return `Batch ${spec.name}: ${repos}, ${countNoun(spec.stages.length, "stage")}.`;
}

export function wordUpdated(name: string, update: BatchUpdate): string {
  return (
    `Updated batch ${name}: ${update.added} added, ${update.dropped} dropped, ${update.kept} kept` +
    " though removed (already started)."
  );
}

export function startCommand(spec: ReadSpec): StartBatch {
  return { type: "start_batch", spec };
}
