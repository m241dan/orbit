/** The rules ending turns and agents' runs: their times and tokens, and what an exit draws. */

import type { AgentExited, TurnFinished, Usage } from "../protocol";
import { durationText, exitRule, resetEntry, turnRuleEntry, usageText } from "./rules";
import type { EntryKind, Shown } from "./transcript";

function ended(reason: TurnFinished["reason"], usage: Usage | null = null): TurnFinished {
  return { type: "turn_finished", turn_id: "t", agent_id: "agent-3", reason, usage };
}

function exited(reason: AgentExited["reason"]): AgentExited {
  return { type: "agent_exited", agent_id: "agent-3", reason };
}

/** A rule of `kind` reading `words`, then its `tokens` apart, if any. */
function showRuled(words: string, kind: EntryKind = "rule", tokens: string | null = null): Shown {
  const text = tokens === null ? words : `${words} · ${tokens}`;
  return { text, kind, parts: { part: "rule", words, tokens } };
}

test.each([
  [0, "0s"],
  [42.9, "42s"],
  [59.9, "59s"],
  [60, "1m00s"],
  [72, "1m12s"],
  [3599, "59m59s"],
  [3600, "1h00m"],
  [3780, "1h03m"],
])("%s seconds read as %j", (seconds, text) => {
  expect(durationText(seconds)).toBe(text);
});

test("a turn's tokens read what it read, cache included, and wrote", () => {
  const usage = {
    input_tokens: 500,
    cache_creation_input_tokens: 500,
    cache_read_input_tokens: 1500,
  };

  expect(usageText(usage)).toBe("↑2.5k ↓0");
});

test.each([
  ["completed", "done", "rule"],
  ["cancelled", "stopped", "rule"],
  ["max_steps", "out of steps", "rule"],
  ["error", "error", "error_rule"],
] as const)("a turn ending %s reads %j as a %s", (reason, label, kind) => {
  expect(turnRuleEntry(ended(reason), null, null)).toEqual(showRuled(label, kind));
});

test("a turn's rule is headed by its speaker, and shows the time elapsed without usage", () => {
  expect(turnRuleEntry(ended("completed"), 250, "agent-3")).toEqual(
    showRuled("agent-3 done · 4m10s"),
  );
  expect(turnRuleEntry(ended("cancelled"), 42.7, null)).toEqual(showRuled("stopped · 42s"));
});

test("a turn's rule with usage shows the usage's time and its tokens", () => {
  const usage = {
    input_tokens: 200_000,
    cache_creation_input_tokens: 1_000_000,
    cache_read_input_tokens: 50_000,
    output_tokens: 8_400,
    duration_ms: 72_500,
  };

  expect(turnRuleEntry(ended("completed", usage), 5, null)).toEqual(
    showRuled("done · 1m12s", "rule", "↑1.2M ↓8.4k"),
  );
  expect(turnRuleEntry(ended("max_steps", {}), null, null)).toEqual(
    showRuled("out of steps · 0s", "rule", "↑0 ↓0"),
  );
});

test.each([
  ["finished", "agent-3 done · 42s", "rule"],
  ["killed", "agent-3 stopped · 42s", "rule"],
  ["crashed", "agent-3 crashed · 42s", "error_rule"],
] as const)("an agent %s without a turn's rule adds its own, %j", (reason, text, kind) => {
  expect(exitRule(exited(reason), null, 42.5, "agent-3")).toEqual({
    shown: showRuled(text, kind),
    replaces: false,
  });
});

test("an agent's own exit rule shows no time when it's unknown", () => {
  expect(exitRule(exited("crashed"), null, null, null)).toEqual({
    shown: showRuled("crashed", "error_rule"),
    replaces: false,
  });
});

test("an agent finishing after its turn's rule, or killed after one not done, adds nothing", () => {
  expect(exitRule(exited("finished"), { turn: ended("completed"), elapsed: 5 }, 9, null)).toBe(
    null,
  );
  for (const reason of ["cancelled", "max_steps", "error"] as const) {
    expect(exitRule(exited("killed"), { turn: ended(reason), elapsed: 5 }, 9, null)).toBe(null);
  }
});

test("an agent killed after a done rule turns it stopped, keeping its cost", () => {
  const usage = { input_tokens: 210_000, output_tokens: 12_000, duration_ms: 250_000 };
  const drawn = { turn: ended("completed", usage), elapsed: 5 };

  expect(exitRule(exited("killed"), drawn, 9, "agent-3")).toEqual({
    shown: showRuled("agent-3 stopped · 4m10s", "rule", "↑210k ↓12k"),
    replaces: true,
  });
});

test("an agent crashing after a done rule turns it a crashed error rule", () => {
  const drawn = { turn: ended("completed"), elapsed: 42 };

  expect(exitRule(exited("crashed"), drawn, 9, null)).toEqual({
    shown: showRuled("crashed · 42s", "error_rule"),
    replaces: true,
  });
});

test("a reset reads as a muted rule naming the role, with no tokens", () => {
  expect(resetEntry("architect")).toEqual(showRuled("architect reset"));
});

test("a rule's text is its words, then its tokens, as copying it gives", () => {
  const usage = { input_tokens: 1_000, output_tokens: 2_000, duration_ms: 5_000 };

  expect(turnRuleEntry(ended("completed", usage), null, "agent-3").text).toBe(
    "agent-3 done · 5s · ↑1k ↓2k",
  );
});
