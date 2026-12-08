/**
 * What the nav's lists show beyond the pickers' wording: a workspace's initials and the hue of its
 * avatar, and a batch's count of repositories done and the parts of its progress bar.
 */

import type { BatchSummary, RepoProgress } from "../protocol";

/** How many role hues the avatars take theirs from, `--role-1` to `--role-6`. */
export const HUES = 6;

/** What a part of a batch's progress bar shows: its repositories done, running, held or failed. */
export type BatchTone = "ok" | "running" | "warn" | "error";

/** A part of a batch's progress bar: its `tone`, and the `share` of the batch's repositories, in percent. */
export interface BatchPart {
  readonly tone: BatchTone;
  readonly share: number;
}

/** The tone each repository state shows in, in the bar's order; queued ones show as the track. */
const TONES: readonly (readonly [BatchTone, readonly RepoProgress["state"][]])[] = [
  ["ok", ["done"]],
  ["running", ["running", "cloning"]],
  ["warn", ["waiting", "stuck"]],
  ["error", ["failed"]],
];

/**
 * The initials of the workspace `label`: the first letters of its first two words, or the first
 * two letters of a lone word, in capitals, such as `BW` for `billing-worker`.
 */
export function findInitials(label: string): string {
  const words = label.split(/[^\p{L}\p{N}]+/u).filter(Boolean);
  const initials = words.length > 1 ? words.slice(0, 2).map((word) => word[0]) : [words[0] ?? ""];
  return initials.join("").slice(0, 2).toUpperCase();
}

/** The role hue, from 1 to `HUES`, of the avatar of the workspace `label`, the same each time. */
export function findHue(label: string): number {
  const sum = [...label].reduce((total, char) => (total * 31 + char.charCodeAt(0)) % 997, 0);
  return (sum % HUES) + 1;
}

/** How many of `batch`'s repositories are done of how many it has, such as `3/10`. */
export function countBatch(batch: BatchSummary): string {
  const done = batch.repos.filter((progress) => progress.state === "done").length;
  return `${done}/${batch.repos.length}`;
}

/** The parts of `batch`'s progress bar, by tone, leaving out the tones none of its repositories show. */
export function listBatchParts(batch: BatchSummary): BatchPart[] {
  const total = batch.repos.length;
  return TONES.map(([tone, states]) => ({
    tone,
    count: batch.repos.filter((progress) => states.includes(progress.state)).length,
  }))
    .filter(({ count }) => count > 0)
    .map(({ tone, count }) => ({ tone, share: (count / total) * 100 }));
}
