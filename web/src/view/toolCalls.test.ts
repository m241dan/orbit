/** Tool calls and requests to orbit, summed up in a line as the TUI sums them up. */

import type { AgentReply, AgentRequest, ToolCallFinished, ToolCallStarted } from "../protocol";
import {
  callLine,
  describeCallArgument,
  endToolCall,
  finishToolCall,
  lineCount,
  readCallResult,
  readRequestReply,
  startToolCall,
  type ToolCall,
  toolCallSummary,
  toolCallTitle,
  toolResultSummary,
} from "./toolCalls";

test.each([
  ["Read", { file_path: "src/a.py" }, "Read src/a.py"],
  ["Write", { file_path: "src/a.py", content: "x" }, "Write src/a.py"],
  ["Edit", { file_path: "src/a.py", old_string: "x" }, "Edit src/a.py"],
  ["MultiEdit", { file_path: "src/a.py", edits: [] }, "MultiEdit src/a.py"],
  ["NotebookEdit", { notebook_path: "n.ipynb" }, "NotebookEdit n.ipynb"],
  ["Bash", { command: "uv run pytest" }, "Bash uv run pytest"],
  ["Grep", { pattern: "def x" }, "Grep def x"],
  ["Grep", { pattern: "def x", path: "src" }, "Grep def x in src"],
  ["Glob", { pattern: "*.py", path: "tests" }, "Glob *.py in tests"],
  ["WebSearch", { query: "textual" }, "WebSearch textual"],
  ["WebFetch", { url: "https://x.org" }, "WebFetch https://x.org"],
  ["Task", { description: "Find it", prompt: "…" }, "Task Find it"],
  ["Agent", { description: "Find it" }, "Agent Find it"],
  ["TodoWrite", { todos: [{}, {}, {}] }, "TodoWrite 3 todos"],
])("a call to %s with %j is summed up as %j", (name, args, summary) => {
  expect(toolCallSummary(name, args)).toBe(summary);
});

test.each(["summary", "title", "note", "reason", "name"])(
  "a call to orbit's tool shows its first text field, %s",
  (field) => {
    expect(toolCallSummary("mcp__orbit__complete_task", { [field]: "Fix it", zzz: "x" })).toBe(
      "complete_task Fix it",
    );
  },
);

test("a call the backend names orbit's tool is summed up as orbit's, under any runtime's name", () => {
  expect(toolCallSummary("@orbit/complete_task", { summary: "Fix it" }, "complete_task")).toBe(
    "complete_task Fix it",
  );
  expect(describeCallArgument("@orbit/give_up", { reason: "Blocked" }, "give_up")).toBe("Blocked");
  expect(toolCallTitle("@orbit/get_task", {}, "get_task")).toBe("@orbit/get_task");
});

test("a started call the backend names orbit's tool keeps orbit's name and is summed up as it", () => {
  const event: ToolCallStarted = {
    ...started,
    name: "@orbit/complete_task",
    arguments: { summary: "Fix it" },
    orbit_tool: "complete_task",
  };

  expect(startToolCall(event)).toMatchObject({
    name: "@orbit/complete_task",
    orbitTool: "complete_task",
    summary: "complete_task Fix it",
  });
});

test("a call to orbit's tool prefers an earlier field, skips blank ones and squeezes spaces", () => {
  expect(toolCallSummary("mcp__orbit__x", { name: "later", summary: "first" })).toBe("x first");
  expect(toolCallSummary("mcp__orbit__x", { summary: "  ", title: "Add  a\nthing" })).toBe(
    "x Add a thing",
  );
  expect(toolCallSummary("mcp__orbit__run_check", { step: "lint" })).toBe("run_check");
});

test("a tool without its key argument shows its arguments as Python's JSON", () => {
  expect(toolCallSummary("upper", { text: "hé" })).toBe('upper {"text": "hé"}');
  expect(toolCallSummary("Read", {})).toBe("Read {}");
  expect(toolCallSummary("Bash", { command: 3 })).toBe('Bash {"command": 3}');
  expect(toolCallSummary("TodoWrite", { todos: "x" })).toBe('TodoWrite {"todos": "x"}');
  expect(toolCallSummary("Read", { file_path: " \n " })).toBe('Read {"file_path": " \\n "}');
  expect(toolCallSummary("x", { a: [1, null], b: { c: true } })).toBe(
    'x {"a": [1, null], "b": {"c": true}}',
  );
  expect(toolCallSummary("x", { a: undefined })).toBe('x {"a": null}');
});

