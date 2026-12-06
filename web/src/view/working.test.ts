/** The working row's state and lines: who runs, which calls, and how each line reads. */

import type { EventEnvelope, Snapshot } from "../protocol";
import {
  elapsedClock,
  type Working,
  type WorkingAgent,
  workingAfter,
  workingLabel,
  workingLine,
  workingLineCount,
  workingOf,
  workingRow,
} from "./working";

type Payload = EventEnvelope["payload"];

const ROLES = { "agent-1": "planner", "agent-2": "coder", "agent-3": "coder" };

/** Who runs once each of `events` came, at its time in seconds. */
function tracked(...events: (readonly [object, number])[]): Working {
  return events.reduce<Working>(
    (working, [payload, seconds]) => workingAfter(working, payload as Payload, seconds * 1000),
    [],
  );
}

const turn = (agent: string | null) => ({ type: "turn_started", turn_id: "t", agent_id: agent });
const finished = (agent: string | null) => ({
  type: "turn_finished",
  turn_id: "t",
  agent_id: agent,
  reason: "completed",
});
const bash = (agent: string | null, call: string) => ({
  type: "tool_call_started",
  turn_id: "t",
  agent_id: agent,
  call_id: call,
  name: "Bash",
  arguments: { command: "uv run pytest" },
});
const done = (agent: string | null, call: string) => ({
  type: "tool_call_finished",
  turn_id: "t",
  agent_id: agent,
  call_id: call,
  output: "",
});

/** A snapshot with coders `agents` running, and its `planner` live, mid-turn if `planning`. */
function snapshot(agents: string[], planner: string | null = null, planning = false): Snapshot {
  const coders = agents.map((agent) => ({ agent_id: agent, role: "coder", task_id: "1" }));
  const planners = planner === null ? [] : [{ agent_id: planner, role: "planner", task_id: "" }];
  return {
    type: "snapshot",
    busy: { planner: planning },
    agents: [...planners, ...coders],
  } as unknown as Snapshot;
}

/** The text of `running`'s line at `seconds`, after the spinner. */
function lineText(running: WorkingAgent, label: string, seconds: number): string {
  const { head, call, tail } = workingLine(running, label, seconds * 1000);
  return `◜ ${head}${call}${tail}`;
}

test("nobody runs before a turn starts", () => {
  expect(tracked()).toEqual([]);
  expect(workingRow([], ROLES, 0)).toEqual({ lines: [], more: null });
});

test("a started turn runs until it finishes, or its agent exits", () => {
  expect(tracked([turn("agent-1"), 5])).toEqual([{ agent: "agent-1", since: 5000, calls: [] }]);
  expect(tracked([turn("agent-1"), 5], [finished("agent-1"), 9])).toEqual([]);
  const exited = { type: "agent_exited", agent_id: "agent-2", reason: "finished" };
  expect(tracked([turn("agent-2"), 0], [bash("agent-2", "c1"), 1], [exited, 2])).toEqual([]);
});

test("tool calls are kept until they finish", () => {
  const working = tracked(
    [turn("agent-2"), 0],
    [bash("agent-2", "c1"), 1],
    [bash("agent-2", "c2"), 2],
  );

  expect(working[0]?.calls).toEqual([
    { callId: "c1", summary: "Bash uv run pytest", since: 1000 },
    { callId: "c2", summary: "Bash uv run pytest", since: 2000 },
  ]);
  expect(workingAfter(working, done("agent-2", "c1") as Payload, 3000)[0]?.calls).toEqual([
    { callId: "c2", summary: "Bash uv run pytest", since: 2000 },
  ]);
});

test("calls by an agent not running are ignored, and a turn's end drops its calls", () => {
  expect(tracked([turn("agent-2"), 0], [bash("agent-3", "c1"), 1])).toEqual([
    { agent: "agent-2", since: 0, calls: [] },
  ]);
  const ended = tracked([turn("agent-2"), 0], [bash("agent-2", "c1"), 1], [finished("agent-2"), 2]);
  expect(workingAfter(ended, turn("agent-2") as Payload, 3000)).toEqual([
    { agent: "agent-2", since: 3000, calls: [] },
  ]);
});

