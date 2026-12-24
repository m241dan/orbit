import type { BatchTable } from "./batchFile";
import {
  type ChosenFile,
  keepChosen,
  readChosen,
  startCommand,
  wordChosen,
  wordUpdated,
} from "./batchStart";

const BATCH = `name = "bug-sweep"
repos = "lists/repos.txt"

[[stages]]
title = "Map"
goal = "Map it."
done = "Mapped."
`;
const BATCH_FILE: ChosenFile = { name: "sweep.toml", text: BATCH };

function list(...entries: string[]): ChosenFile {
  return { name: "repos.txt", text: `${entries.join("\n")}\n` };
}

function makeSpec(...repos: string[]): BatchTable {
  return {
    name: "bug-sweep",
    repos,
    stages: [{ title: "Map", goal: "Map it.", done: "Mapped." }],
  };
}

test("nothing chosen gives nothing", () => {
  expect(readChosen([])).toEqual({ kind: "nothing" });
});

test("a batch file and its list give the spec, the list matched by the name repos gives", () => {
  expect(readChosen([list("/srv/app", "https://github.com/x/y"), BATCH_FILE])).toEqual({
    kind: "ready",
    spec: makeSpec("/srv/app", "https://github.com/x/y"),
  });
});

test("a batch file without its list asks for the list by its name", () => {
  expect(readChosen([BATCH_FILE])).toEqual({ kind: "missing", name: "repos.txt" });
  expect(readChosen([BATCH_FILE, { name: "other.txt", text: "/srv/app\n" }])).toEqual({
    kind: "missing",
    name: "repos.txt",
  });
});

test("without a .toml file, the first chosen is taken for the batch file", () => {
  expect(readChosen([{ name: "sweep", text: BATCH }, list("/srv/app")])).toMatchObject({
    kind: "ready",
  });
  expect(readChosen([{ name: "sweep", text: BATCH }])).toEqual({
    kind: "missing",
    name: "repos.txt",
  });
});

test("a batch file not ending in .toml is the batch file when its list is chosen after it", () => {
  const batchFile = { name: "sweep.batch", text: BATCH };

  expect(readChosen(keepChosen([batchFile], [list("/srv/a")]))).toEqual({
    kind: "ready",
    spec: makeSpec("/srv/a"),
  });
});

test("a batch file not ending in .toml is the batch file when its list comes first", () => {
  expect(readChosen([list("/srv/a"), { name: "sweep.batch", text: BATCH }])).toMatchObject({
    kind: "ready",
  });
});

test("a file named as another's repository list is not taken for the batch file", () => {
  const other = { name: "other.batch", text: 'name = "x"\nrepos = "sweep.batch"\n' };

  const read = readChosen([{ name: "sweep.batch", text: BATCH }, other]);

  expect(read).toMatchObject({ kind: "refused", error: { kind: "invalid" } });
  expect(read.kind === "refused" && read.error.problems[0]).toBe(
    'name = "bug-sweep": give an absolute path on the server\'s host or a URL',
  );
});

test("files that name each other as their lists leave the first for the batch file", () => {
  const first = { name: "a.batch", text: 'name = "x"\nrepos = "b.batch"\n' };
  const second = { name: "b.batch", text: 'name = "y"\nrepos = "a.batch"\n' };

  expect(readChosen([first, second])).toMatchObject({ kind: "refused" });
});

test("a single file that isn't TOML is refused as the batch file", () => {
  expect(readChosen([{ name: "sweep.batch", text: "[" }])).toMatchObject({
    kind: "refused",
    error: { kind: "not_toml" },
  });
});

test.each([
  ["../app", "../app: give an absolute path on the server's host or a URL"],
  ["~/app", "~/app: give an absolute path on the server's host or a URL"],
  ["app", "app: give an absolute path on the server's host or a URL"],
])("the entry %s is refused, as the browser's files carry no server path", (entry, message) => {
  expect(readChosen([BATCH_FILE, list("/srv/app", entry)])).toEqual({
    kind: "refused",
    error: { kind: "invalid", problems: [message] },
  });
});

