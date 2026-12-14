/** The detail pane shows each call in the form that suits its tool, and says what y copies. */

import { INITIAL_STATE } from "../state/app";
import type { Entry } from "../state/conversation";
import { ANSI_COLOURS, PLAIN_INK } from "./ansi";
import {
  capOutput,
  copiedNote,
  copyFailedNote,
  detailBody,
  detailCopy,
  detailTitle,
  drawAnsi,
  drawJson,
  findMaker,
  prettyJson,
  type Row,
  readDetailDiff,
  readDetailHead,
  readOutput,
  wordDetailMaker,
} from "./detail";
import { EDIT_SEPARATOR } from "./diffs";
import type { ToolCall } from "./toolCalls";

/** A finished call to the tool `name` with `args`, its output `output`, with `fields` set. */
function call(
  name: string,
  args: Record<string, unknown>,
  output = "",
  fields: Partial<ToolCall> = {},
): ToolCall {
  return {
    callId: "c1",
    name,
    summary: `${name} summary`,
    args,
    status: "passed",
    output,
    kind: "tool",
    ...fields,
  };
}

/** Each row as text: `—` for a rule, else its spans' text joined. */
function texts(rows: readonly Row[]): string[] {
  return rows.map((row) =>
    row.kind === "rule" ? "—" : row.spans.map((each) => each.text).join(""),
  );
}

/** Each row's tones: `rule` for a rule, else its spans' tones. */
function tones(rows: readonly Row[]): string[][] {
  return rows.map((row) => (row.kind === "rule" ? ["rule"] : row.spans.map((each) => each.tone)));
}

/** `count` numbered lines, `1→line 1` on. */
function lines(count: number): string {
  return Array.from({ length: count }, (_, index) => `line ${index + 1}`).join("\n");
}

test("the title names the call's summary", () => {
  expect(detailTitle(call("Read", {}))).toBe("Detail · Read summary");
});

test.each([
  ["a summary after the tool", call("Read", {}), { tool: "Read", title: "summary" }],
  ["the tool alone", call("Bash", {}, "", { summary: "Bash" }), { tool: "Bash", title: "" }],
  [
    "a summary without the tool",
    call("mcp__orbit__note", {}, "", { summary: "note hi" }),
    { tool: "mcp__orbit__note", title: "note hi" },
  ],
  ["no call", null, { tool: null, title: "Detail" }],
])("the head of %s names the tool and the rest of the summary", (_, shown, head) => {
  expect(readDetailHead(shown)).toEqual(head);
});

test.each([
  ["agent-3", "task 8", "agent-3 · task 8"],
  ["agent-3", null, "agent-3"],
  [null, "planning", "planning"],
  [null, null, ""],
])("a call by %j on %j is made by %j", (agent, task, words) => {
  expect(wordDetailMaker(agent, task)).toBe(words);
});

/** The app with `agent-3` on task 8 in the agents pane, its role the coder's. */
const MAKING = {
  ...INITIAL_STATE,
  agentsPane: {
    ...INITIAL_STATE.agentsPane,
    rows: [
      { agentId: "agent-3", role: "coder", taskId: "8", openCalls: [], spent: {}, container: null },
    ],
  },
  conversation: { ...INITIAL_STATE.conversation, roles: { "agent-3": "coder" } },
};

/** An entry of a call made by `agent`. */
function makeEntry(agent: string | null): Entry {
  return {
    id: 1,
    seq: null,
    text: "",
    kind: "tool",
    parts: null,
    agent,
    turn: null,
    scope: "all",
    speaker: null,
    spinner: null,
    action: "inspect",
    call: null,
    tab: null,
    task: null,
  };
}

test.each([
  ["an agent on a task, with a role", makeEntry("agent-3"), "agent-3", "task 8", "coder"],
  ["an agent on no task, with no role", makeEntry("agent-9"), "agent-9", null, null],
  ["no agent", makeEntry(null), null, null, null],
  ["no entry", null, null, null, null],
])("a call by %s is made by its agent, task and role", (_, entry, agent, task, role) => {
  expect(findMaker(MAKING, entry)).toEqual({ agent, task, role });
});

