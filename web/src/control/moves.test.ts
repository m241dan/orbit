/** The keys moving up and down a list or a pane. */

import { bindMoves } from "./moves";

test("the moves take j and down a step down, and k and up a step up", () => {
  const steps: number[] = [];
  const keys = bindMoves((by) => steps.push(by));
  for (const { run } of keys) {
    run();
  }

  expect(keys.map(({ key }) => key)).toEqual(["j", "down", "k", "up"]);
  expect(steps).toEqual([1, 1, -1, -1]);
});

test("the letters' moves bind only j a step down and k a step up", () => {
  const steps: number[] = [];
  const keys = bindMoves((by) => steps.push(by), "letters");
  for (const { run } of keys) {
    run();
  }

  expect(keys.map(({ key }) => key)).toEqual(["j", "k"]);
  expect(steps).toEqual([1, -1]);
});