test("a restarted turn moves to the end, and other events leave the row alone", () => {
  const working = tracked([turn("agent-2"), 0], [turn("agent-3"), 1], [turn("agent-2"), 2]);

  expect(working.map((running) => running.agent)).toEqual(["agent-3", "agent-2"]);
  expect(workingAfter(working, { type: "notice", message: "hi" } as Payload, 3000)).toBe(working);
});

test("the planner is named planner", () => {
  expect(workingLabel(null, ROLES)).toBe("planner");
  expect(workingLabel("agent-1", ROLES)).toBe("planner");
  expect(workingLabel("agent-2", ROLES)).toBe("agent-2");
});

test("clocks read minutes and seconds, then hours", () => {
  expect([0, 12.9, 220, 3600, 3725].map((seconds) => elapsedClock(seconds * 1000))).toEqual([
    "0:00",
    "0:12",
    "3:40",
    "1:00:00",
    "1:02:05",
  ]);
});

test("a line without calls shows the turn's time", () => {
  expect(lineText({ agent: "agent-3", since: 2000, calls: [] }, "agent-3", 222)).toBe(
    "◜ agent-3 · 3:40",
  );
});

test("a line shows the latest call and its time, counting the others running", () => {
  const one = [{ callId: "c1", summary: "Bash uv run pytest", since: 210_000 }];
  const three = [
    { callId: "c1", summary: "Bash ls", since: 0 },
    { callId: "c2", summary: "Bash pwd", since: 0 },
    { callId: "c3", summary: "Read src/x.py", since: 212_000 },
  ];

  expect(lineText({ agent: "agent-3", since: 2000, calls: one }, "agent-3", 222)).toBe(
    "◜ agent-3 · Bash uv run pytest 0:12 · 3:40",
  );
  expect(lineText({ agent: "agent-3", since: 2000, calls: three }, "agent-3", 222)).toBe(
    "◜ agent-3 · Read src/x.py (+2 running) 0:10 · 3:40",
  );
});

test("the row follows turns' starts, stopping at three then summing up the rest", () => {
  const working = tracked(...[4, 5, 6, 7].map((n) => [turn(`agent-${n}`), n] as const));
  const row = workingRow(working, {}, 12_000);

  expect(row.lines.map((line) => `${line.head}${line.tail}`)).toEqual([
    "agent-4 · 0:08",
    "agent-5 · 0:07",
    "agent-6 · 0:06",
  ]);
  expect(row.more).toBe("+1 more");
});

test("the row's line count follows who runs, not their calls, with a line for the rest", () => {
  const counts = [0, 1, 3, 4, 5].map((agents) =>
    workingLineCount(
      tracked(...Array.from({ length: agents }, (_, n) => [turn(`a${n}`), 0] as const)),
    ),
  );
  const calling = tracked(
    [turn("agent-2"), 0],
    [bash("agent-2", "c1"), 1],
    [bash("agent-2", "c2"), 2],
  );

  expect(counts).toEqual([0, 1, 3, 4, 4]);
  expect(workingLineCount(calling)).toBe(1);
});

test("the row shows every running agent, the planner among them", () => {
  const working = tracked([turn("agent-1"), 0], [turn("agent-2"), 0], [turn(null), 0]);

  expect(workingRow(working, ROLES, 0).lines.map((line) => line.head)).toEqual([
    "planner · ",
    "agent-2 · ",
    "planner · ",
  ]);
});

test("a snapshot runs only its agents mid-turn, timed from the snapshot", () => {
  expect(workingOf(snapshot([]), 3000)).toEqual([]);
  expect(workingOf(snapshot(["agent-2"]), 7000)).toEqual([
    { agent: "agent-2", since: 7000, calls: [] },
  ]);
  expect(workingOf(snapshot(["agent-2"], "agent-1"), 7000).map((each) => each.agent)).toEqual([
    "agent-2",
  ]);
  expect(workingOf(snapshot(["agent-2"], "agent-1", true), 7000).map((each) => each.agent)).toEqual(
    ["agent-1", "agent-2"],
  );
  expect(workingOf({ type: "snapshot" } as unknown as Snapshot, 0)).toEqual([]);
});
