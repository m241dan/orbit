/**
 * Starting a batch from files chosen in the browser, as the TUI's `Start a batch from a file…`
 * starts one from a path: which chosen file is the batch file and which its repository list, what
 * reading them gives, the entries the browser can't anchor, and the dialog's wording.
 */

import type { BatchUpdate, StartBatch } from "../protocol";
import {
  type BatchFileError,
  classifyEntry,
  parseBatchFile,
  parseReposPath,
  type ReadSpec,
  refuse,
} from "./batchFile";
import { countNoun } from "./workspaces";

/** The workspace picker's row opening the dialog, before `Add a path or URL…`. */
export const START_BATCH_LABEL = "Start a batch from a file…";
/** The dialog's title. */
export const START_BATCH_TITLE = "Start a batch";
/** What the dialog's file chooser is labelled. */
export const CHOOSE_FILES_LABEL = "Batch file and repository list";
/** What the dialog's button starting the batch says. */
export const START_LABEL = "Start";
/** What the dialog's button going back to the workspace picker says. */
export const BACK_LABEL = "Back";
/** The dialog's keys, under what it says. */
export const START_BATCH_HINT = "enter start · esc back";
/** What the dialog says before any file is chosen. */
export const CHOOSE_NOTE =
  "Choose the batch file and the repository list it names, together, or drop them here.";

/** A file chosen in the browser: its name, without a directory, and its text. */
export interface ChosenFile {
  readonly name: string;
  readonly text: string;
}

/**
 * What the files chosen give: nothing yet, a batch file whose list named `name` isn't among them,
 * the `error` refusing them, or the `spec` to start.
 */
export type ChosenBatch =
  | { readonly kind: "nothing" }
  | { readonly kind: "missing"; readonly name: string }
  | { readonly kind: "refused"; readonly error: BatchFileError }
  | { readonly kind: "ready"; readonly spec: ReadSpec };

/** The files `held`, with those `chosen` since in place of any of their names, the newest first. */
export function keepChosen(
  held: readonly ChosenFile[],
  chosen: readonly ChosenFile[],
): ChosenFile[] {
  const names = new Set(chosen.map((file) => file.name));
  return [...chosen, ...held.filter((file) => !names.has(file.name))];
}

/**
 * What the files `chosen` give, read as `parse_batch_file` reads them: the batch file is the one
 * `pickBatchFile` picks, and its list the one named as its `repos` names it, without the
 * directories; a relative or `~` entry is refused, as the browser's files say nothing of where
 * they are on the server's host.
 */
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

/**
 * The batch file among `chosen`: the first whose name ends in `.toml`, else the first naming a
 * repository list that no other chosen file names as its own, so a list is never taken for the
 * batch file whatever order the files came in, else the first.
 */
function pickBatchFile(chosen: readonly ChosenFile[]): ChosenFile | undefined {
  const toml = chosen.find((file) => file.name.endsWith(".toml"));
  if (toml !== undefined) {
    return toml;
  }
  const batchFiles = chosen.filter((file) => typeof parseReposPath(file.text) === "string");
  const named = new Set(batchFiles.map((file) => nameFile(String(parseReposPath(file.text)))));
  return batchFiles.find((file) => !named.has(file.name)) ?? chosen[0];
}

/** What the batch file `text` with the list `reposText` gives: its spec, or the error refusing it. */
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

/** The name of the file at `path`, its last part. */
function nameFile(path: string): string {
  return path.replace(/^.*[/\\]/, "");
}

/**
 * The errors for the `entries` that are relative paths or start with `~`, which only the side
 * that knows where the list is could make absolute.
 */
export function findUnanchored(entries: readonly string[]): string[] {
  return entries
    .filter((entry) => classifyEntry(entry) === "path" && !entry.startsWith("/"))
    .map((entry) => `${entry}: give an absolute path on the server's host or a URL`);
}

/** What the dialog says of `batch`, a line each. */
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

/**
 * Why a batch file was refused, as `error` says, as `orbit batch check` words it: a line per
 * problem, its severity first.
 */
export function wordFileError(error: BatchFileError): string {
  return error.problems.map((problem) => `error: ${problem}`).join("\n");
}

/**
 * The line saying the batch `spec` checked out, as `orbit.headless.batch_status.word_checked`
 * says it: `Batch bug-sweep: 1 repository, 2 stages.`
 */
export function wordChecked(spec: ReadSpec): string {
  const repos = spec.repos.length === 1 ? "1 repository" : `${spec.repos.length} repositories`;
  return `Batch ${spec.name}: ${repos}, ${countNoun(spec.stages.length, "stage")}.`;
}

/**
 * The line saying the batch `name` was updated, as `update` counts, as
 * `orbit.headless.batch_status.word_updated` says it.
 */
export function wordUpdated(name: string, update: BatchUpdate): string {
  return (
    `Updated batch ${name}: ${update.added} added, ${update.dropped} dropped, ${update.kept} kept` +
    " though removed (already started)."
  );
}

/** The `StartBatch` starting `spec`. */
export function startCommand(spec: ReadSpec): StartBatch {
  return { type: "start_batch", spec };
}
