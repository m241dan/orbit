/** The batches as the TUI words them: their rows, their repositories', what they hold and ask. */

import type { BatchSummary, RepoProgress } from "../protocol";
import {
  ATTENTION_STATES,
  canAct,
  confirmDeleteBatch,
  confirmStopNow,
  countDone,
  countRepos,
  DONE_STATES,
  dropBatch,
  filterRepos,
  findBatch,
  findBatchedWorkspaces,
  findBatchSession,
  findRepoLook,
  findRepoWorkspace,
  listBatchCounts,
  listRepoChips,
  listToneStates,
  NO_FILTER,
  nameRepo,
  putBatch,
  REPO_STATES,
  REPO_TONES,
  RUNNING_STATES,
  TOAST_LOOKS,
  WAITING_STATES,
  wordBatch,
  wordBatchFinish,
  wordBatchMeta,
  wordBatchParts,
  wordNoMatch,
  wordRepoDetail,
  wordStage,
} from "./batches";

const STAGES = [
  { title: "Analyse", goal: "Survey the repository." },
  { title: "Find bugs", goal: "Find its bugs." },
];

type State = RepoProgress["state"];

/** How far a batch has got in `repo`: in `state`, at `stage` and `phase`, served as `workspace`. */
function makeProgress(
  repo: string,
  state: State = "queued",
  { reason = "", stage = 0, phase = 0, workspace = null as string | null } = {},
): RepoProgress {
  return { repo, state, reason, stage, phase, workspace_id: workspace };
}

/** The batch `name`, in `state`, over `repos`, with its hub at `hub`, if any. */
function batch(
  repos: RepoProgress[],
  {
    name = "bug-sweep",
    state = "running" as BatchSummary["state"],
    hub = null as string | null,
  } = {},
): BatchSummary {
  const spec = { name, repos: repos.map((each) => each.repo), stages: STAGES, hub };
  return { name, state, repos, spec };
}

/** Repositories in each of `states`, as many as each says. */
function makeCounted(states: Partial<Record<State, number>>): RepoProgress[] {
  return Object.entries(states).flatMap(([state, count]) =>
    Array.from({ length: count }, (_, index) =>
      makeProgress(`/src/${state}${index}`, state as State),
    ),
  );
}

const SWEEP_SESSION = { id: "s1", name: "batch: bug-sweep" };
const W1 = { id: "W1", label: "one", path: "/src/one", sessions: [SWEEP_SESSION] };
const W2 = { id: "W2", label: "two", path: "/src/two", sessions: [{ id: "t1", name: "today" }] };
const HUB = { id: "H", label: "hub", path: "/src/hub", sessions: [] };

test("a batch row counts done, running and stuck, leaving out zero counts", () => {
  const repos = makeCounted({ done: 37, running: 4, stuck: 2, queued: 57 });

  expect(wordBatch(batch(repos))).toBe(
    "Batch bug-sweep · running · 37/100 done · 4 running · 2 stuck",
  );
});

test("a batch row counts only those waiting as waiting, and the batch page those queued too", () => {
  const counted = batch(makeCounted({ done: 37, waiting: 1, queued: 62 }));

  expect(wordBatch(counted)).toBe("Batch bug-sweep · running · 37/100 done · 1 waiting");
  expect(listBatchCounts(counted)[1]).toEqual({ label: "Waiting", count: 63, tone: "plain" });
});

test.each<[string, readonly State[], number]>([
  ["running", RUNNING_STATES, 3],
  ["waiting", WAITING_STATES, 5],
  ["attention", ATTENTION_STATES, 3],
  ["done", DONE_STATES, 2],
])("the %s repositories are counted together", (_, states, count) => {
  const counted = batch(
    makeCounted({ done: 2, running: 2, cloning: 1, queued: 4, waiting: 1, stuck: 2, failed: 1 }),
  );

  expect(countRepos(counted, states)).toBe(count);
});

test("a repository's workspace is the one serving it, none before it's served", () => {
  expect(
    findRepoWorkspace(makeProgress("/src/two", "running", { workspace: "W2" }), [W1, W2]),
  ).toBe(W2);
  expect(findRepoWorkspace(makeProgress("/src/two"), [W1, W2])).toBeNull();
});

