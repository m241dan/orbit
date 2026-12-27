import type { FindingState, TaskState } from "../protocol";
import {
  buildIndexedStrip,
  buildLensStrip,
  buildReviewIndex,
  findIndexedFiledFrom,
  isSameStrip,
  type LensLook,
  type LensStrip,
  wordFindingCount,
  wordFixes,
  wordReviewedFrom,
} from "./lensStrip";
import type { TaskStatus } from "./tasks";

const LENS_ROLES: readonly string[] = [
  "fit-reviewer",
  "bugs-reviewer",
  "tests-reviewer",
  "logic-reviewer",
  "security-reviewer",
  "performance-reviewer",
];

const TASK_7: TaskState = {
  id: "7",
  status: "completed",
  commit: "8e41c2a9",
  task: { prompt: "Add" },
};

function lens(
  id: string,
  role: string,
  status: TaskStatus = "completed",
  findings: readonly FindingState[] = [],
  reviewed: readonly string[] = ["7"],
): TaskState {
  return {
    id,
    status,
    queued_as: "review",
    reviewed: [...reviewed],
    findings: [...findings],
    task: { prompt: `Review as ${role}`, role },
  };
}

function mergePass(id: string, status: TaskStatus, reviewed: readonly string[] = ["7"]): TaskState {
  return {
    id,
    status,
    origin: "merge-pass",
    queued_as: "review",
    reviewed: [...reviewed],
    task: { prompt: "Merge the findings", role: "reviewer" },
  };
}

function makeProver(id: string, status: TaskStatus, endedAt: string | null = null): TaskState {
  return {
    id,
    status,
    origin: "prove",
    queued_as: "review",
    reviewed: ["7"],
    ...(endedAt === null ? {} : { ended_at: endedAt }),
    task: { prompt: "Prove the findings", role: "prover" },
  };
}

function makeFinding(
  id: string,
  blocking: boolean,
  outcome: string,
  task: string | null = null,
): FindingState {
  return { id, title: `Finding ${id}`, lens: "bugs-reviewer", blocking, outcome, task };
}

function makeLensesWith(role: string, task: (id: string) => TaskState): TaskState[] {
  return LENS_ROLES.map((each, index) =>
    each === role ? task(`r${index}`) : lens(`r${index}`, each),
  );
}

function stripOf7(tasks: readonly TaskState[]): LensStrip {
  return buildLensStrip("7", [TASK_7, ...tasks]) as LensStrip;
}

function listLooks(strip: LensStrip): string {
  return strip.squares.map((square) => `${square.letter}:${square.look}`).join(" ");
}

test("six completed lenses with no findings are six clean squares, no merge pass and no count", () => {
  const strip = stripOf7(makeLensesWith("none", () => TASK_7));

  expect(listLooks(strip)).toBe("F:ok B:ok T:ok L:ok S:ok P:ok");
  expect(strip.merge).toBeNull();
  expect(strip.count).toBe(0);
  expect(strip.fixes).toEqual([]);
  expect(strip.blocking).toBe(false);
});