test("an agent on no task still has its role", () => {
  const roled = { ...MAKING, agentsPane: INITIAL_STATE.agentsPane };

  expect(findMaker(roled, makeEntry("agent-3"))).toEqual({
    agent: "agent-3",
    task: null,
    role: "coder",
  });
});

test("the title without a call is just Detail", () => {
  expect(detailTitle(null)).toBe("Detail");
});

test("no call shows a dim note", () => {
  expect(tones(detailBody(null))).toEqual([["dim"]]);
  expect(texts(detailBody(null))).toEqual(["No details for this entry"]);
});

test("Read shows the path, then the numbered lines and what follows", () => {
  const read = call("Read", { file_path: "a.py" }, "     9→x = 1\n    10→y = 2\n\nmore");

  expect(texts(detailBody(read))).toEqual(["a.py", "—", " 9 x = 1", "10 y = 2", "", "more"]);
  expect(tones(detailBody(read))[2]?.[0]).toBe("dim");
});

/** Each row's highlight.js classes, of all its spans, without repeats. */
function collectClasses(rows: readonly Row[]): string[][] {
  return rows.map((row) =>
    row.kind === "rule" ? [] : [...new Set(row.spans.flatMap((each) => each.classes ?? []))],
  );
}

test("Read highlights a Python file's lines, keeping their numbers dim", () => {
  const read = call("Read", { file_path: "src/x.py" }, "     1→def go():\n     2→    return 1");
  const rows = detailBody(read);

  expect(texts(rows).slice(2)).toEqual(["1 def go():", "2     return 1"]);
  expect(collectClasses(rows)[2]).toContain("hljs-keyword");
  expect(collectClasses(rows)[3]).toEqual(["hljs-keyword", "hljs-number"]);
  expect(tones(rows)[2]?.[0]).toBe("dim");
  expect(collectClasses(rows)[2]).not.toContain(undefined);
});

test("Read of a file of a type highlight.js doesn't know stays plain", () => {
  const read = call("Read", { file_path: "notes.unknownext" }, "     1→def go():\n     2→x");
  const rows = detailBody(read);

  expect(texts(rows).slice(2)).toEqual(["1 def go():", "2 x"]);
  expect(collectClasses(rows)).toEqual([[], [], [], []]);
  expect(tones(rows)[2]).toEqual(["dim", "plain"]);
});

test.each([["Makefile"], [".bashrc"], ["dir.py/README"]])(
  "Read of %s, without an extension, stays plain",
  (path) => {
    const rows = detailBody(call("Read", { file_path: path }, "     1→def go():"));

    expect(collectClasses(rows)).toEqual([[], [], []]);
  },
);

test("Read keeps an empty highlighted line", () => {
  const rows = detailBody(call("Read", { file_path: "a.py" }, "     1→x\n     2→\n     3→y"));

  expect(texts(rows).slice(2)).toEqual(["1 x", "2 ", "3 y"]);
});

test("Read keeps a blank last highlighted line", () => {
  expect(texts(readOutput("     1→x = 1\n     2→", "py"))).toEqual(["1 x = 1", "2 "]);
});

test("Read keeps a lone blank highlighted line", () => {
  expect(texts(readOutput("     1→", "py"))).toEqual(["1 "]);
});

test("Read of a Python file ending in a blank line opens", () => {
  const read = call("Read", { file_path: "src/x.py" }, "     1→def go():\n     2→");

  expect(texts(detailBody(read))).toEqual(["src/x.py", "—", "1 def go():", "2 "]);
});

test("Read highlights a string across lines, in each of them", () => {
  const rows = detailBody(call("Read", { file_path: "a.py" }, '     1→s = """a\n     2→b"""'));

  expect(collectClasses(rows)[3]).toEqual(["hljs-string"]);
});