test("a batch row counts failed, cloning and waiting and says its state", () => {
  const repos = makeCounted({ done: 1, cloning: 1, waiting: 2, failed: 1 });

  expect(wordBatch(batch(repos, { state: "stopped" }))).toBe(
    "Batch bug-sweep · stopped · 1/5 done · 1 running · 2 waiting · 1 failed",
  );
});

test("an empty batch is none done of none", () => {
  expect(wordBatchParts(batch([]))).toEqual(["running", "0/0 done"]);
});

test("a batch's page line counts its repositories and stages", () => {
  expect(wordBatchMeta(batch(makeCounted({ done: 37, queued: 63 })))).toBe(
    "100 repositories · 2 stages",
  );
});

test("a batch's page line counts one repository and one stage in the singular", () => {
  const one = batch([makeProgress("/a")]);

  expect(wordBatchMeta({ ...one, spec: { ...one.spec, stages: STAGES.slice(0, 1) } })).toBe(
    "1 repository · 1 stage",
  );
});

test("a batch's page line counts no stages for a spec without them", () => {
  const bare = batch([]);

  expect(wordBatchMeta({ ...bare, spec: { name: "bug-sweep" } })).toBe("0 repositories · 0 stages");
});

test.each<[number, string]>([
  [0, "1/2 Analyse"],
  [1, "2/2 Find bugs"],
  [5, "2/2 Find bugs"],
])("stage %i is worded %s", (stage, worded) => {
  expect(wordStage(stage, STAGES)).toBe(worded);
});

test("a stage without stages has no title", () => {
  expect(wordStage(0, [])).toBe("0/0");
});

test.each<[State, string, number, string]>([
  ["stuck", "the planner planned nothing more", 2, "the planner planned nothing more"],
  ["waiting", "for a coder slot", 0, "for a coder slot"],
  ["failed", "checks failed 3 times", 0, "checks failed 3 times"],
  ["stuck", "", 0, ""],
  ["running", "ignored", 3, "phase 3"],
  ["running", "", 0, ""],
  ["done", "", 4, ""],
])(
  "a %s repository with the reason %j at phase %i says %j after its state",
  (state, reason, phase, worded) => {
    expect(wordRepoDetail(makeProgress("/a", state, { reason, phase }))).toBe(worded);
  },
);

test("a repository is named by its workspace's label once served, else its entry", () => {
  const served = makeProgress("/src/one", "running", { workspace: "W1" });

  expect(nameRepo(served, [W1])).toBe("one");
  expect(nameRepo(makeProgress("/code/two"), [W1])).toBe("/code/two");
});

test.each<[State, string]>([
  ["queued", "pending"],
  ["waiting", "pending"],
  ["cloning", "running"],
  ["running", "running"],
  ["stuck", "stopped"],
  ["done", "done"],
  ["failed", "failed"],
])("a %s repository's icon looks %s, named by its state", (state, look) => {
  expect(findRepoLook(state)).toEqual({ look, word: state });
});

test("the batch page counts those done, then running, waiting with queued, stuck and failed", () => {
  const counted = batch(
    makeCounted({ done: 3, running: 2, cloning: 1, queued: 4, waiting: 1, failed: 1 }),
  );

  expect(countDone(counted)).toBe(3);
  expect(listBatchCounts(counted)).toEqual([
    { label: "Running", count: 3, tone: "running" },
    { label: "Waiting", count: 5, tone: "plain" },
    { label: "Stuck", count: 0, tone: "warn" },
    { label: "Failed", count: 1, tone: "error" },
  ]);
});

/** A batch over a repository in each state the chips sort, `org/api-gateway` the stuck one. */
const SORTED = batch([
  makeProgress("org/done", "done"),
  makeProgress("org/running", "running"),
  makeProgress("org/cloning", "cloning"),
  makeProgress("org/waiting", "waiting"),
  makeProgress("org/api-gateway", "stuck"),
  makeProgress("org/web", "failed"),
]);

/** The entries of the repositories of `SORTED` that `filter` keeps, among `workspaces`. */
function keep(filter: Partial<typeof NO_FILTER>, workspaces = [W1]): string[] {
  return filterRepos(SORTED, { ...NO_FILTER, ...filter }, workspaces).map((each) => each.repo);
}

