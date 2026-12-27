import type { FindingState, TaskState } from "../protocol";
import {
  countReviewGroups,
  findGroupDisclosure,
  findGroupStatus,
  followGroupMark,
  type GroupOpening,
  listGroupFindings,
  listReviewGroups,
  type ReviewGroup,
  toggleGroupDisclosure,
  wordFindingMeta,
  wordGroupDisclosure,
  wordReviewGroup,
} from "./reviews";
import type { ListedRow, TaskStatus } from "./tasks";
import { listRows } from "./taskTabs";

const CONTEXT = { agents: [], waits: [], waitingToMerge: [], mappedSkills: [], tasks: [] };

function review(
  id: string,
  origin: string | undefined,
  status: TaskStatus = "pending",
  fixes?: string,
): TaskState {
  return {
    id,
    status,
    queued_as: "review",
    task: { prompt: `Review ${id}` },
    ...(origin === undefined ? {} : { origin }),
    ...(fixes === undefined ? {} : { fixes }),
  };
}

function rows(...tasks: TaskState[]): ListedRow[] {
  return listRows(tasks, CONTEXT);
}

function groupTasks(...tasks: TaskState[]): ReviewGroup[] {
  return listReviewGroups(rows(...tasks), tasks);
}

function describeGroups(groups: readonly ReviewGroup[]) {
  return groups.map(({ origin, rows, count, running, state }) => ({
    origin,
    ids: rows.map((row) => row.id),
    count,
    running,
    state,
  }));
}

test.each<[string, TaskState[], ReturnType<typeof describeGroups>]>([
  [
    "two fit-review tasks and one merge-pass give two groups of 2 and 1",
    [review("1", "fit-review"), review("2", "fit-review"), review("3", "merge-pass")],
    [
      { origin: "merge-pass", ids: ["3"], count: 1, running: 0, state: "pending" },
      { origin: "fit-review", ids: ["1", "2"], count: 2, running: 0, state: "pending" },
    ],
  ],
  [
    "one running and one verifying among six count as two running",
    [
      review("1", "bugs-review", "running"),
      review("2", "bugs-review", "verifying"),
      review("3", "bugs-review", "completed"),
      review("4", "bugs-review", "gave_up"),
      review("5", "bugs-review"),
      review("6", "bugs-review"),
    ],
    [
      {
        origin: "bugs-review",
        ids: ["1", "2", "3", "4", "5", "6"],
        count: 6,
        running: 2,
        state: "running",
      },
    ],
  ],
  [
    "all completed is done",
    [review("1", "fit-review", "completed"), review("2", "fit-review", "completed")],
    [{ origin: "fit-review", ids: ["1", "2"], count: 2, running: 0, state: "done" }],
  ],
  [
    "one that gave up fails the group",
    [review("1", "fit-review", "completed"), review("2", "fit-review", "gave_up")],
    [{ origin: "fit-review", ids: ["1", "2"], count: 2, running: 0, state: "failed" }],
  ],
  [
    "one that errored fails the group",
    [review("1", "fit-review", "error"), review("2", "fit-review")],
    [{ origin: "fit-review", ids: ["1", "2"], count: 2, running: 0, state: "failed" }],
  ],
  [
    "a completed and a pending one are waiting",
    [review("1", "fit-review", "completed"), review("2", "fit-review")],
    [{ origin: "fit-review", ids: ["1", "2"], count: 2, running: 0, state: "pending" }],
  ],
  [
    "a row without origin groups as review",
    [review("1", undefined), review("2", "review")],
    [{ origin: "review", ids: ["1", "2"], count: 2, running: 0, state: "pending" }],
  ],
  [
    "the group with the newest task comes first",
    [review("1", "fit-review"), review("2", "merge-pass"), review("3", "fit-review")],
    [
      { origin: "fit-review", ids: ["1", "3"], count: 2, running: 0, state: "pending" },
      { origin: "merge-pass", ids: ["2"], count: 1, running: 0, state: "pending" },
    ],
  ],
  ["no rows give no groups", [], []],
])("%s", (_name, tasks, expected) => {
  expect(describeGroups(groupTasks(...tasks))).toEqual(expected);
});