test("Read cuts its output before highlighting it, each end on its own", () => {
  const output = Array.from({ length: 300 }, (_, index) => `${index + 1}\tx = ${index}`).join("\n");
  const rows = detailBody(call("Read", { file_path: "a.py" }, output));

  expect(rows).toHaveLength(2 + 100 + 1 + 100);
  expect(texts(rows)[102]).toBe("… 100 lines omitted · y copies all …");
  expect(texts(rows).at(-1)).toBe("300 x = 299");
  expect(collectClasses(rows).at(-1)).toContain("hljs-number");
});

test("Read names the offset and limit dimly", () => {
  const rows = detailBody(call("Read", { file_path: "a.py", offset: 5, limit: 10 }));

  expect(texts(rows)[0]).toBe("a.py (offset 5, limit 10)");
  expect(tones(rows)[0]).toEqual(["header", "dim"]);
});

test("Read's output without line numbers is plain", () => {
  expect(texts(readOutput("one\ntwo"))).toEqual(["one", "two"]);
});

test("Read numbers lines past a form feed", () => {
  expect(texts(readOutput("1\ta\fb\n2\tc"))).toEqual(["1 a\fb", "2 c"]);
});

test("Bash shows the whole command, then its output in its colours, without its escapes", () => {
  const bash = call("Bash", { command: "ls\n-la" }, "\u001b[31mred\u001b[0m plain\n\nok\n");
  const rows = detailBody(bash);

  expect(texts(rows)).toEqual(["$ ls\n-la", "—", "red plain", "", "ok"]);
  const [red, plain] = rows[2]?.kind === "line" ? rows[2].spans : [];
  expect(red?.ink?.foreground).toBe(ANSI_COLOURS[1]);
  expect(plain?.ink).toEqual(PLAIN_INK);
});

test("Bash's coloured runs carry on across lines", () => {
  const rows = drawAnsi("\u001b[32ma\nb\u001b[0m");

  expect(rows.map((row) => (row.kind === "line" ? row.spans[0]?.ink?.foreground : null))).toEqual([
    ANSI_COLOURS[2],
    ANSI_COLOURS[2],
  ]);
});

test("Bash with empty output shows nothing under the rule", () => {
  expect(texts(detailBody(call("Bash", { command: "true" }, "")))).toEqual(["$ true", "—"]);
});

test("Grep shows the pattern and the path, then the matches", () => {
  const grep = call("Grep", { pattern: "x", path: "src" }, "a.py\nb.py");

  expect(texts(detailBody(grep))).toEqual(["x in src", "—", "a.py", "b.py"]);
});

test("Glob without a path shows just the pattern", () => {
  expect(texts(detailBody(call("Glob", { pattern: "*.py" }, "a.py")))).toEqual([
    "*.py",
    "—",
    "a.py",
  ]);
});

test("other tools show their arguments as JSON, and JSON output indented", () => {
  const fetched = call("WebFetch", { url: "u" }, '{"a":[1]}');

  expect(texts(detailBody(fetched))).toEqual([
    "{",
    '  "url": "u"',
    "}",
    "—",
    "{",
    '  "a": [',
    "    1",
    "  ]",
    "}",
  ]);
});

test("other tools' JSON arguments and JSON output are highlighted, other output plain", () => {
  const json = detailBody(call("WebFetch", { url: "u", n: 1 }, '{"a":1}'));
  const plain = detailBody(call("WebFetch", { url: "u" }, "not json"));

  expect(texts(json).slice(-3)).toEqual(["{", '  "a": 1', "}"]);
  expect(collectClasses(json)[1]).toEqual(expect.arrayContaining(["hljs-attr", "hljs-string"]));
  expect(collectClasses(json).at(-2)).toEqual(expect.arrayContaining(["hljs-attr", "hljs-number"]));
  expect(texts(plain).at(-1)).toBe("not json");
  expect(collectClasses(plain).at(-1)).toEqual([]);
});

test("a request's arguments are highlighted JSON", () => {
  const request = call("complete_task", { summary: "Done" }, "Verified.", { kind: "request" });

  expect(collectClasses(detailBody(request))[1]).toEqual(
    expect.arrayContaining(["hljs-attr", "hljs-string"]),
  );
});