test("the chips count all the repositories, those needing attention, running and done", () => {
  expect(listRepoChips(SORTED)).toEqual([
    { chip: "all", label: "All", count: 6 },
    { chip: "attention", label: "Needs attention", count: 2 },
    { chip: "running", label: "Running", count: 2 },
    { chip: "done", label: "Done", count: 1 },
  ]);
});

test("no filter keeps every repository, in order", () => {
  expect(keep({})).toEqual(SORTED.repos.map((each) => each.repo));
});

test("needing attention keeps those stuck and failed, and running those cloning too", () => {
  expect(keep({ chip: "attention" })).toEqual(["org/api-gateway", "org/web"]);
  expect(keep({ chip: "running" })).toEqual(["org/running", "org/cloning"]);
  expect(keep({ chip: "done" })).toEqual(["org/done"]);
});

test("the text matches repository names whatever their case", () => {
  expect(keep({ text: "API" })).toEqual(["org/api-gateway"]);
});

test("the text matches a served repository's label as well as its entry", () => {
  const served = batch([makeProgress("/src/x", "done", { workspace: "W1" })]);

  expect(filterRepos(served, { chip: "all", text: "ONE" }, [W1])).toEqual(served.repos);
  expect(filterRepos(served, { chip: "all", text: "src/x" }, [W1])).toEqual(served.repos);
});

test("the chip and the text combine", () => {
  expect(keep({ chip: "attention", text: "web" })).toEqual(["org/web"]);
  expect(keep({ chip: "running", text: "web" })).toEqual([]);
});

test("nothing matching says so, and something matching says nothing", () => {
  expect(wordNoMatch(filterRepos(SORTED, { chip: "done", text: "api" }, []))).toBe(
    "No repositories match.",
  );
  expect(wordNoMatch(SORTED.repos)).toBeNull();
});

test("a repository's batch session is attached in its workspace once it has one", () => {
  const one = makeProgress("/src/one", "running", { workspace: "W1" });
  const two = makeProgress("/src/two", "running", { workspace: "W2" });

  expect(findBatchSession(one, "bug-sweep", [W1, W2])).toEqual({
    type: "attach",
    workspace: "W1",
    session: "s1",
  });
  expect(findBatchSession(two, "bug-sweep", [W1, W2])).toBeNull();
  expect(findBatchSession(makeProgress("/src/three"), "bug-sweep", [W1, W2])).toBeNull();
});

test("names and sessions follow the workspaces when they arrive as a new array", () => {
  const one = makeProgress("/src/one", "running", { workspace: "W1" });
  const two = makeProgress("/src/two", "running", { workspace: "W2" });
  const before = [W1, W2];
  const after = [
    { ...W1, label: "renamed", sessions: [] },
    { ...W2, sessions: [{ id: "s2", name: "batch: bug-sweep" }] },
  ];

  expect([nameRepo(one, before), nameRepo(two, before)]).toEqual(["one", "two"]);
  expect(findBatchSession(two, "bug-sweep", before)).toBeNull();
  expect([nameRepo(one, after), nameRepo(two, after)]).toEqual(["renamed", "two"]);
  expect(findBatchSession(one, "bug-sweep", after)).toBeNull();
  expect(findBatchSession(two, "bug-sweep", after)).toEqual({
    type: "attach",
    workspace: "W2",
    session: "s2",
  });
  expect(nameRepo(one, [W2])).toBe("/src/one");
  expect(nameRepo(one, before)).toBe("one");
});

test("the first workspace of an id names a repository, as a search through them finds it", () => {
  const one = makeProgress("/src/one", "running", { workspace: "W1" });

  expect(nameRepo(one, [W1, { ...W1, label: "later" }])).toBe("one");
});

test("the workspaces a batch holds are its served repositories and its hub", () => {
  const sweep = batch(
    [makeProgress("/src/one", "running", { workspace: "W1" }), makeProgress("/x")],
    {
      hub: "/src/hub/",
    },
  );

  expect(findBatchedWorkspaces([sweep], [W1, W2, HUB])).toEqual(new Set(["W1", "H"]));
  expect(findBatchedWorkspaces([batch([], { hub: "/elsewhere" })], [W1])).toEqual(new Set());
  const hubless = { ...batch([]), spec: { name: "bug-sweep" } };
  expect(findBatchedWorkspaces([hubless], [W1, HUB])).toEqual(new Set());
});