test("a fix indents under the task it fixes only in that task's group", () => {
  const groups = groupTasks(
    review("1", "fit-review"),
    review("2", "fit-review", "pending", "1"),
    review("3", "merge-pass", "pending", "1"),
  );

  expect(groups.map((group) => group.rows.map((row) => row.fix))).toEqual([[false], [false, true]]);
});

test.each<[string, string]>([
  ["fit-review", "Fit review"],
  ["merge-pass", "Merge pass"],
  ["super-fix-review", "Super fix review"],
  ["review", "Review"],
])("wordReviewGroup words the origin %s as %s", (origin, title) => {
  const [group] = groupTasks(review("1", origin));

  expect(wordReviewGroup(group as ReviewGroup).title).toBe(title);
});

test.each<[string, TaskStatus[], string]>([
  [
    "two running of six",
    ["running", "verifying", "pending", "pending", "pending", "pending"],
    "2 of 6 running",
  ],
  ["all done", ["completed", "completed"], "done"],
  ["one failed", ["completed", "gave_up"], "failed"],
  ["none started", ["pending", "completed"], "waiting"],
])("wordReviewGroup words a group with %s", (_name, statuses, state) => {
  const [group] = groupTasks(
    ...statuses.map((status, index) => review(`${index}`, "fit-review", status)),
  );

  expect(wordReviewGroup(group as ReviewGroup).state).toBe(state);
});

test.each<[TaskStatus, ReviewGroup["state"], string]>([
  ["running", "running", "running"],
  ["error", "failed", "failed"],
  ["cancelled", "failed", "failed"],
  ["unverified", "failed", "failed"],
  ["completed", "done", "completed"],
  ["pending", "pending", "pending"],
])("a group of a task %s is %s, its icon %s", (status, state, icon) => {
  const [group] = groupTasks(review("1", "fit-review", status));

  expect(group?.state).toBe(state);
  expect(findGroupStatus(group as ReviewGroup)).toBe(icon);
});

function makeLens(
  id: string,
  role: string,
  status: TaskStatus,
  reviewed: string[],
  findings?: FindingState[],
): TaskState {
  const origin = `${role.split("-")[0]}-review`;
  return {
    ...review(id, origin, status),
    task: { prompt: `Review ${id}`, role },
    reviewed,
    findings: findings ?? [],
  };
}

function makeMergePass(id: string, status: TaskStatus, reviewed: string[]): TaskState {
  return { ...review(id, "merge-pass", status), reviewed };
}

function makeProver(id: string, status: TaskStatus, reviewed: string[]): TaskState {
  return {
    ...review(id, "prove", status),
    task: { prompt: `Prove ${id}`, role: "prover" },
    reviewed,
  };
}

const ROLES = [
  "fit-reviewer",
  "bugs-reviewer",
  "tests-reviewer",
  "logic-reviewer",
  "security-reviewer",
  "performance-reviewer",
];

function makeSixLenses(first: number, reviewed: string[], statuses: TaskStatus[]): TaskState[] {
  return ROLES.map((role, index) =>
    makeLens(`${first + index}`, role, statuses[index] ?? "completed", reviewed),
  );
}

function describeKeys(groups: readonly ReviewGroup[]) {
  return groups.map(({ key, rows }) => ({ key, ids: rows.map((row) => row.id) }));
}

test.each<[string, TaskState[], ReturnType<typeof describeKeys>]>([
  [
    "six lens tasks and a merge pass reviewing #7 form one group",
    [...makeSixLenses(10, ["7"], []), makeMergePass("16", "pending", ["7"])],
    [{ key: "reviewed:7", ids: ["10", "11", "12", "13", "14", "15", "16"] }],
  ],
  [
    "tasks reviewing #6 and #7 form another group, the newest first",
    [
      makeLens("10", "fit-reviewer", "pending", ["7"]),
      makeLens("11", "fit-reviewer", "pending", ["6", "7"]),
    ],
    [
      { key: "reviewed:6,7", ids: ["11"] },
      { key: "reviewed:7", ids: ["10"] },
    ],
  ],
  [
    "a super review reviewing none groups by origin",
    [
      { ...review("1", "super-review"), reviewed: [] },
      makeLens("2", "fit-reviewer", "pending", ["7"]),
    ],
    [
      { key: "reviewed:7", ids: ["2"] },
      { key: "origin:super-review", ids: ["1"] },
    ],
  ],
  [
    "a review from before the upgrade, naming no reviewed, groups by origin",
    [review("1", "fit-review"), makeLens("2", "fit-reviewer", "pending", ["7"])],
    [
      { key: "reviewed:7", ids: ["2"] },
      { key: "origin:fit-review", ids: ["1"] },
    ],
  ],
])("%s", (_name, tasks, expected) => {
  expect(describeKeys(groupTasks(...tasks))).toEqual(expected);
});