test("JSON rows of empty text are none", () => {
  expect(drawJson("")).toEqual([]);
});

test.each([["text"], ["3"], ["null"], ['"a"']])("pretty JSON leaves %s alone", (text) => {
  expect(prettyJson(text)).toBeNull();
});

test("a call without arguments begins with the rule", () => {
  expect(texts(detailBody(call("Tool", {}, "done")))).toEqual(["—", "done"]);
});

test("a running call shows its header, then waits dimly", () => {
  const rows = detailBody(call("Bash", { command: "ls" }, "", { status: "running" }));

  expect(texts(rows)).toEqual(["$ ls", "—", "waiting for output…"]);
  expect(tones(rows)[2]).toEqual(["dim"]);
});

test("a request shows its arguments, then orbit's reply", () => {
  const request = call("complete_task", { summary: "s" }, "Verified.", { kind: "request" });

  expect(texts(detailBody(request))).toEqual([
    "{",
    '  "summary": "s"',
    "}",
    "—",
    "orbit: Verified.",
  ]);
});

test("a failed request shows orbit's reply in red", () => {
  const request = call("complete_task", {}, "No.", { kind: "request", status: "failed" });

  expect(tones(detailBody(request))).toEqual([["rule"], ["error"]]);
});

test("malformed arguments fall back to JSON", () => {
  expect(texts(detailBody(call("Read", { path: 1 }, "out")))).toEqual([
    "{",
    '  "path": 1',
    "}",
    "—",
    "out",
  ]);
});

test.each([
  ["Bash", { command: 1 }],
  ["Grep", { path: "x" }],
  ["Edit", { file_path: "a.py" }],
])("%s with %j falls back to JSON", (name, args) => {
  expect(texts(detailBody(call(name, args))).at(-1)).toBe("—");
});

test("a passed edit shows nothing under its diff, not its output", () => {
  const edit = call("Edit", { file_path: "a.py", old_string: "a", new_string: "b" }, "Updated.");

  expect(detailBody(edit)).toEqual([]);
});

test("a failed edit shows its output in red under its diff", () => {
  const edit = call("Edit", { file_path: "a.py", old_string: "a", new_string: "x" }, "1→x", {
    status: "failed",
  });

  expect(texts(detailBody(edit))).toEqual(["1→x"]);
  expect(tones(detailBody(edit))).toEqual([["error"]]);
});

test("an edit with no result shows its output dimly under its diff", () => {
  const edit = call(
    "Edit",
    { file_path: "a.py", old_string: "a", new_string: "x" },
    "Interrupted.",
    {
      status: "no_result",
    },
  );

  expect(texts(detailBody(edit))).toEqual(["Interrupted."]);
  expect(tones(detailBody(edit))).toEqual([["dim"]]);
});

test("a running edit waits under its diff", () => {
  const edit = call("Write", { file_path: "a.py", content: "x" }, "", { status: "running" });

  expect(texts(detailBody(edit))).toEqual(["waiting for output…"]);
});

test("an edit's diff has its path, its lines by kind without their markers, and its change", () => {
  const edit = call("Edit", { file_path: "a.py", old_string: "a\nb\nc", new_string: "a\nB\nc\nd" });

  expect(readDetailDiff(edit)).toEqual({
    path: "a.py",
    lines: [
      { kind: "kept", number: null, text: "a" },
      { kind: "removed", number: null, text: "b" },
      { kind: "added", number: null, text: "B" },
      { kind: "kept", number: null, text: "c" },
      { kind: "added", number: null, text: "d" },
    ],
    change: [2, 1],
  });
});

test("an edit found in its result numbers its removed lines old and its added lines new", () => {
  const output = "The file a.py has been updated.\n     7→x = 2\n     8→y = 3";
  const args = { file_path: "a.py", old_string: "x = 1\ny = 1", new_string: "x = 2\ny = 3" };

  const numbers = readDetailDiff(call("Edit", args, output))?.lines.map((each) => each.number);

  expect(numbers).toEqual([null, 7, 8, 7, 8]);
});

