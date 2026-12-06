/** The conversation's turns: final answers, rule timings, and what an agent's exit draws. */

import type { AgentExited, TurnFinished } from "../protocol";
import {
  agentExited,
  agentStarted,
  NO_TURNS,
  type Turns,
  turnFinished,
  turnKey,
  turnOutput,
  turnStarted,
} from "./turns";

function ended(agent: string | null, turn = "t"): TurnFinished {
  return { type: "turn_finished", turn_id: turn, agent_id: agent, reason: "completed" };
}

const exited: AgentExited = { type: "agent_exited", agent_id: "a", reason: "killed" };

test("a turn ending on a message after a tool call has it as its final answer", () => {
  const started = turnStarted(NO_TURNS, "a", "t", 1000);
  const turns = (["message", "tool", "message"] as const).reduce<Turns>(
    (shown, step) => turnOutput(shown, "a", "t", step),
    started,
  );

  expect(turnFinished(turns, ended("a"), 4000)[1]).toEqual({ answer: [1], elapsed: 3 });
});

test("a turn not seen starting has no elapsed time", () => {
  expect(turnFinished(NO_TURNS, ended("a"), 4000)[1]).toEqual({ answer: [], elapsed: null });
});

test("a finished turn is forgotten, and its rule drawn for its agent", () => {
  const turns = turnOutput(turnStarted(NO_TURNS, "a", "t", 1000), "a", "t", "message");

  expect(turnFinished(turns, ended("a"), 3000)[0]).toEqual({
    steps: {},
    started: {},
    agentSince: { a: 1000 },
    drawn: { a: { turn: ended("a"), elapsed: 2 } },
  });
});

test("the planner's finished turn draws no rule to replace", () => {
  const turns = turnStarted(NO_TURNS, null, "t", 1000);

  expect(turnFinished(turns, ended(null), 3000)).toEqual([NO_TURNS, { answer: [], elapsed: 2 }]);
});

test("an agent starting a turn clears its drawn rule", () => {
  const [finished] = turnFinished(turnStarted(NO_TURNS, "a", "t", 1000), ended("a"), 2000);
  const turns = turnStarted(finished, "a", "u", 5000);

  expect(turns.drawn).toEqual({});
  expect(turns.agentSince).toEqual({ a: 5000 });
});

test("an exit after a turn ended replaces that turn's rule, and leaves nothing of its agent", () => {
  const [turns] = turnFinished(turnStarted(NO_TURNS, "a", "t", 1000), ended("a"), 3000);

  expect(agentExited(turns, exited, 10_000)).toEqual([
    NO_TURNS,
    { answers: [], drawn: { turn: ended("a"), elapsed: 2 }, elapsed: 9 },
  ]);
});

test("an exit with no drawn rule is timed from the agent's start, or not at all", () => {
  const turns = agentStarted(NO_TURNS, "a", 2000);

  expect(agentExited(turns, exited, 7000)[1]).toEqual({ answers: [], drawn: null, elapsed: 5 });
  expect(agentExited(NO_TURNS, exited, 7000)[1].elapsed).toBeNull();
});

test("an exit mid-turn gives the final answers of only its agent's open turns", () => {
  const outputs = [
    ["a", "t", "message"],
    ["b", "t", "message"],
    ["a", "u", "message"],
    ["a", "u", "tool"],
  ] as const;
  const turns = outputs.reduce<Turns>(
    (shown, [agent, turn, step]) => turnOutput(shown, agent, turn, step),
    turnStarted(NO_TURNS, "b", "t", 2000),
  );
  const [after, exit] = agentExited(turns, exited, 7000);

  expect(exit.answers).toEqual([
    ["t", [0]],
    ["u", []],
  ]);
  expect(after).toEqual({
    steps: { [turnKey("b", "t")]: ["message"] },
    started: { [turnKey("b", "t")]: 2000 },
    agentSince: { b: 2000 },
    drawn: {},
  });
});