test("absolute paths and URLs go as they are", () => {
  const entries = ["/srv/app", "https://github.com/x/y", "git@h:o/z.git"];

  expect(readChosen([BATCH_FILE, list(...entries)])).toEqual({
    kind: "ready",
    spec: makeSpec(...entries),
  });
});

test("a batch file that isn't TOML, or names no list, is refused", () => {
  expect(readChosen([{ name: "sweep.toml", text: "[" }])).toMatchObject({
    kind: "refused",
    error: { kind: "not_toml" },
  });
  expect(readChosen([{ name: "sweep.toml", text: 'name = "x"' }])).toEqual({
    kind: "refused",
    error: {
      kind: "invalid",
      problems: ["repos must name the repository list file, such as repos.txt."],
    },
  });
});

test("a batch file with a key a batch file doesn't have is refused for it", () => {
  const text = BATCH.replace('done = "Mapped."', 'done = "Mapped."\nhandof = "x"');

  expect(readChosen([{ name: "sweep.toml", text }, list("/srv/app")])).toEqual({
    kind: "refused",
    error: { kind: "invalid", problems: ["stages.0.handof: Extra inputs are not permitted"] },
  });
});

test("a batch file breaking the server's rules is ready, for the server to refuse", () => {
  const text = 'repos = "repos.txt"\nparallel = 0\n';

  expect(readChosen([{ name: "sweep.toml", text }, list("/srv/app")])).toEqual({
    kind: "ready",
    spec: { repos: ["/srv/app"], parallel: 0 },
  });
});

test("files chosen later take the place of those of their names, first", () => {
  const fixed = list("/srv/fixed");

  expect(keepChosen([BATCH_FILE, list("../app")], [fixed])).toEqual([fixed, BATCH_FILE]);
});

test("the dialog says what the files give", () => {
  expect(wordChosen({ kind: "nothing" })).toBe(
    "Choose the batch file and the repository list it names, together, or drop them here.",
  );
  expect(wordChosen({ kind: "missing", name: "repos.txt" })).toBe(
    "The batch file names its repository list repos.txt; choose it too.",
  );
  expect(wordChosen({ kind: "refused", error: { kind: "invalid", problems: ["a", "b"] } })).toBe(
    "error: a\nerror: b",
  );
  expect(wordChosen({ kind: "ready", spec: makeSpec("/srv/app") })).toBe(
    "Batch bug-sweep: 1 repository, 1 stage.",
  );
});

test("refusals are worded as orbit batch check words them", () => {
  const error = { kind: "not_toml", problems: ["The batch file isn't TOML: x"] } as const;

  expect(wordChosen({ kind: "refused", error })).toBe("error: The batch file isn't TOML: x");
});

test("a batch checked counts its repositories and stages", () => {
  expect(wordChosen({ kind: "ready", spec: { ...makeSpec("/a", "/b"), stages: [] } })).toBe(
    "Batch bug-sweep: 2 repositories, 0 stages.",
  );
});

test("a batch without a name for a string is counted without one", () => {
  expect(wordChosen({ kind: "ready", spec: { ...makeSpec("/a"), name: 1 } })).toBe(
    "1 repository, 1 stage.",
  );
});

test("stages that aren't a list count none", () => {
  expect(wordChosen({ kind: "ready", spec: { name: "x", repos: ["/a"], stages: 3 } })).toBe(
    "Batch x: 1 repository, 0 stages.",
  );
  expect(wordChosen({ kind: "ready", spec: { repos: [] } })).toBe("0 repositories, 0 stages.");
});

test("an update says what it added, dropped and kept, as orbit batch start does", () => {
  expect(wordUpdated("bug-sweep", { added: 1, dropped: 2, kept: 3 })).toBe(
    "Updated batch bug-sweep: 1 added, 2 dropped, 3 kept though removed (already started).",
  );
});

test("starting sends StartBatch with the table as it is", () => {
  expect(startCommand(makeSpec("/srv/app"))).toEqual({
    type: "start_batch",
    spec: makeSpec("/srv/app"),
  });
});