test.each<[string, TaskState[], string]>([
  [
    "two of six running",
    makeSixLenses(10, ["7"], ["running", "verifying", "pending", "pending"]),
    "2 of 6 running",
  ],
  ["every lens clean and no merge pass", makeSixLenses(10, ["7"], []), "clean · no merge pass"],
  [
    "a completed lens naming no findings, as older peers' don't",
    [{ ...review("10", "fit-review", "completed"), reviewed: ["7"] }],
    "clean · no merge pass",
  ],
  [
    "the merge pass running",
    [...makeSixLenses(10, ["7"], []), makeMergePass("16", "running", ["7"])],
    "merge pass running",
  ],
  [
    "the merge pass completed",
    [...makeSixLenses(10, ["7"], []), makeMergePass("16", "completed", ["7"])],
    "merge pass done",
  ],
  ["a lens failed and nothing runs", makeSixLenses(10, ["7"], ["gave_up"]), "failed"],
  ["a lens cancelled and nothing runs", makeSixLenses(10, ["7"], ["cancelled"]), "failed"],
  ["a lens unverified and nothing runs", makeSixLenses(10, ["7"], ["unverified"]), "failed"],
  [
    "the merge pass cancelled",
    [...makeSixLenses(10, ["7"], []), makeMergePass("16", "cancelled", ["7"])],
    "failed",
  ],
  [
    "a lens with findings and the merge pass waiting",
    [
      makeLens("10", "fit-reviewer", "completed", ["7"], [makeFinding({ id: "F1" })]),
      makeMergePass("11", "pending", ["7"]),
    ],
    "waiting",
  ],
  [
    "a lens with findings and no merge pass yet",
    [makeLens("10", "fit-reviewer", "completed", ["7"], [makeFinding({ id: "F1" })])],
    "done",
  ],
  [
    "two of six lenses running beside two provers, counting the lenses alone",
    [
      ...makeSixLenses(10, ["7"], ["running", "running"]),
      makeProver("16", "running", ["7"]),
      makeProver("17", "pending", ["7"]),
    ],
    "2 of 6 running",
  ],
  [
    "the lenses done and a prover running",
    [
      makeLens("10", "fit-reviewer", "completed", ["7"], [makeFinding({ id: "F1" })]),
      makeProver("11", "completed", ["7"]),
      makeProver("12", "running", ["7"]),
    ],
    "provers running",
  ],
  [
    "the provers done and the merge pass running",
    [
      makeLens("10", "fit-reviewer", "completed", ["7"], [makeFinding({ id: "F1" })]),
      makeProver("11", "completed", ["7"]),
      makeMergePass("12", "running", ["7"]),
    ],
    "merge pass running",
  ],
])("wordReviewGroup words a reviewed group with %s", (_name, tasks, state) => {
  const [group] = groupTasks(...tasks);

  expect(wordReviewGroup(group as ReviewGroup).state).toBe(state);
});

test.each<TaskStatus>(["cancelled", "unverified"])(
  "a reviewed group with a lens %s and the rest completed is failed, its icon failed",
  (status) => {
    const [group] = groupTasks(...makeSixLenses(10, ["7"], [status]));

    expect(group?.state).toBe("failed");
    expect(findGroupStatus(group as ReviewGroup)).toBe("failed");
  },
);

test("a group reviewing one landed task is headed by it and its short commit", () => {
  const landed: TaskState = { id: "7", task: { prompt: "Limit" }, commit: "8e41c2a9f0b1d2" };
  const [group] = groupTasks(landed, ...makeSixLenses(10, ["7"], []));

  expect(wordReviewGroup(group as ReviewGroup)).toMatchObject({
    title: "Review of #7",
    commit: "8e41c2a",
  });
});

test("a group reviewing several tasks names them all and no commit", () => {
  const landed: TaskState = { id: "7", task: { prompt: "Limit" }, commit: "8e41c2a9f0b1d2" };
  const [group] = groupTasks(landed, makeLens("10", "fit-reviewer", "pending", ["6", "7"]));

  expect(wordReviewGroup(group as ReviewGroup)).toMatchObject({
    title: "Review of #6, #7",
    commit: "",
  });
});

