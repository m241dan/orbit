/** The detail pane shows each call in the form that suits its tool, and says what y copies. */

import { ANSI_COLOURS, PLAIN_INK } from "./ansi";
import {
  capOutput,
  copiedNote,
  copyFailedNote,
  detailBody,
  detailCopy,
  detailTitle,
  diffText,
  drawAnsi,
  drawJson,
  fitDetail,
  prettyJson,
  type Row,
  readOutput,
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

test("the title names the call's summary and says y copies it", () => {
  expect(detailTitle(call("Read", {}))).toBe("Detail · Read summary · y copy");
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

test("an edit shows the path, its diff, then its output dimly", () => {
  const edit = call("Edit", { file_path: "a.py", old_string: "a", new_string: "b" }, "Updated.");

  expect(texts(detailBody(edit))).toEqual(["a.py", "—", "-a", "+b", "—", "Updated."]);
  expect(tones(detailBody(edit)).at(-1)).toEqual(["dim"]);
});

test("an edit's lines are red removed, green added and dim unchanged", () => {
  const edit = call("Edit", { file_path: "a.py", old_string: "a\nb\nc", new_string: "a\nB\nc" });

  expect(tones(detailBody(edit)).slice(2, 6)).toEqual([["dim"], ["removed"], ["added"], ["dim"]]);
});

test("a failed edit's output is red, and its lines have no numbers", () => {
  const edit = call("Edit", { file_path: "a.py", old_string: "a", new_string: "x" }, "1→x", {
    status: "failed",
  });

  expect(texts(detailBody(edit))).toEqual(["a.py", "—", "-a", "+x", "—", "1→x"]);
  expect(tones(detailBody(edit)).at(-1)).toEqual(["error"]);
});

test("a running edit shows its diff, then waits", () => {
  const edit = call("Write", { file_path: "a.py", content: "x" }, "", { status: "running" });

  expect(texts(detailBody(edit))).toEqual(["a.py", "—", "1 +x", "—", "waiting for output…"]);
});

test("a multi-edit separates its edits dimly", () => {
  const edits = [
    { old_string: "a", new_string: "b" },
    { old_string: "c", new_string: "d" },
  ];
  const rows = detailBody(call("MultiEdit", { file_path: "a.py", edits }));

  expect(texts(rows).slice(2, 7)).toEqual(["-a", "+b", EDIT_SEPARATOR, "-c", "+d"]);
  expect(tones(rows)[4]).toEqual(["dim"]);
});

test("a write shows all its content added, numbered from one", () => {
  const rows = detailBody(call("Write", { file_path: "a.py", content: "x\ny\n" }, "Created."));

  expect(texts(rows)).toEqual(["a.py", "—", "1 +x", "2 +y", "—", "Created."]);
  expect(tones(rows)[2]).toEqual(["dim", "added"]);
});

test("an empty write notes dimly that no lines changed", () => {
  const rows = detailBody(call("Write", { file_path: "a.py", content: "" }));

  expect(texts(rows).slice(0, 3)).toEqual(["a.py", "—", "no lines changed"]);
  expect(tones(rows)[2]).toEqual(["dim"]);
});

test("an edit found in its result numbers its new lines dimly", () => {
  const output = "The file a.py has been updated.\n     7→x = 2";
  const edit = call(
    "Edit",
    { file_path: "a.py", old_string: "x = 1", new_string: "x = 2" },
    output,
  );

  expect(texts(detailBody(edit)).slice(2, 4)).toEqual(["  -x = 1", "7 +x = 2"]);
});

test("a long diff is capped", () => {
  const rows = detailBody(call("Write", { file_path: "a.py", content: lines(250) }, "", {}));

  expect(texts(rows)).toContain("… 50 lines omitted · y copies all …");
  expect(rows.length).toBe(2 + 201 + 1);
});

test("diff text keeps a line holding a form feed whole", () => {
  expect(texts(diffText("+a\fb"))).toEqual(["+a\fb"]);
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

test.each([
  [200, 20, "covering"],
  [390, 20, "covering"],
  [400, 20, "below"],
  [600, 20, "below"],
] as const)("an area %ipx high in lines %ipx high fits the pane %s", (height, lineHeight, fit) => {
  expect(fitDetail(height, lineHeight)).toBe(fit);
});