test("an edit found in its result opens with a hunk header counting each side's lines", () => {
  const output = "The file a.py has been updated.\n    23→x = 2\n    24→y = 3\n    25→z = 4";
  const args = { file_path: "a.py", old_string: "x = 1\ny = 1", new_string: "x = 2\ny = 3\nz = 4" };

  const lines = readDetailDiff(call("Edit", args, output))?.lines;

  expect(lines?.[0]).toEqual({ kind: "hunk", number: null, text: "@@ -23,2 +23,3 @@" });
  expect(lines?.slice(1).map((each) => each.kind)).toEqual([
    "removed",
    "removed",
    "added",
    "added",
    "added",
  ]);
});

test("a hunk header counts the context lines on both sides", () => {
  const output = "    10→a\n    11→B\n    12→c";
  const args = { file_path: "a.py", old_string: "a\nb\nc", new_string: "a\nB\nc" };

  const lines = readDetailDiff(call("Edit", args, output))?.lines;

  expect(lines?.[0]?.text).toBe("@@ -10,3 +10,3 @@");
});

test("an edit not found in its result has no hunk header", () => {
  const args = { file_path: "a.py", old_string: "x = 1", new_string: "x = 2" };

  const lines = readDetailDiff(call("Edit", args, "Updated."))?.lines;

  expect(lines?.map((each) => each.kind)).toEqual(["removed", "added"]);
});

test("a multi-edit found in its result heads each edit with its new side's hunk header", () => {
  const edits = [
    { old_string: "a", new_string: "a1\na2\na3" },
    { old_string: "c", new_string: "d" },
  ];
  const output = "     3→a1\n     4→a2\n     5→a3\n    40→d";

  const lines = readDetailDiff(call("MultiEdit", { file_path: "a.py", edits }, output))?.lines;

  expect(lines?.map((each) => [each.kind, each.text])).toEqual([
    ["hunk", "@@ +3,3 @@"],
    ["removed", "a"],
    ["added", "a1"],
    ["added", "a2"],
    ["added", "a3"],
    ["hunk", "@@ +40,1 @@"],
    ["removed", "c"],
    ["added", "d"],
  ]);
});

test("a multi-edit keeps the line between edits where it can't place one", () => {
  const edits = [
    { old_string: "a", new_string: "b" },
    { old_string: "c", new_string: "d" },
  ];

  const lines = readDetailDiff(call("MultiEdit", { file_path: "a.py", edits }, "     3→b"))?.lines;

  expect(lines?.map((each) => each.text)).toEqual([
    "@@ +3,1 @@",
    "a",
    "b",
    EDIT_SEPARATOR,
    "c",
    "d",
  ]);
});

test("a failed edit's lines have no numbers", () => {
  const output = "     7→x = 2";
  const args = { file_path: "a.py", old_string: "x = 1", new_string: "x = 2" };
  const edit = call("Edit", args, output, { status: "failed" });

  expect(readDetailDiff(edit)?.lines.map((each) => each.number)).toEqual([null, null]);
});

test("a multi-edit's diff has a line between its edits", () => {
  const edits = [
    { old_string: "a", new_string: "b" },
    { old_string: "c", new_string: "d" },
  ];
  const lines = readDetailDiff(call("MultiEdit", { file_path: "a.py", edits }))?.lines;

  expect(lines?.map((each) => [each.kind, each.text])).toEqual([
    ["removed", "a"],
    ["added", "b"],
    ["hunk", EDIT_SEPARATOR],
    ["removed", "c"],
    ["added", "d"],
  ]);
});

test("a write's diff is all added, numbered from one", () => {
  const diff = readDetailDiff(call("Write", { file_path: "a.py", content: "x\ny\n" }, "Created."));

  expect(diff?.lines).toEqual([
    { kind: "hunk", number: null, text: "@@ -0,0 +1,2 @@" },
    { kind: "added", number: 1, text: "x" },
    { kind: "added", number: 2, text: "y" },
  ]);
  expect(diff?.change).toEqual([2, 0]);
});

