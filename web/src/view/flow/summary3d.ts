/** Live's history in Flow's 3D tabs: one `<n> landed earlier` summary, selected as the landed item. */

import { LANDED_SPOKE } from "./orbital";
import type { Point3 } from "./space3d";
import type { FlowHistory } from "./window";

/**
 * Live's `<n> landed earlier` summary in a 3D tab: the item it is, `id`, `LANDED_SPOKE`, which
 * opens the Landed card, the `count` of tasks folded into it, its marker `at`, and its label,
 * `text`, pinned at `label`.
 */
export interface Summary3d {
  readonly id: string;
  readonly count: number;
  readonly text: string;
  readonly at: Point3;
  readonly label: Point3;
}

/** The summary of `history`, its marker `at` and its label pinned at `label`; none for none. */
export function laySummary(
  history: FlowHistory | null,
  at: Point3,
  label: Point3,
): Summary3d | null {
  if (history === null) {
    return null;
  }
  return { id: LANDED_SPOKE, count: history.tasks.length, text: history.label, at, label };
}
