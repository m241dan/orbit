/** Reading a batch file and its repository list, as `tests/test_batch_files.py` reads them. */

import {
  type BatchFileError,
  classifyEntry,
  type EntryKind,
  findSpecProblems,
  parseBatchFile,
  parseRepositoryEntries,
  parseReposPath,
  type ReadSpec,
} from "./batchFile";

/** Text that makes smol-toml fail as no TOML does, with an error of its own. */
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
const STAGE = { title: "Analyse", goal: "Survey it.", done: "Surveyed.", handoff: null };

/** The messages of `result`, which must refuse a batch that's TOML. */
function messages(result: ReadSpec | string | BatchFileError): readonly string[] {
  if (typeof result === "string" || !("problems" in result)) {
    throw new Error("Not refused.");
  }
  expect(result.kind).toBe("invalid");
  return result.problems;
}

/** A spec named `sweep` over `/code/one`, with `fields` in place of its own. */
function makeSpec(fields: Partial<ReadSpec>): ReadSpec {
  return { name: "sweep", repos: ["/code/one"], parallel: 4, hub: null, stages: [], ...fields };
}

test("parsing the example gives the spec Python's parse_batch_file gives, without blank lines and comments", () => {
  expect(parseBatchFile(EXAMPLE, REPOS)).toEqual({
    name: "bug-sweep",
    repos: ["/code/one", "/code/two"],
    parallel: 4,
    hub: "/home/me/code/findings",
    stages: [
      {
        title: "Analyse",
        goal: "Survey the repository: its languages, build, tests, and risky areas.",
        done: "A docs bundle describes the code and how it's checked.",
        handoff: "Add {repo} to the shared bundle from this summary: {summary}",
      },
    ],
  });
});

test("parsing takes parallel as pydantic's lax mode does", () => {
  const parsed = (value: string) =>
    parseBatchFile(
      EXAMPLE.replace('repos = "repos.txt"', `repos = "repos.txt"\nparallel = ${value}`),
      REPOS,
    );

  expect(parsed('" 3 "')).toMatchObject({ parallel: 3 });
  expect(parsed('"2.0"')).toMatchObject({ parallel: 2 });
  expect(parsed("2.0")).toMatchObject({ parallel: 2 });
  expect(parsed("true")).toMatchObject({ parallel: 1 });
});