test("a group reviewing a task not yet landed shows no commit", () => {
  const [group] = groupTasks(makeLens("10", "fit-reviewer", "pending", ["7"]));

  expect(wordReviewGroup(group as ReviewGroup).commit).toBe("");
});

test("a reviewed group's strip is its first reviewed task's, and an origin group has none", () => {
  const [reviewed, origin] = groupTasks(
    review("1", "super-review"),
    ...makeSixLenses(10, ["7"], ["running"]),
  );

  expect(reviewed?.strip?.squares.map((square) => square.look)).toEqual([
    "run",
    "ok",
    "ok",
    "ok",
    "ok",
    "ok",
  ]);
  expect(origin?.strip).toBeNull();
});

function makeFinding(fields: Partial<FindingState>): FindingState {
  return { id: "F1", title: "Bucket refills backwards", lens: "security-reviewer", ...fields };
}

test.each<[string, Partial<FindingState>, string]>([
  ["filed into 14", { outcome: "filed", task: "14" }, "filed as #14"],
  ["merged into 15", { outcome: "merged", task: "15" }, "merged into #15"],
  [
    "dismissed with a reason",
    { outcome: "dismissed", reason: "covered by task 12" },
    "dismissed: covered by task 12",
  ],
  ["dismissed without a reason", { outcome: "dismissed" }, "dismissed"],
  ["undecided", { outcome: "undecided" }, "undecided"],
  ["naming no outcome", {}, "undecided"],
  ["unanswered", { outcome: "unanswered" }, "unanswered"],
  ["fixed", { outcome: "fixed" }, "fixed"],
  ["given up", { outcome: "given_up" }, "given up"],
  [
    "verified with a reason",
    { outcome: "verified", reason: "root cause fixed" },
    "verified: root cause fixed",
  ],
  ["verified without a reason", { outcome: "verified" }, "verified"],
  [
    "reopened with a reason",
    { outcome: "reopened", reason: "still fails on empty input" },
    "reopened: still fails on empty input",
  ],
  ["reopened without a reason", { outcome: "reopened" }, "reopened"],
  ["an outcome unknown to it", { outcome: "proven" }, "proven"],
])("listGroupFindings words a finding %s", (_name, fields, outcome) => {
  const [group] = groupTasks(
    makeLens("10", "security-reviewer", "completed", ["7"], [makeFinding(fields)]),
  );

  expect(listGroupFindings(group as ReviewGroup)[0]?.outcome).toBe(outcome);
});

test("listGroupFindings lists every review task's findings by id, with lens and blocking", () => {
  const [group] = groupTasks(
    makeLens(
      "10",
      "bugs-reviewer",
      "completed",
      ["7"],
      [
        makeFinding({ id: "F10", lens: "bugs-reviewer", title: "Off by one" }),
        makeFinding({ id: "F2", lens: "bugs-reviewer", title: "No boundary test" }),
      ],
    ),
    makeLens("11", "security-reviewer", "completed", ["7"], [makeFinding({ blocking: true })]),
  );

  expect(listGroupFindings(group as ReviewGroup)).toEqual([
    {
      id: "F1",
      title: "Bucket refills backwards",
      blocking: true,
      lens: "security",
      outcome: "undecided",
      proof: "",
    },
    {
      id: "F2",
      title: "No boundary test",
      blocking: false,
      lens: "bugs",
      outcome: "undecided",
      proof: "",
    },
    {
      id: "F10",
      title: "Off by one",
      blocking: false,
      lens: "bugs",
      outcome: "undecided",
      proof: "",
    },
  ]);
});

test.each<[string, string | null | undefined, string]>([
  ["proven", "proven", "proven"],
  ["unproven", "unproven", "unproven"],
  ["pending", "pending", "proving"],
  ["not applicable", "not_applicable", "not proved"],
  ["naming none", undefined, ""],
  ["null", null, ""],
  ["unknown to it", "disproved", "disproved"],
])("listGroupFindings words a finding's proof %s", (_name, proof, words) => {
  const [group] = groupTasks(
    makeLens(
      "10",
      "bugs-reviewer",
      "completed",
      ["7"],
      [makeFinding(proof === undefined ? {} : { proof })],
    ),
  );

  expect(listGroupFindings(group as ReviewGroup)[0]?.proof).toBe(words);
});