test("a search leaves out a path that isn't text or is blank", () => {
  expect(toolCallSummary("Grep", { pattern: "x", path: 1 })).toBe("Grep x");
  expect(toolCallSummary("Grep", { pattern: "def x", path: "  " })).toBe("Grep def x");
});

test.each(["\nls -la\npwd", "  \n  ls -la", "\n\n ls  -la"])(
  "a command shows its first line that isn't blank, from %j",
  (command) => {
    expect(toolCallSummary("Bash", { command })).toBe("Bash ls -la");
  },
);

test("a summary keeps 120 characters and cuts 121 with an ellipsis", () => {
  const kept = "a".repeat(115);
  const cut = "a".repeat(116);

  expect(toolCallSummary("Read", { file_path: kept })).toBe(`Read ${kept}`);
  expect(toolCallSummary("Read", { file_path: cut })).toBe(`Read ${cut.slice(0, 114)}…`);
});

test("a call without arguments is titled by the tool alone", () => {
  expect(toolCallTitle("Read", {})).toBe("Read");
  expect(toolCallTitle("Read", { file_path: "a.py" })).toBe("Read a.py");
});

const started: ToolCallStarted = {
  type: "tool_call_started",
  turn_id: "t",
  call_id: "c",
  name: "Read",
  arguments: { file_path: "a.py" },
};

const asked: AgentRequest = {
  type: "agent_request",
  agent_id: "agent-1",
  request_id: "r",
  tool: "get_task",
  arguments: {},
};

test("a started call runs, keeping its id and full arguments", () => {
  expect(startToolCall(started)).toEqual({
    callId: "c",
    name: "Read",
    summary: "Read a.py",
    args: { file_path: "a.py" },
    status: "running",
    output: "",
    kind: "tool",
  });
});

test("a request to orbit is a call waiting for its reply", () => {
  expect(startToolCall(asked)).toEqual({
    callId: "r",
    name: "get_task",
    summary: "get_task",
    args: {},
    status: "running",
    output: "",
    kind: "request",
  });
});

test("a finished call keeps its output, passed or failed by its error", () => {
  const output: ToolCallFinished = { ...started, type: "tool_call_finished", output: "a\nb" };
  const reply: AgentReply = { type: "agent_reply", agent_id: "a", request_id: "r", text: "ok" };

  expect(finishToolCall(startToolCall(started), output)).toMatchObject({
    status: "passed",
    output: "a\nb",
  });
  expect(finishToolCall(startToolCall(started), { ...output, is_error: true }).status).toBe(
    "failed",
  );
  expect(finishToolCall(startToolCall(asked), reply).output).toBe("ok");
});

test("a running call ends with no result, and a finished one keeps its result", () => {
  const running = startToolCall(started);
  const finished: ToolCall = { ...running, status: "passed" };

  expect(endToolCall(running).status).toBe("no_result");
  expect(endToolCall(finished)).toBe(finished);
});

test.each([
  ["", "0 lines"],
  ["one", "1 line"],
  ["one\n", "1 line"],
  ["one\ntwo", "2 lines"],
  ["a\fb\nc", "2 lines"],
])("%j counts %j", (text, count) => {
  expect(lineCount(text)).toBe(count);
});

function call(name: string, status: ToolCall["status"], output = "", args = {}): ToolCall {
  return { callId: "c", name, summary: `${name} a.py`, args, status, output, kind: "tool" };
}

test("a call's line runs behind its agent's label, then is ticked, crossed or has no result", () => {
  expect(callLine(call("Read", "running"), "agent-3")).toEqual({
    lead: "agent-3: ",
    text: "Read a.py",
    kind: "tool",
  });
  expect(callLine(call("Read", "passed", "a\nb"), null)).toEqual({
    lead: "",
    text: "→ Read a.py ✓ 2 lines",
    kind: "tool",
  });
  expect(callLine(call("Read", "failed"), null).text).toBe("→ Read a.py ✗ 0 lines");
  expect(callLine(call("Read", "failed"), null).kind).toBe("error");
  expect(callLine(call("Read", "no_result"), null)).toEqual({
    lead: "",
    text: "→ Read a.py ⊘ no result",
    kind: "tool",
  });
});

