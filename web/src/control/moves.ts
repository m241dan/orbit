import type { Binding } from "./bindings";

export type MoveKeys = "letters" | "lettersAndArrows";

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