test.each<[string, string, string]>([
  ["with a proof", "proven", "bugs · filed as #14 · proven"],
  ["with none", "", "bugs · filed as #14"],
])("a finding's meta reads its lens, outcome and proof %s", (_name, proof, words) => {
  const finding = {
    id: "F1",
    title: "Off by one",
    blocking: false,
    lens: "bugs",
    outcome: "filed as #14",
    proof,
  };

  expect(wordFindingMeta(finding)).toBe(words);
});

test("listGroupFindings gives none for a group whose tasks name no findings", () => {
  const [group] = groupTasks(review("1", "super-review"));

  expect(listGroupFindings(group as ReviewGroup)).toEqual([]);
});

function groupOfTwo(status: TaskStatus): ReviewGroup {
  const [group] = groupTasks(
    review("1", "fit-review", "completed"),
    review("2", "fit-review", status),
  ) as [ReviewGroup];
  return group;
}

test.each<[string, GroupOpening["chosen"], GroupOpening["chosen"]]>([
  ["a group with nothing chosen", undefined, "closed"],
  ["a group the user opened", "open", "open"],
  ["a group the user closed", "closed", "closed"],
])("findGroupDisclosure: %s is %s", (_name, chosen, expected) => {
  expect(findGroupDisclosure({ chosen, marked: null })).toBe(expected);
});

test.each<[string, GroupOpening, string | null, GroupOpening]>([
  [
    "the highlight entering a closed group opens it",
    { chosen: "closed", marked: "9" },
    "2",
    { chosen: "open", marked: "2" },
  ],
  [
    "the highlight entering a group nothing set opens it",
    { chosen: undefined, marked: null },
    "1",
    { chosen: "open", marked: "1" },
  ],
  [
    "the highlight moving within a group closed around it opens it",
    { chosen: "closed", marked: "1" },
    "2",
    { chosen: "open", marked: "2" },
  ],
  [
    "the highlight leaving a group keeps what was chosen",
    { chosen: "open", marked: "2" },
    "9",
    { chosen: "open", marked: "9" },
  ],
  [
    "the highlight moving outside a group keeps nothing chosen",
    { chosen: undefined, marked: "8" },
    "9",
    { chosen: undefined, marked: "9" },
  ],
])("followGroupMark: %s", (_name, opening, marked, expected) => {
  expect(followGroupMark(groupOfTwo("completed"), opening, marked)).toEqual(expected);
});

test("marking a row of a running group nothing set opens it", () => {
  const group = groupOfTwo("running");
  const opening = followGroupMark(group, { chosen: undefined, marked: null }, "2");

  expect(findGroupDisclosure(opening)).toBe("open");
});

test("followGroupMark keeps a group closed around the highlight while the highlight stays", () => {
  const opening: GroupOpening = { chosen: "closed", marked: "2" };

  expect(followGroupMark(groupOfTwo("completed"), opening, "2")).toBe(opening);
});

test("followGroupMark keeps a group closed when the highlight leaves for none and comes back", () => {
  const group = groupOfTwo("completed");
  const opening: GroupOpening = { chosen: "closed", marked: "2" };
  const away = followGroupMark(group, opening, null);

  expect(followGroupMark(group, away, "2")).toEqual({ chosen: "closed", marked: "2" });
});

test("followGroupMark opens a closed group when the highlight comes back to another of its rows", () => {
  const group = groupOfTwo("completed");
  const away = followGroupMark(group, { chosen: "closed", marked: "2" }, null);

  expect(followGroupMark(group, away, "1")).toEqual({ chosen: "open", marked: "1" });
});

test.each<[string, GroupOpening, GroupOpening["chosen"]]>([
  ["a click closes a group the highlight opened", { chosen: "open", marked: "2" }, "closed"],
  ["a click opens a group closed around the highlight", { chosen: "closed", marked: "2" }, "open"],
  [
    "a click opens a group nothing set that the highlight is outside of",
    { chosen: undefined, marked: "9" },
    "open",
  ],
])("toggleGroupDisclosure: %s", (_name, opening, expected) => {
  const toggled = toggleGroupDisclosure(opening);

  expect(findGroupDisclosure(toggled)).toBe(expected);
  expect(toggled.marked).toBe(opening.marked);
});

