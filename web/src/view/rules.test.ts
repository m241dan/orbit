/** The rules ending turns: their times and tokens. */

import type { TurnFinished } from "../protocol";
import { durationText, turnRuleEntry, usageText } from "./rules";

test("a turn's time reads in seconds, then minutes, then hours", () => {
  expect([durationText(42.9), durationText(72), durationText(3780)]).toEqual([
    "42s",
    "1m12s",
    "1h03m",
  ]);
});

test("a turn's tokens read what it read, cache included, and wrote", () => {
  const usage = {
    input_tokens: 500,
    cache_creation_input_tokens: 500,
    cache_read_input_tokens: 1500,
  };

  expect(usageText(usage)).toBe("↑2.5k ↓0");
});

test("a turn whose usage has no time reads as taking none", () => {
  const event: TurnFinished = {
    type: "turn_finished",
    turn_id: "t1",
    reason: "max_steps",
    usage: {},
  };

  expect(turnRuleEntry(event, null)).toEqual(["out of steps · 0s · ↑0 ↓0", "rule"]);
});