test("a request's line names its agent asking, then orbit's reply, clipped", () => {
  const request: ToolCall = { ...call("complete_task", "running"), kind: "request" };
  const reply = `${"x".repeat(100)}\nmore`;

  expect(callLine(request, "agent-3")).toEqual({
    lead: "",
    text: "agent-3 → orbit complete_task a.py",
    kind: "request",
  });
  expect(callLine({ ...request, status: "passed", output: reply }, "agent-3").text).toBe(
    `agent-3 → orbit complete_task a.py ✓ ${"x".repeat(59)}…`,
  );
  expect(callLine({ ...request, status: "passed" }, "agent-3").text).toBe(
    "agent-3 → orbit complete_task a.py ✓",
  );
  expect(callLine({ ...request, status: "failed", output: " No task.\n" }, null)).toEqual({
    lead: "",
    text: " → orbit complete_task a.py ✗ No task.",
    kind: "error",
  });
  expect(callLine({ ...request, status: "no_result" }, "agent-3")).toEqual({
    lead: "",
    text: "agent-3 → orbit complete_task a.py ⊘ no reply",
    kind: "tool",
  });
});

test("a read's result counts its lines", () => {
  expect(toolResultSummary("Read", { file_path: "a" }, "a\nb\nc", "passed")).toBe("✓ 3 lines");
});

test.each([
  ["a", "b", "✓ +1 −1"],
  ["a\nb\nc", "a\nB\nc", "✓ +1 −1"],
  ["a\nc", "a\nb1\nb2\nc", "✓ +2 −0"],
  ["a\nb\nc", "a", "✓ +0 −2"],
  ["", "x\ny", "✓ +2 −0"],
  ["a", "a\nb\nc", "✓ +2 −0"],
  ["a", "b\fc", "✓ +1 −1"],
])("an edit of %j into %j shows %j", (old, next, summary) => {
  const args = { file_path: "a", old_string: old, new_string: next };

  expect(toolResultSummary("Edit", args, "ok", "passed")).toBe(summary);
});

test("a multi-edit sums its edits, and a write counts the lines it wrote", () => {
  const edits = [
    { old_string: "a", new_string: "b\nc" },
    { old_string: "x\ny\nz", new_string: "x" },
  ];
  const content = Array.from({ length: 40 }, (_, index) => `line ${index}`).join("\n");

  expect(toolResultSummary("MultiEdit", { edits }, "ok", "passed")).toBe("✓ +2 −3");
  expect(toolResultSummary("Write", { file_path: "a", content }, "ok", "passed")).toBe("✓ +40");
});

test.each([
  ["Edit", {}],
  ["MultiEdit", { edits: "a" }],
  ["Write", { content: ["a"] }],
])("%s with malformed arguments %j counts its output's lines", (name, args) => {
  expect(toolResultSummary(name, args, "a\nb", "passed")).toBe("✓ 2 lines");
});

test("a command's result is ticked alone", () => {
  expect(toolResultSummary("Bash", { command: "ls" }, "a\nb", "passed")).toBe("✓");
});

test.each([
  ["Exit code 1", "✗ exit 1"],
  ["boom\nExit code 127\nmore\nExit code 3", "✗ exit 127"],
  ["Exit code 12abc", "✗"],
  ["not Exit code 2", "✗"],
  ["boom", "✗"],
  ["", "✗"],
])("a failed command with output %j shows %j", (output, summary) => {
  expect(toolResultSummary("Bash", { command: "ls" }, output, "failed")).toBe(summary);
});

