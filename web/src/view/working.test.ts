/** The working row's state and lines: who runs, which calls, and how each line reads. */

import type { AgentRequest, Snapshot, ToolCallStarted } from "../protocol";
import { startToolCall } from "./toolCalls";
import { turnKey } from "./turns";
import {
  elapsedClock,
  listWorking,
  midTurnAgents,
  type StartedCall,
  type WorkingAgent,
  workingLabel,
  workingLine,
  workingLineCount,
  workingRow,
} from "./working";

const ROLES = { "agent-1": "planner", "agent-2": "coder", "agent-3": "coder" };

/** The running turns `turns` start, by turn key: each its agent's, turn and start in seconds. */
function startTurns(
  ...turns: (readonly [agent: string | null, turn: string, seconds: number])[]
): Readonly<Record<string, number>> {
  return Object.fromEntries(
    turns.map(([agent, turn, seconds]) => [turnKey(agent, turn), seconds * 1000]),
  );
}

/** `agent`'s call `call` running Bash, or its request to orbit's `request` tool, since `seconds`. */
function calling(
  agent: string | null,
  call: string,
  seconds: number,
  request: string | null = null,
): StartedCall {
  const event = request
    ? { type: "agent_request", agent_id: agent, request_id: call, tool: request, arguments: {} }
    : {
        type: "tool_call_started",
        agent_id: agent,
        turn_id: "t",
        call_id: call,
        name: "Bash",
        arguments: { command: "uv run pytest" },
      };
  return {
    agent,
    call: startToolCall(event as ToolCallStarted | AgentRequest),
    since: seconds * 1000,
  };
}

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

/** The parts of `running`'s line at `seconds`, after its running icon, joined by `|`. */
function lineText(running: WorkingAgent, label: string, seconds: number): string {
  const { who, call, more, callClock, turnClock } = workingLine(running, label, seconds * 1000);
  return [who, call, more, callClock, turnClock].join("|");
}

test("nobody runs without a running turn", () => {
  expect(listWorking({}, [calling("agent-2", "c1", 0)])).toEqual([]);
  expect(workingRow([], ROLES, 0)).toEqual({ lines: [], more: null });
});

test("each agent with a running turn runs, timed from its latest, oldest first", () => {
  const working = listWorking(
    startTurns(["agent-2", "t1", 0], ["agent-3", "t1", 1], ["agent-2", "t2", 2], [null, "t1", 3]),
    [],
  );

  expect(working).toEqual([
    { agent: "agent-3", since: 1000, calls: [], requests: [] },
    { agent: "agent-2", since: 2000, calls: [], requests: [] },
    { agent: null, since: 3000, calls: [], requests: [] },
  ]);
});

test("an agent's running tool calls and its requests show apart, in the order they started", () => {
  const working = listWorking(startTurns(["agent-2", "t1", 0]), [
    calling("agent-2", "c1", 1),
    calling("agent-3", "c2", 2),
    calling("agent-2", "r1", 3, "note"),
    calling("agent-2", "c3", 4),
    calling("agent-3", "r2", 5, "ask"),
    calling("agent-2", "r3", 6, "complete_task"),
  ]);

  expect(working[0]?.calls).toEqual([
    { callId: "c1", summary: "Bash uv run pytest", since: 1000 },
    { callId: "c3", summary: "Bash uv run pytest", since: 4000 },
  ]);
  expect(working[0]?.requests).toEqual(["note", "complete_task"]);
});

