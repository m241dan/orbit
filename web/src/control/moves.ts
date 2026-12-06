/** The keys moving up and down a list or a pane, which each of them binds alike. */

import type { Binding } from "./bindings";

/** Which keys move: `j`/`k` alone, or the arrows `down`/`up` beside them. */
export type MoveKeys = "letters" | "lettersAndArrows";

/**
 * The keys moving through `step`, a step down for 1 and up for -1: `j` and `down` down, `k` and
 * `up` up, or only `j` and `k` for `keys` of `"letters"`.
 */
export function bindMoves(
  step: (by: 1 | -1) => void,
  keys: MoveKeys = "lettersAndArrows",
): Binding[] {
  const down = () => step(1);
  const up = () => step(-1);
  if (keys === "letters") {
    return [
      { key: "j", run: down },
      { key: "k", run: up },
    ];
  }
  return [
    { key: "j", run: down },
    { key: "down", run: down },
    { key: "k", run: up },
    { key: "up", run: up },
  ];
}