test("a batch is found by its name, or none is", () => {
  const batches = [batch([], { name: "a" }), batch([], { name: "b" })];

  expect(findBatch(batches, "b")).toBe(batches[1]);
  expect(findBatch(batches, "c")).toBeNull();
});

test("a batch changed takes its place, a new one goes last, and one deleted goes", () => {
  const [a, b] = [batch([], { name: "a" }), batch([], { name: "b" })];
  const stopped = batch([], { name: "a", state: "stopped" });
  const c = batch([], { name: "c" });

  expect(putBatch([a, b], stopped)).toEqual([stopped, b]);
  expect(putBatch([a, b], c)).toEqual([a, b, c]);
  expect(dropBatch([a, b, c], "b")).toEqual([a, c]);
});

test.each<[Parameters<typeof canAct>[0], BatchSummary["state"][]]>([
  ["stop", ["running"]],
  ["stop_now", ["running", "stopped"]],
  ["resume", ["stopped", "finished"]],
  ["delete", ["running", "stopped", "finished"]],
])("%s applies to a batch %j", (act, states) => {
  const all: BatchSummary["state"][] = ["running", "stopped", "finished"];

  expect(all.filter((state) => canAct(act, state))).toEqual(states);
});

test("stopping now asks how many repositories' running work it cancels", () => {
  const repos = [
    makeProgress("/a", "running"),
    makeProgress("/b", "running"),
    makeProgress("/c", "done"),
  ];

  expect(confirmStopNow(batch(repos))).toEqual({
    title: "Stop the batch now",
    message: "Cancel the running work in 2 repositories? (y stop now · n/esc cancel)",
    choices: ["cancel", "stop now"],
    primary: "stop now",
  });
  expect(confirmStopNow(batch([makeProgress("/a", "running")])).message).toContain(
    "in 1 repository?",
  );
});

test("stopping now counts the repositories being cloned as running, as the batch page does", () => {
  const counted = batch(makeCounted({ running: 1, cloning: 2, queued: 3 }));

  expect(confirmStopNow(counted).message).toContain("in 3 repositories?");
  expect(listBatchCounts(counted)[0]?.count).toBe(3);
});

test("deleting asks naming the batch and saying its sessions are kept", () => {
  expect(confirmDeleteBatch("bug-sweep")).toEqual({
    title: "Delete the batch",
    message: "Delete batch bug-sweep? Its sessions are kept. (y delete · n/esc cancel)",
    choices: ["cancel", "delete"],
    primary: "delete",
  });
});

test("a batch finished with none stuck or failed is news, else a warning", () => {
  const finished = { type: "batch_finished" as const, name: "bug-sweep", done: 4 };

  expect(wordBatchFinish({ ...finished, stuck: 0, failed: 0 })).toEqual({
    message: "Batch bug-sweep finished: 4 done, 0 stuck, 0 failed.",
    severity: "information",
  });
  expect(wordBatchFinish({ ...finished, stuck: 1, failed: 0 }).severity).toBe("warning");
  expect(wordBatchFinish({ ...finished, stuck: 0, failed: 1 }).severity).toBe("warning");
});

test("a toast of news shows as done, and a warning's as failed", () => {
  expect(TOAST_LOOKS).toEqual({ information: "done", warning: "failed" });
});

test("each repository state's pill shows its own tone", () => {
  expect(REPO_TONES).toEqual({
    queued: "plain",
    waiting: "plain",
    cloning: "running",
    running: "running",
    stuck: "warn",
    done: "ok",
    failed: "error",
  });
});

test("every repository state is listed once, in its tones' order", () => {
  expect(REPO_STATES).toEqual(Object.keys(REPO_TONES));
});

test("each tone groups the repository states that show in it", () => {
  expect(listToneStates("plain")).toEqual(["queued", "waiting"]);
  expect(listToneStates("running")).toEqual(["cloning", "running"]);
  expect(listToneStates("warn")).toEqual(["stuck"]);
  expect(listToneStates("ok")).toEqual(["done"]);
  expect(listToneStates("error")).toEqual(["failed"]);
});
