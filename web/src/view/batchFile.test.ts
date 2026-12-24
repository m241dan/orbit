import { classifyEntry, parseBatchFile, parseReposPath } from "./batchFile";

const BREAKING = "breaks the parser";

vi.mock("smol-toml", async (importActual) => {
  const actual = await importActual<typeof import("smol-toml")>();
  const parse = (text: string) => {
    if (text === BREAKING) {
      throw new TypeError("broken");
    }
    return actual.parse(text);
  };
  return { ...actual, parse };
});

const EXAMPLE = `name = "bug-sweep"
repos = "repos.txt"
hub = "/home/me/code/findings"

[[stages]]
title = "Analyse"
goal = "Survey the repository: its languages, build, tests, and risky areas."
done = "A docs bundle describes the code and how it's checked."
handoff = "Add {repo} to the shared bundle from this summary: {summary}"
`;
const REPOS = "/code/one\n\n# a comment\n/code/two\n";

function messages(
  result: ReturnType<typeof parseReposPath> | ReturnType<typeof parseBatchFile>,
): readonly string[] {
  if (typeof result === "string" || result.kind === "read") {
    throw new Error("Not refused.");
  }
  expect(result.kind).toBe("invalid");
  return result.problems;
}

test("parsing the example gives its table, with repos the list's entries but blank lines and comments", () => {
  expect(parseBatchFile(EXAMPLE, REPOS)).toEqual({
    kind: "read",
    table: {
      name: "bug-sweep",
      repos: ["/code/one", "/code/two"],
      hub: "/home/me/code/findings",
      stages: [
        {
          title: "Analyse",
          goal: "Survey the repository: its languages, build, tests, and risky areas.",
          done: "A docs bundle describes the code and how it's checked.",
          handoff: "Add {repo} to the shared bundle from this summary: {summary}",
        },
      ],
    },
  });
});

test("parsing fills in nothing the file leaves out", () => {
  const text = 'name = "x"\nrepos = "repos.txt"\n[[stages]]\ntitle = "Map"\ngoal = "Map it."\n';

  expect(parseBatchFile(text, REPOS)).toEqual({
    kind: "read",
    table: {
      name: "x",
      repos: ["/code/one", "/code/two"],
      stages: [{ title: "Map", goal: "Map it." }],
    },
  });
});

test("parsing reads a file using every field of the batch and its stages", () => {
  const text = [
    'name = "x"',
    'repos = "repos.txt"',
    "parallel = 2",
    'hub = "/code/hub"',
    "[[stages]]",
    'title = "Map"',
    'goal = "Map it."',
    'done = "Mapped."',
    'handoff = "{repo}"',
    "",
  ].join("\n");

  expect(parseBatchFile(text, REPOS)).toEqual({
    kind: "read",
    table: {
      name: "x",
      repos: ["/code/one", "/code/two"],
      parallel: 2,
      hub: "/code/hub",
      stages: [{ title: "Map", goal: "Map it.", done: "Mapped.", handoff: "{repo}" }],
    },
  });
});

test("parsing leaves fields of the wrong types and broken rules to the server", () => {
  const text = 'name = 1\nparallel = 1.5\nstages = [1, { title = "" }]\n';

  expect(parseBatchFile(text, "")).toEqual({
    kind: "read",
    table: { name: 1, parallel: 1.5, stages: [1, { title: "" }], repos: [] },
  });
});

test.each([
  [
    "an unknown key at the top",
    EXAMPLE.replace('repos = "repos.txt"', 'repos = "repos.txt"\ncolour = 1'),
    ["colour: Extra inputs are not permitted"],
  ],
  [
    "an unknown key in a stage, saying which",
    `${EXAMPLE}\n[[stages]]\ntitle = "Fix"\ngoal = "Fix it."\nhandof = "x"\n`,
    ["stages.1.handof: Extra inputs are not permitted"],
  ],
  [
    "each unknown key, the top's first",
    "stages = [{ extra = 1 }]\nwho = 2\n",
    ["who: Extra inputs are not permitted", "stages.0.extra: Extra inputs are not permitted"],
  ],
] as [string, string, string[]][])("parsing refuses %s", (_, text, expected) => {
  expect(messages(parseBatchFile(text, REPOS))).toEqual(expected);
});

test("parsing says a batch file that isn't TOML isn't TOML, saying where", () => {
  const result = parseBatchFile("name = ", REPOS);

  expect(result).toEqual({
    kind: "not_toml",
    problems: ["The batch file isn't TOML: invalid value (at line 1, column 8)"],
  });
});

test("parsing reads the lines of a list with any line ending", () => {
  expect(parseBatchFile('name = "x"', "  /a  \r\n#x\r/b\n\n")).toEqual({
    kind: "read",
    table: { name: "x", repos: ["/a", "/b"] },
  });
});

test("the repos path is the list the batch file names", () => {
  expect(parseReposPath(EXAMPLE)).toBe("repos.txt");
});

test.each([['name = "x"'], ['repos = ""'], ["repos = 1"]])(
  "the repos path of %s is refused",
  (text) => {
    expect(messages(parseReposPath(text))).toEqual([
      "repos must name the repository list file, such as repos.txt.",
    ]);
  },
);

test("the repos path of a file that isn't TOML says so", () => {
  expect(parseReposPath("[")).toMatchObject({ kind: "not_toml" });
});

test.each<[string, ReturnType<typeof classifyEntry>]>([
  ["https://example.com/a.git", "clone_url"],
  ["git@example.com:team/a.git", "clone_url"],
  ["ftp://x", "other_scheme"],
  ["../a", "path"],
  ["dir/x://y", "path"],
])("classifying %s gives %s", (entry, kind) => {
  expect(classifyEntry(entry)).toBe(kind);
});

test("an error of the parser's own, not TOML's, isn't taken for a refusal", () => {
  expect(() => parseBatchFile(BREAKING, REPOS)).toThrow(TypeError);
});