test.each<[number, string]>([
  [1, "1 review task"],
  [6, "6 review tasks"],
])("wordGroupDisclosure words a group of %i rows as %s", (count, expected) => {
  const tasks = Array.from({ length: count }, (_, index) => review(`${index + 1}`, "fit-review"));
  const [group] = groupTasks(...tasks) as [ReviewGroup];

  expect(wordGroupDisclosure(group)).toBe(expected);
});

function describeTitles(groups: readonly ReviewGroup[]) {
  return groups.flatMap((group) => group.rows.map(({ id, title, tag }) => ({ id, title, tag })));
}

test("lens rows are titled by their lens and a merge pass as one, and a fix keeps its title", () => {
  const groups = groupTasks(
    makeLens("10", "bugs-reviewer", "completed", ["7"]),
    makeLens("11", "tests-reviewer", "completed", ["7"]),
    makeMergePass("12", "completed", ["7"]),
    { ...review("13", "fit-review", "pending", "7"), task: { prompt: "Fix the bucket\nmore" } },
  );

  expect(describeTitles(groups)).toEqual([
    { id: "13", title: "Fix the bucket", tag: "coder" },
    { id: "10", title: "Bugs", tag: "" },
    { id: "11", title: "Tests", tag: "" },
    { id: "12", title: "Merge pass", tag: "coder" },
  ]);
});

test("a prover row is titled as a prover", () => {
  const groups = groupTasks(
    makeLens("10", "bugs-reviewer", "completed", ["7"]),
    makeProver("11", "running", ["7"]),
  );

  expect(describeTitles(groups)).toEqual([
    { id: "10", title: "Bugs", tag: "" },
    { id: "11", title: "prover", tag: "" },
  ]);
});

test("a lens row's tag keeps its lane but drops the role its title names", () => {
  const lens = makeLens("10", "bugs-reviewer", "completed", ["7"]);
  const context = {
    ...CONTEXT,
    agents: [{ name: "bugs-reviewer", label: "Bugs", conversational: false, lane: "review" }],
  };
  const [group] = listReviewGroups(listRows([lens], context), [lens]) as [ReviewGroup];

  expect(describeTitles([group])).toEqual([{ id: "10", title: "Bugs", tag: "review" }]);
});

test.each<[string, string | undefined, string]>([
  ["the work lane", "work", ""],
  ["a lane not known", undefined, ""],
  ["another lane", "audit", "audit"],
])("a lens row in %s is tagged with that lane alone", (_name, lane, tag) => {
  const lens = makeLens("10", "bugs-reviewer", "completed", ["7"]);
  const agent = { name: "bugs-reviewer", label: "Bugs", conversational: false };
  const context = {
    ...CONTEXT,
    agents: lane === undefined ? [] : [{ ...agent, lane }],
  };
  const [group] = listReviewGroups(listRows([lens], context), [lens]) as [ReviewGroup];

  expect(describeTitles([group])).toEqual([{ id: "10", title: "Bugs", tag }]);
});

test("a fix row on Reviews keeps its role and lane in its tag", () => {
  const fix = {
    ...review("13", "fit-review", "pending", "7"),
    task: { prompt: "Fix", role: "fixer" },
  };
  const context = {
    ...CONTEXT,
    agents: [{ name: "fixer", label: "Fixer", conversational: false, lane: "audit" }],
  };
  const [group] = listReviewGroups(listRows([fix], context), [fix]) as [ReviewGroup];

  expect(describeTitles([group])).toEqual([{ id: "13", title: "Fix", tag: "fixer · audit" }]);
});

test.each<[string, TaskState[], number]>([
  [
    "20 review tasks in three groups count 3",
    [
      ...makeSixLenses(10, ["7"], []),
      makeMergePass("16", "completed", ["7"]),
      ...makeSixLenses(20, ["8"], []),
      ...makeSixLenses(30, ["9"], []),
      makeMergePass("36", "completed", ["9"]),
    ],
    3,
  ],
  ["no review tasks count none", [], 0],
  [
    "tasks by origin count a group per origin",
    [review("1", "a"), review("2", "a"), review("3", "b")],
    2,
  ],
])("countReviewGroups: %s", (_name, tasks, expected) => {
  expect(countReviewGroups(tasks)).toBe(expected);
});