test("an empty write's diff notes that no lines changed", () => {
  const diff = readDetailDiff(call("Write", { file_path: "a.py", content: "" }));

  expect(diff?.lines).toEqual([{ kind: "hunk", number: null, text: "no lines changed" }]);
});

test("a long diff keeps its two ends and counts the lines left out", () => {
  const diff = readDetailDiff(call("Write", { file_path: "a.py", content: lines(250) }));

  expect(diff?.lines.length).toBe(201);
  expect(diff?.lines[100]).toEqual({
    kind: "hunk",
    number: null,
    text: "… 51 lines omitted · y copies all …",
  });
  expect(diff?.lines.at(-1)?.text).toBe("line 250");
});

test.each([
  ["no call", null],
  ["a call that isn't an edit", call("Bash", { command: "ls" })],
  ["an edit without its strings", call("Edit", { file_path: "a.py" })],
  ["a request", call("Edit", { file_path: "a.py", content: "x" }, "", { kind: "request" })],
])("%s has no diff", (_, shown) => {
  expect(readDetailDiff(shown)).toBeNull();
});

test("output of the limit is drawn whole", () => {
  expect(
    capOutput(lines(200), (text) => [{ kind: "line", spans: [{ text, tone: "plain" }] }]),
  ).toEqual([{ kind: "line", spans: [{ text: lines(200), tone: "plain" }] }]);
});

test("longer output keeps each end around a dim count of the lines left out", () => {
  const rows = capOutput(lines(203), (text) => [
    { kind: "line", spans: [{ text, tone: "plain" }] },
  ]);

  expect(texts(rows)[1]).toBe("… 3 lines omitted · y copies all …");
  expect(texts(rows)[2]?.split("\n")[0]).toBe("line 104");
});

test("one line left out is counted singly", () => {
  expect(texts(capOutput(lines(5), () => [], 4))).toEqual(["… 1 line omitted · y copies all …"]);
});

test("y copies a finished call's whole output", () => {
  expect(detailCopy(call("Bash", { command: "ls" }, "a\nb"))).toBe("a\nb");
});

test.each([["running"], ["no_result"]] as const)(
  "y copies a %s call's arguments as JSON",
  (status) => {
    expect(detailCopy(call("Bash", { command: "ls" }, "", { status }))).toBe(
      '{\n  "command": "ls"\n}',
    );
  },
);

test("y copies the arguments of a finished call with no output", () => {
  expect(detailCopy(call("Bash", { command: "ls" }))).toBe('{\n  "command": "ls"\n}');
});

test("y copies a command's output without its escapes", () => {
  const bash = call("Bash", { command: "ls" }, "\u001b[1;31mred\u001b[0m\nok");

  expect(detailCopy(bash)).toBe("red\nok");
});

test("y copies another tool's output escapes and all", () => {
  expect(detailCopy(call("Tool", {}, "\u001b[31mred"))).toBe("\u001b[31mred");
});

test("y copies an edit's whole diff rather than its output", () => {
  const edit = call("Edit", { file_path: "a.py", old_string: "a", new_string: "b" }, "Updated.");

  expect(detailCopy(edit)).toBe("-a\n+b");
});

test("y copies a finished empty write's output", () => {
  expect(detailCopy(call("Write", { file_path: "a.py", content: "" }, "Created."))).toBe(
    "Created.",
  );
});

test("y copies a request named like an edit by its reply", () => {
  const request = call("Edit", { file_path: "a", old_string: "a", new_string: "b" }, "Done.", {
    kind: "request",
  });

  expect(detailCopy(request)).toBe("Done.");
});

test("y copies nothing without a call", () => {
  expect(detailCopy(null)).toBeNull();
});

test.each([
  ["a\nb\nc", "Copied 3 lines"],
  ["a\fb", "Copied 1 line"],
])("copying %j notes %s", (text, note) => {
  expect(copiedNote(text)).toBe(note);
});

test.each([
  [new Error("denied"), "Couldn't copy: Error: denied"],
  ["refused", "Couldn't copy: refused"],
])("a copy refused with %j notes %s", (error, note) => {
  expect(copyFailedNote(error)).toBe(note);
});