test.each<[string, string, TaskStatus, readonly FindingState[], LensLook]>([
  [
    "a filed blocking finding blocks",
    "security-reviewer",
    "completed",
    [makeFinding("F1", true, "filed", "14")],
    "block",
  ],
  [
    "an undecided blocking finding is a finding",
    "bugs-reviewer",
    "completed",
    [makeFinding("F1", true, "undecided")],
    "find",
  ],
  [
    "a blocking finding with no outcome is undecided",
    "bugs-reviewer",
    "completed",
    [{ id: "F1", title: "t", lens: "b", blocking: true }],
    "find",
  ],
  [
    "a dismissed blocking finding is clean",
    "bugs-reviewer",
    "completed",
    [makeFinding("F1", true, "dismissed")],
    "ok",
  ],
  [
    "a verified blocking finding is a finding",
    "bugs-reviewer",
    "completed",
    [makeFinding("F1", true, "verified", "14")],
    "find",
  ],
  [
    "a reopened blocking finding blocks",
    "bugs-reviewer",
    "completed",
    [makeFinding("F1", true, "reopened", "14")],
    "block",
  ],
  [
    "a merged finding is a finding",
    "tests-reviewer",
    "completed",
    [makeFinding("F1", false, "merged", "15")],
    "find",
  ],
  ["a running lens runs", "logic-reviewer", "running", [], "run"],
  ["a verifying lens runs", "logic-reviewer", "verifying", [], "run"],
  ["a pending lens waits", "fit-reviewer", "pending", [], "wait"],
  ["a cancelled lens failed", "performance-reviewer", "cancelled", [], "fail"],
  ["an errored lens failed", "performance-reviewer", "error", [], "fail"],
  ["a lens that gave up failed", "performance-reviewer", "gave_up", [], "fail"],
  ["an unverified lens failed", "performance-reviewer", "unverified", [], "fail"],
])("%s", (_name, role, status, findings, look) => {
  const strip = stripOf7(makeLensesWith(role, (id) => lens(id, role, status, findings)));

  const index = LENS_ROLES.indexOf(role);
  expect(strip.squares[index]?.look).toBe(look);
});

test("a dismissed finding alone leaves its lens clean but counts", () => {
  const strip = stripOf7([
    lens("r1", "bugs-reviewer", "completed", [makeFinding("F1", false, "dismissed")]),
  ]);

  expect(listLooks(strip)).toBe("B:ok");
  expect(strip.count).toBe(1);
});

test("a lens with no review task has no square", () => {
  const strip = stripOf7([lens("r1", "security-reviewer"), lens("r2", "fit-reviewer")]);

  expect(listLooks(strip)).toBe("F:ok S:ok");
});

test("a lens reviewed again shows its latest review task", () => {
  const strip = stripOf7([
    lens("r1", "bugs-reviewer", "error"),
    lens("r2", "bugs-reviewer", "running"),
  ]);

  expect(listLooks(strip)).toBe("B:run");
});

test.each<[TaskStatus, LensLook, string]>([
  ["running", "run", "Merge pass: running"],
  ["pending", "wait", "Merge pass: waiting"],
  ["completed", "ok", "Merge pass: done"],
  ["error", "fail", "Merge pass: failed"],
])("a merge pass %s is an M square looking %s", (status, look, label) => {
  const strip = stripOf7([lens("r1", "fit-reviewer"), mergePass("m1", status)]);

  expect(strip.merge).toEqual({ letter: "M", look, label });
});

test("each square is named by its lens and how it looks", () => {
  const strip = stripOf7([
    lens("r1", "fit-reviewer"),
    lens("r2", "bugs-reviewer", "running"),
    lens("r3", "tests-reviewer", "completed", [makeFinding("F1", false, "filed", "14")]),
    lens("r4", "logic-reviewer", "pending"),
    lens("r5", "security-reviewer", "completed", [makeFinding("F2", true, "filed", "15")]),
    lens("r6", "performance-reviewer", "cancelled"),
  ]);

  expect(strip.squares.map((square) => square.label)).toEqual([
    "Fit: clean",
    "Bugs: running",
    "Tests: findings",
    "Logic: waiting",
    "Security: blocking",
    "Performance: failed",
  ]);
  expect(strip.blocking).toBe(true);
});

test("the findings filed as 14 and 15 are the fixes, each once, in order", () => {
  const strip = stripOf7([
    lens("r1", "bugs-reviewer", "completed", [
      makeFinding("F1", true, "filed", "14"),
      makeFinding("F2", false, "merged", "15"),
      makeFinding("F3", false, "dismissed"),
    ]),
    lens("r2", "tests-reviewer", "completed", [makeFinding("F4", false, "merged", "15")]),
  ]);

  expect(strip.fixes).toEqual(["14", "15"]);
  expect(strip.count).toBe(4);
});