test("a running call the backend names orbit's tool is summed up as orbit's", () => {
  const event: ToolCallStarted = {
    type: "tool_call_started",
    agent_id: "agent-2",
    turn_id: "t",
    call_id: "c1",
    name: "@orbit/complete_task",
    arguments: { summary: "Fix it" },
    orbit_tool: "complete_task",
  };
  const working = listWorking(startTurns(["agent-2", "t1", 0]), [
    { agent: "agent-2", call: startToolCall(event), since: 1000 },
  ]);

  expect(working[0]?.calls).toEqual([
    { callId: "c1", summary: "complete_task Fix it", since: 1000 },
  ]);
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

test("a line without calls shows the turn's time, with an empty call clock", () => {
  expect(lineText({ agent: "agent-3", since: 2000, calls: [], requests: [] }, "agent-3", 222)).toBe(
    "agent-3||||3:40",
  );
});

test("a line with only an open request says it waits on that request's tool", () => {
  const [running] = listWorking(startTurns(["agent-3", "t1", 2]), [
    calling("agent-3", "r1", 200, "complete_task"),
  ]);
  if (running === undefined) {
    throw new Error("agent-3 should be running");
  }

  expect(workingLine(running, "agent-3", 222_000)).toEqual({
    who: "agent-3",
    call: "waiting on complete_task",
    more: "",
    callClock: "",
    turnClock: "3:40",
  });
});

test("a line mid-Read gives the call's clock and the turn's, its request aside", () => {
  const read = [{ callId: "c1", summary: "Read src/x.py", since: 210_000 }];
  const running = { agent: "agent-3", since: 2000, calls: read, requests: ["note"] };

  expect(workingLine(running, "agent-3", 222_000)).toEqual({
    who: "agent-3",
    call: "Read src/x.py",
    more: "",
    callClock: "0:12",
    turnClock: "3:40",
  });
});

test("a line shows the latest call and its time, counting the others running", () => {
  const one = [{ callId: "c1", summary: "Bash uv run pytest", since: 210_000 }];
  const three = [
    { callId: "c1", summary: "Bash ls", since: 0 },
    { callId: "c2", summary: "Bash pwd", since: 0 },
    { callId: "c3", summary: "Read src/x.py", since: 212_000 },
  ];

  expect(
    lineText({ agent: "agent-3", since: 2000, calls: one, requests: [] }, "agent-3", 222),
  ).toBe("agent-3|Bash uv run pytest||0:12|3:40");
  expect(
    lineText({ agent: "agent-3", since: 2000, calls: three, requests: [] }, "agent-3", 222),
  ).toBe("agent-3|Read src/x.py|+2 running|0:10|3:40");
});

test("the row follows turns' starts, stopping at three then summing up the rest", () => {
  const working = listWorking(
    startTurns(...[4, 5, 6, 7].map((n) => [`agent-${n}`, "t", n] as const)),
    [],
  );
  const row = workingRow(working, {}, 12_000);

  expect(row.lines.map((line) => `${line.who} ${line.turnClock}`)).toEqual([
    "agent-4 0:08",
    "agent-5 0:07",
    "agent-6 0:06",
  ]);
  expect(row.more).toBe("+1 more");
});

test("the row's line count follows who runs, not their calls, with a line for the rest", () => {
  const counts = [0, 1, 3, 4, 5].map((agents) =>
    workingLineCount(
      listWorking(
        startTurns(...Array.from({ length: agents }, (_, n) => [`a${n}`, "t", 0] as const)),
        [],
      ),
    ),
  );
  const busy = listWorking(startTurns(["agent-2", "t", 0]), [
    calling("agent-2", "c1", 1),
    calling("agent-2", "c2", 2),
  ]);

  expect(counts).toEqual([0, 1, 3, 4, 4]);
  expect(workingLineCount(busy)).toBe(1);
});

test("the row shows every running agent, the planner among them", () => {
  const working = listWorking(
    startTurns(["agent-1", "t", 0], ["agent-2", "t", 0], [null, "t", 0]),
    [],
  );

  expect(workingRow(working, ROLES, 0).lines.map((line) => line.who)).toEqual([
    "planner",
    "agent-2",
    "planner",
  ]);
});

test("a snapshot's agents are mid-turn but for its planner while its lane is idle", () => {
  expect(midTurnAgents(snapshot([]))).toEqual([]);
  expect(midTurnAgents(snapshot(["agent-2"]))).toEqual(["agent-2"]);
  expect(midTurnAgents(snapshot(["agent-2"], "agent-1"))).toEqual(["agent-2"]);
  expect(midTurnAgents(snapshot(["agent-2"], "agent-1", true))).toEqual(["agent-1", "agent-2"]);
  expect(midTurnAgents({ type: "snapshot" } as unknown as Snapshot)).toEqual([]);
});