test.each([
  [
    "a stage without done, naming it",
    EXAMPLE.replace('done = "A docs bundle describes the code and how it\'s checked."\n', ""),
    REPOS,
    ["Stage Analyse has no done; say when its goal is met."],
  ],
  [
    "a handoff without a hub",
    EXAMPLE.replace('hub = "/home/me/code/findings"\n', ""),
    REPOS,
    ["Stage Analyse has a handoff, but the batch has no hub to hand it to."],
  ],
  [
    "a batch without stages",
    EXAMPLE.split("[[stages]]")[0] ?? "",
    REPOS,
    ["The batch has no stages; add at least one [[stages]] table."],
  ],
  [
    "an empty repository list",
    EXAMPLE,
    "# only a comment\n\n",
    ["The repository list is empty; add a path or URL per line."],
  ],
  [
    "the hub in the repository list",
    EXAMPLE,
    "/code/one\n/home/me/code/findings/\n",
    ["The hub /home/me/code/findings/ is in the repository list."],
  ],
  [
    "an unknown handoff placeholder, naming it",
    EXAMPLE.replace("{summary}", "{summary} on {branch}"),
    REPOS,
    ["Stage Analyse's handoff uses {branch}; it may use {repo}, {path} and {summary}."],
  ],
  [
    "each unknown placeholder once, named up to its conversion or format",
    EXAMPLE.replace("{summary}", "{a.b} {c[0]} {d!r} {e:{w}} {a.b} {}"),
    REPOS,
    ["a.b", "c[0]", "d", "e"].map(
      (field) =>
        `Stage Analyse's handoff uses {${field}}; it may use {repo}, {path} and {summary}.`,
    ),
  ],
  [
    "a handoff brace that doesn't pair",
    EXAMPLE.replace("{summary}", "{summary"),
    REPOS,
    ["Stage Analyse's handoff has a brace that doesn't pair; write {{ or }} for a brace itself."],
  ],
  [
    "a handoff closing brace alone",
    EXAMPLE.replace("{summary}", "{summary}}"),
    REPOS,
    ["Stage Analyse's handoff has a brace that doesn't pair; write {{ or }} for a brace itself."],
  ],
  [
    "invalid fields, saying where",
    EXAMPLE.replace('repos = "repos.txt"', 'repos = "repos.txt"\nparallel = 0\ncolour = 1'),
    REPOS,
    [
      "parallel: Input should be greater than or equal to 1",
      "colour: Extra inputs are not permitted",
    ],
  ],
  ["a document without a name", "", REPOS, ["name: Field required"]],
  [
    "fields of the wrong types",
    'name = 1\nhub = 2\nparallel = 2.5\n[[stages]]\ntitle = ""\ngoal = 2\ndone = 1\nhandoff = 2\nextra = 1\n',
    REPOS,
    [
      "name: Input should be a valid string",
      "parallel: Input should be a valid integer, got a number with a fractional part",
      "hub: Input should be a valid string",
      "stages.0.title: String should have at least 1 character",
      "stages.0.goal: Input should be a valid string",
      "stages.0.done: Input should be a valid string",
      "stages.0.handoff: Input should be a valid string",
      "stages.0.extra: Extra inputs are not permitted",
    ],
  ],
  [
    "a stage missing its title and goal",
    'name = "x"\n[[stages]]\n',
    REPOS,
    ["stages.0.title: Field required", "stages.0.goal: Field required"],
  ],
  [
    "stages that aren't a list",
    'name = "x"\nstages = 3\n',
    REPOS,
    ["stages: Input should be a valid tuple"],
  ],
  [
    "a stage that isn't a table",
    'name = "x"\nstages = [1, 1979-05-27]\n',
    REPOS,
    [
      "stages.0: Input should be a valid dictionary or instance of StageSpec",
      "stages.1: Input should be a valid dictionary or instance of StageSpec",
    ],
  ],
  ...[
    ['"x"', "Input should be a valid integer, unable to parse string as an integer"],
    ["inf", "Input should be a finite number"],
    ["nan", "Input should be a finite number"],
    ["[1]", "Input should be a valid integer"],
  ].map(([value, message]) => [
    `parallel = ${value}`,
    EXAMPLE.replace('repos = "repos.txt"', `repos = "repos.txt"\nparallel = ${value}`),
    REPOS,
    [`parallel: ${message}`],
  ]),
] as [string, string, string, string[]][])("parsing refuses %s", (_, text, repos, expected) => {
  expect(messages(parseBatchFile(text, repos))).toEqual(expected);
});

test("parsing leaves a relative hub and entries to the path check", () => {
  const text = EXAMPLE.replace('"/home/me/code/findings"', '"findings"');

  expect(parseBatchFile(text, "findings\n")).toMatchObject({
    hub: "findings",
    repos: ["findings"],
  });
});

test("parsing accepts doubled braces and every placeholder in a handoff", () => {
  const text = EXAMPLE.replace("{summary}", "{summary} {path} {{literal}}");

  expect(parseBatchFile(text, REPOS)).toMatchObject({ name: "bug-sweep" });
});

test("parsing says a batch file that isn't TOML isn't TOML, saying where", () => {
  const result = parseBatchFile("name = ", REPOS);

  expect(result).toEqual({
    kind: "not_toml",
    problems: ["The batch file isn't TOML: invalid value (at line 1, column 8)"],
  });
});

test("parsing reads the lines of a list with any line ending", () => {
  expect(parseRepositoryEntries("  /a  \r\n#x\r/b\n\n")).toEqual(["/a", "/b"]);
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

test("spec problems refuse a URL orbit can't clone", () => {
  const problems = findSpecProblems(
    makeSpec({ repos: ["http://example.com/a.git", "https://example.com/b.git"], stages: [STAGE] }),
  );

  expect(problems).toEqual([
    "http://example.com/a.git isn't a URL orbit can clone; use https://, ssh://, file:// or user@host:path.",
  ]);
});

test("spec problems find each stage's", () => {
  expect(findSpecProblems(makeSpec({ stages: [{ ...STAGE, done: " ", handoff: "{x}" }] }))).toEqual(
    [
      "Stage Analyse has no done; say when its goal is met.",
      "Stage Analyse has a handoff, but the batch has no hub to hand it to.",
      "Stage Analyse's handoff uses {x}; it may use {repo}, {path} and {summary}.",
    ],
  );
});

test("spec problems find nothing wrong with a sound spec", () => {
  expect(findSpecProblems(makeSpec({ stages: [STAGE] }))).toEqual([]);
});

test.each<[string, EntryKind]>([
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