test("a batch review of 6 and 7 gives both tasks the strip", () => {
  const tasks = [lens("r1", "fit-reviewer", "completed", [], ["6", "7"])];

  expect(listLooks(buildLensStrip("6", tasks) as LensStrip)).toBe("F:ok");
  expect(listLooks(buildLensStrip("7", tasks) as LensStrip)).toBe("F:ok");
});

test("the index holds a review of 6 and 7 under both, and findings under their task", () => {
  const batch = lens(
    "r1",
    "bugs-reviewer",
    "completed",
    [makeFinding("F1", true, "filed", "14"), makeFinding("F2", false, "dismissed")],
    ["6", "7"],
  );
  const single = lens("r2", "tests-reviewer", "completed", [
    makeFinding("F3", false, "merged", "14"),
  ]);

  const index = buildReviewIndex([TASK_7, batch, single]);

  expect(index.reviews.get("6")).toEqual([batch]);
  expect(index.reviews.get("7")).toEqual([batch, single]);
  expect([...index.reviews.keys()]).toEqual(["6", "7"]);
  expect(index.filed.get("14")?.map(({ finding }) => finding.id)).toEqual(["F1", "F3"]);
  expect(index.filed.get("14")?.map(({ reviewed }) => reviewed)).toEqual([["6", "7"], ["7"]]);
  expect([...index.filed.keys()]).toEqual(["14"]);
});

test("a review naming 7 twice is indexed under 7 once", () => {
  const twice = lens("r1", "fit-reviewer", "completed", [], ["7", "7"]);

  expect(buildReviewIndex([twice]).reviews.get("7")).toEqual([twice]);
});

test("the indexed strip is the strip of only the review tasks whose reviewed holds the task", () => {
  const tasks = [
    TASK_7,
    lens("r1", "bugs-reviewer", "error"),
    lens("r2", "fit-reviewer", "completed", [], ["6"]),
    lens("r3", "bugs-reviewer", "completed", [makeFinding("F1", true, "filed", "14")]),
    mergePass("m1", "error"),
    lens("r4", "tests-reviewer", "running", [], ["6"]),
    mergePass("m2", "completed"),
    mergePass("m3", "running", ["6"]),
  ];
  const index = buildReviewIndex(tasks);

  for (const id of ["6", "7"]) {
    const filtered = tasks.filter((task) => (task.reviewed ?? []).includes(id));
    expect(buildIndexedStrip(id, index)).toEqual(buildLensStrip(id, filtered));
  }
  expect(buildIndexedStrip("7", index)).toEqual({
    squares: [{ letter: "B", look: "block", label: "Bugs: blocking" }],
    provers: null,
    merge: { letter: "M", look: "ok", label: "Merge pass: done" },
    count: 1,
    fixes: ["14"],
    blocking: true,
  });
  expect(listLooks(buildIndexedStrip("6", index) as LensStrip)).toBe("F:ok T:run");
  expect(buildIndexedStrip("6", index)?.merge?.look).toBe("run");
  expect(findIndexedFiledFrom("14", index)).toEqual({ reviewed: ["7"], blocking: true });
  expect(buildIndexedStrip("14", index)).toBeNull();
});

test("a task no review task reviewed has no strip", () => {
  expect(
    buildLensStrip("7", [TASK_7, lens("r1", "fit-reviewer", "completed", [], ["6"])]),
  ).toBeNull();
});

test("a task filed from a blocking finding of 7's review came from 7, blocking", () => {
  const tasks = [
    lens("r1", "security-reviewer", "completed", [makeFinding("F1", true, "filed", "14")]),
    lens("r2", "bugs-reviewer", "completed", [makeFinding("F2", false, "merged", "15")]),
  ];

  expect(findIndexedFiledFrom("14", buildReviewIndex(tasks))).toEqual({
    reviewed: ["7"],
    blocking: true,
  });
  expect(findIndexedFiledFrom("15", buildReviewIndex(tasks))).toEqual({
    reviewed: ["7"],
    blocking: false,
  });
});