const searches: readonly (readonly [string, string])[] = [
  ["a.py\nb.py\n\nc.py\n", "✓ 3 matches"],
  ["a.py", "✓ 1 match"],
  ["", "✓ 0 matches"],
  ["No matches found", "✓ 0 matches"],
  ["No files found", "✓ 0 matches"],
  ["Found 2 files\na.py\nb.py", "✓ 2 matches"],
  ["a.py:3\nb.py:1\n\nFound 4 total occurrences across 2 files.", "✓ 2 matches"],
  ["a.py\nb.py\n(Results are truncated. Consider a more specific path.)", "✓ 2 matches"],
  ["a.py\n(Showing 1 of 5 matching files; 4 more are not listed.)", "✓ 1 match"],
  ["a.py\nb.py\n(Showing the first 2 files; there are more.)", "✓ 2 matches"],
  ["a.py:1:x\nb.py:2:x\n\n[Showing results with pagination = limit: 2, offset: 0]", "✓ 2 matches"],
  ["Found 1 file limit: 1, offset: 0\na.py", "✓ 1 match"],
  ["No entries at this offset\n\n[Showing results with pagination = offset: 9]", "✓ 0 matches"],
  ["No entries at this offset. [Showing results with pagination = offset: 9]", "✓ 0 matches"],
];

test.each(
  ["Grep", "Glob"].flatMap((name) => searches.map(([output, summary]) => [name, output, summary])),
)("a %s with output %j shows %j", (name, output, summary) => {
  expect(toolResultSummary(name, { pattern: "x" }, output, "passed")).toBe(summary);
});

test.each(["Read", "Edit", "Grep", "mcp__x__y"])(
  "any other failed %s counts its output's lines",
  (name) => {
    expect(toolResultSummary(name, {}, "boom\nExit code 1", "failed")).toBe("✗ 2 lines");
  },
);

test.each(["WebFetch", "mcp__orbit__get_task"])(
  "any other tool's result, %s's, counts lines",
  (name) => {
    expect(toolResultSummary(name, {}, "a", "passed")).toBe("✓ 1 line");
  },
);

test.each([
  ["Read", { file_path: "src/a.py" }, "src/a.py"],
  ["Bash", { command: "uv  run\npytest" }, "uv run"],
  ["Mystery", { a: 1 }, '{"a": 1}'],
  ["mcp__orbit__complete_task", { summary: "Fix  it", zzz: "x" }, "Fix it"],
  ["mcp__orbit__get_task", { zzz: "x" }, ""],
  ["Read", {}, ""],
])("a call to %s with %j has the argument %j", (name, args, argument) => {
  expect(describeCallArgument(name, args)).toBe(argument);
});

test("a call's argument keeps 120 characters and cuts 121 with an ellipsis", () => {
  expect([...describeCallArgument("Read", { file_path: "x".repeat(121) })]).toHaveLength(120);
});

const edited = { file_path: "a.py", old_string: "a\nb\nc", new_string: "a\nB\nC\nd" };

test.each<[ToolCall, ReturnType<typeof readCallResult>]>([
  [call("Read", "running"), { tone: "running" }],
  [call("Read", "no_result"), { tone: "plain", words: "no result" }],
  [call("Read", "passed", "a\nb"), { tone: "ok", words: "2 lines" }],
  [call("Edit", "passed", "", edited), { tone: "change", added: 3, removed: 2 }],
  [
    call("Write", "passed", "", { file_path: "a.py", content: "a\nb" }),
    { tone: "change", added: 2, removed: null },
  ],
  [call("Write", "passed", "done"), { tone: "ok", words: "1 line" }],
  [call("Bash", "passed", "out"), { tone: "ok", words: "" }],
  [call("Bash", "failed", "Exit code 1\nboom"), { tone: "err", words: "exit 1" }],
  [call("Bash", "failed", "boom"), { tone: "err", words: "" }],
  [call("Grep", "passed", "a.py\nb.py"), { tone: "ok", words: "2 matches" }],
  [call("Read", "failed", "boom"), { tone: "err", words: "1 line" }],
])("a call %# stands as its group's line words it, without marks", (shown, result) => {
  expect(readCallResult(shown)).toEqual(result);
});

/** A request to orbit's `complete_task`, as `status` says, with orbit's `reply`. */
function request(status: ToolCall["status"], reply = ""): ToolCall {
  return { ...call("complete_task", status, reply), kind: "request" };
}

test.each<[ToolCall, ReturnType<typeof readRequestReply>]>([
  [request("running"), { tone: "running", words: "waiting…" }],
  [request("passed", "\n Accepted. \nMore"), { tone: "ok", words: "Accepted." }],
  [request("failed", "Refused"), { tone: "err", words: "Refused" }],
  [request("no_result"), { tone: "plain", words: "no reply" }],
])("a request %# stands as its line words it", (shown, reply) => {
  expect(readRequestReply(shown)).toEqual(reply);
});