test("a task filed from findings of a batch review came from each task it reviewed, once", () => {
  const tasks = [
    lens("r1", "bugs-reviewer", "completed", [makeFinding("F1", false, "filed", "14")], ["6", "7"]),
    lens("r2", "tests-reviewer", "completed", [makeFinding("F2", false, "merged", "14")], ["7"]),
  ];

  expect(findIndexedFiledFrom("14", buildReviewIndex(tasks))).toEqual({
    reviewed: ["6", "7"],
    blocking: false,
  });
});

test("a task filed from a review task naming no task it reviewed came from no review", () => {
  const older: TaskState = {
    id: "r1",
    findings: [makeFinding("F1", true, "filed", "14")],
    task: { prompt: "Review", role: "bugs-reviewer" },
  };

  expect(findIndexedFiledFrom("14", buildReviewIndex([older]))).toBeNull();
});

test("lens and merge pass tasks saying no status wait", () => {
  const { status: _lens, ...lensTask } = lens("r1", "fit-reviewer");
  const { status: _merge, ...mergeTask } = mergePass("m1", "pending");
  const strip = stripOf7([lensTask, mergeTask]);

  expect(listLooks(strip)).toBe("F:wait");
  expect(strip.merge?.look).toBe("wait");
});

test("a task no finding was filed for came from no review", () => {
  expect(
    findIndexedFiledFrom("8", buildReviewIndex([TASK_7, lens("r1", "bugs-reviewer")])),
  ).toBeNull();
});

test.each<[number, string]>([
  [0, ""],
  [1, "1 finding"],
  [3, "3 findings"],
])("%i findings read %j", (count, words) => {
  expect(wordFindingCount(count)).toBe(words);
});

test.each<[readonly string[], string]>([
  [[], ""],
  [["14"], "→ fixes #14"],
  [["14", "15"], "→ fixes #14, #15"],
])("the fixes %j read %j", (fixes, words) => {
  expect(wordFixes(fixes)).toBe(words);
});

test.each<[readonly string[], string]>([
  [["7"], "from review of #7"],
  [["6", "7"], "from review of #6, #7"],
])("a fix from the review of %j reads %j", (reviewed, words) => {
  expect(wordReviewedFrom(reviewed)).toBe(words);
});

test("strips built twice from the same tasks are the same", () => {
  const tasks = [lens("r1", "fit-reviewer"), mergePass("m1", "running")];

  expect(isSameStrip(stripOf7(tasks), stripOf7(tasks))).toBe(true);
  expect(isSameStrip(null, null)).toBe(true);
});

test.each<[string, readonly TaskState[]]>([
  ["a square's look", [lens("r1", "fit-reviewer", "running"), mergePass("m1", "running")]],
  [
    "a square more",
    [lens("r1", "fit-reviewer"), lens("r2", "bugs-reviewer"), mergePass("m1", "running")],
  ],
  ["the merge pass", [lens("r1", "fit-reviewer"), mergePass("m1", "completed")]],
  ["no merge pass", [lens("r1", "fit-reviewer")]],
  [
    "the count",
    [
      lens("r1", "fit-reviewer", "completed", [makeFinding("F1", false, "dismissed")]),
      mergePass("m1", "running"),
    ],
  ],
  [
    "the fixes",
    [
      lens("r1", "fit-reviewer", "completed", [makeFinding("F1", false, "filed", "14")]),
      mergePass("m1", "running"),
    ],
  ],
])("strips differing in %s differ", (_name, other) => {
  const tasks = [lens("r1", "fit-reviewer"), mergePass("m1", "running")];

  expect(isSameStrip(stripOf7(tasks), stripOf7(other))).toBe(false);
  expect(isSameStrip(stripOf7(tasks), null)).toBe(false);
});

test("strips differing in the fixes alone differ", () => {
  const undecided = stripOf7([
    lens("r1", "bugs-reviewer", "completed", [makeFinding("F1", false, "undecided")]),
  ]);
  const filed = stripOf7([
    lens("r1", "bugs-reviewer", "completed", [makeFinding("F1", false, "filed", "14")]),
  ]);

  expect(listLooks(undecided)).toBe(listLooks(filed));
  expect(undecided.count).toBe(filed.count);
  expect(isSameStrip(undecided, filed)).toBe(false);
});

function makeProved(id: string, proof: string | null): FindingState {
  return { ...makeFinding(id, false, "filed", "14"), ...(proof === null ? {} : { proof }) };
}

test("a bugs lens with a proven and an unproven finding names both counts", () => {
  const strip = stripOf7([
    lens("r1", "bugs-reviewer", "completed", [
      makeProved("F1", "proven"),
      makeProved("F2", "unproven"),
      makeProved("F3", "pending"),
    ]),
  ]);

  expect(strip.squares[0]?.label).toBe("Bugs: findings, 1 proven, 1 unproven");
});

test("a lens whose findings are proven alone names only the proven count", () => {
  const strip = stripOf7([
    lens("r1", "bugs-reviewer", "completed", [
      makeProved("F1", "proven"),
      makeProved("F2", "proven"),
    ]),
  ]);

  expect(strip.squares[0]?.label).toBe("Bugs: findings, 2 proven");
});

test("a lens whose findings have no proof states is labelled as before, with no provers square", () => {
  const strip = stripOf7([
    lens("r1", "bugs-reviewer", "completed", [
      makeProved("F1", null),
      makeProved("F2", "not_applicable"),
    ]),
  ]);

  expect(strip.squares[0]?.label).toBe("Bugs: findings");
  expect(strip.provers).toBeNull();
});

test.each<[string, readonly TaskState[], LensLook, string]>([
  [
    "one runs and one waits",
    [makeProver("p1", "pending"), makeProver("p2", "running")],
    "run",
    "Provers: running",
  ],
  [
    "one waits and the other is done",
    [makeProver("p1", "completed", "2026-12-26T10:00:00Z"), makeProver("p2", "pending")],
    "wait",
    "Provers: waiting",
  ],
  [
    "every one is done",
    [makeProver("p1", "completed", "2026-12-26T10:00:00Z"), makeProver("p2", "completed")],
    "ok",
    "Provers: done",
  ],
  [
    "the last to end failed",
    [
      makeProver("p1", "error", "2026-12-26T10:05:00Z"),
      makeProver("p2", "completed", "2026-12-26T10:00:00Z"),
    ],
    "fail",
    "Provers: failed",
  ],
  [
    "an earlier one failed and the last to end is done",
    [
      makeProver("p1", "completed", "2026-12-26T10:05:00Z"),
      makeProver("p2", "error", "2026-12-26T10:00:00Z"),
    ],
    "ok",
    "Provers: done",
  ],
])("the provers square when %s", (_name, provers, look, label) => {
  const strip = stripOf7([lens("r1", "bugs-reviewer"), ...provers]);

  expect(strip.provers).toEqual({ letter: "P", look, label });
});

test("prover tasks are never lens squares", () => {
  const strip = stripOf7([lens("r1", "bugs-reviewer"), makeProver("p1", "running")]);

  expect(listLooks(strip)).toBe("B:ok");
});

test("strips differing in their provers alone differ", () => {
  const tasks = [lens("r1", "bugs-reviewer"), makeProver("p1", "running")];

  expect(isSameStrip(stripOf7(tasks), stripOf7([tasks[0] as TaskState]))).toBe(false);
  expect(
    isSameStrip(stripOf7(tasks), stripOf7([tasks[0] as TaskState, makeProver("p1", "completed")])),
  ).toBe(false);
});
