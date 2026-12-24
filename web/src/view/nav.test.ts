import type { BatchSummary, RepoProgress, SessionSummary } from "../protocol";
import { type AppState, INITIAL_STATE, type Workspace } from "../state/app";
import { openBatchView } from "../state/batches";
import { NOWHERE } from "../state/place";
import { PICKER_OPENED } from "../testing/picker";
import { countRepos, listBatchCounts, REPO_TONES, wordBatch } from "./batches";
import { START_BATCH_LABEL } from "./batchStart";
import {
  describeNavLists,
  describeRow,
  listBatchParts,
  readNavSource,
  wordActionsFor,
} from "./nav";
import { pickRoleHue } from "./roles";
import { ADD_PATH_LABEL, type WorkspaceRow } from "./workspaces";

const MAIN: SessionSummary = { id: "s1", name: "main", active: true, state: "idle" };
const OLD: SessionSummary = { id: "s2", name: "old", last_active: "2026-11-28T12:00:00Z" };
const LOCKED: SessionSummary = { id: "s3", name: "theirs", locked: true };

function makeWorkspace(id: string, label: string, sessions: readonly SessionSummary[]): Workspace {
  return {
    id,
    label,
    path: `/src/${label}`,
    readOnly: false,
    managed: false,
    sessions,
    agents: [],
    mappedSkills: [],
  };
}

function makeState(viewed: string | null): AppState {
  return {
    ...INITIAL_STATE,
    workspaces: [makeWorkspace("w1", "mine", [MAIN, OLD, LOCKED]), makeWorkspace("w2", "web", [])],
    place: { ...NOWHERE, workspace: "w1", session: viewed },
  };
}

test("the nav lists no workspace open and no sessions before a workspace is open", () => {
  const lists = describeNavLists(readNavSource({ ...makeState(null), place: NOWHERE }));

  expect(lists.current).toBeNull();
  expect(lists.sessions).toBeNull();
});

test("the nav lists a workspace a finished batch worked in", () => {
  const repo: RepoProgress = {
    repo: "/src/mine",
    workspace_id: "w1",
    stage: 0,
    state: "done",
    reason: "",
    phase: 1,
  };
  const batch: BatchSummary = {
    name: "sweep",
    state: "finished",
    spec: { name: "sweep" },
    repos: [repo],
  };
  const lists = describeNavLists(readNavSource({ ...makeState("s1"), batches: [batch] }));

  expect(lists.workspaces.map((workspace) => workspace.label)).toEqual(["mine", "web"]);
});

test("the nav's switcher shows the workspace open, with its initials", () => {
  expect(describeNavLists(readNavSource(makeState("s1"))).current).toEqual({
    label: "mine",
    path: "/src/mine",
    initials: "MI",
  });
});

test("the nav lists the open workspace's sessions viewed first as the picker lists them, without New session", () => {
  const sessions = describeNavLists(readNavSource({ ...makeState("s2"), navNote: "No." })).sessions;

  expect(sessions?.rows).toEqual([
    {
      id: "s2",
      name: "old",
      lastActive: "2026-11-28T12:00:00Z",
      active: false,
      viewed: true,
      openable: true,
      renamable: true,
      deletable: true,
    },
    {
      id: "s1",
      name: "main",
      lastActive: null,
      active: true,
      viewed: false,
      openable: true,
      renamable: true,
      deletable: false,
    },
    {
      id: "s3",
      name: "theirs",
      lastActive: null,
      active: false,
      viewed: false,
      openable: false,
      renamable: false,
      deletable: false,
    },
  ]);
  expect(sessions?.note).toBe("No.");
});

test.each([
  [null, false],
  ["s1", true],
])("with session %s viewed, the nav's sessions are searchable: %s", (viewed, searchable) => {
  expect(describeNavLists(readNavSource(makeState(viewed))).sessions?.searchable).toBe(searchable);
});

test.each([
  ["w1", [true, false]],
  ["w2", [false, true]],
])("with an agent running in %s, the nav shows that workspace running", (workspace, running) => {
  const agents = [{ agent_id: "a1", role: "coder", session: "s9", task_id: "1", workspace }];

  const listed = describeNavLists(readNavSource({ ...makeState("s1"), agents })).workspaces;

  expect(listed.map((entry) => entry.running)).toEqual(running);
});

test("the nav lists no workspace running while no agent runs", () => {
  const listed = describeNavLists(readNavSource(makeState("s1"))).workspaces;

  expect(listed.map(({ id, running }) => ({ id, running }))).toEqual([
    { id: "w1", running: false },
    { id: "w2", running: false },
  ]);
});

test.each<[string, (state: AppState) => AppState, boolean]>([
  ["nothing", (state) => state, false],
  [
    "the session picker",
    (state) => ({
      ...state,
      sessions: {
        kind: "open",
        workspace: "w1",
        startup: false,
        highlighted: 0,
        note: null,
        box: { kind: "list" },
      },
    }),
    true,
  ],
  ["the spending cover", (state) => ({ ...state, spending: "open" }), true],
])("with %s over the page, the nav's lists are covered: %s", (_, over, covered) => {
  expect(describeNavLists(readNavSource(over(makeState("s1")))).covered).toBe(covered);
});

test("the nav lists the batches with their counts and bars", () => {
  const batch = makeBatch(["done", "queued"]);

  expect(describeNavLists(readNavSource({ ...makeState("s1"), batches: [batch] })).batches).toEqual(
    [{ name: "sweep", count: "1/2", parts: [{ tone: "ok", share: 50 }], viewed: false }],
  );
});

test("with batch nightly viewed, the nav marks nightly viewed and no other batch", () => {
  const batches = [makeBatch(["done"]), { ...makeBatch(["done"]), name: "nightly" }];
  const picker = { ...PICKER_OPENED, batch: openBatchView("nightly") };

  const lists = describeNavLists(readNavSource({ ...makeState("s1"), batches, picker }));

  expect(lists.batches.map(({ name, viewed }) => [name, viewed])).toEqual([
    ["sweep", false],
    ["nightly", true],
  ]);
});

test("with the workspace picker open on no batch, the nav marks no batch viewed", () => {
  const batches = [makeBatch(["done"]), { ...makeBatch(["done"]), name: "nightly" }];

  const lists = describeNavLists(
    readNavSource({ ...makeState("s1"), batches, picker: PICKER_OPENED }),
  );

  expect(lists.batches.map(({ viewed }) => viewed)).toEqual([false, false]);
});

function makeBatch(states: readonly RepoProgress["state"][]): BatchSummary {
  return {
    name: "sweep",
    spec: { name: "sweep" },
    state: "running",
    repos: states.map((state, index) => ({
      repo: `r${index}`,
      stage: 0,
      state,
      phase: 0,
      reason: "",
      workspace_id: null,
    })),
  };
}

function findLead(label: string) {
  return describeRow({ kind: "workspace", workspace: makeWorkspace("w1", label, []) }, []).lead;
}

function findBatchCount(batch: BatchSummary): string | undefined {
  return describeNavLists(readNavSource({ ...makeState("s1"), batches: [batch] })).batches[0]
    ?.count;
}

test.each([
  ["billing-worker", "BW"],
  ["web app tools", "WA"],
  ["orbit", "OR"],
  ["x", "X"],
  ["--", ""],
])("the initials of %s are %s", (label, initials) => {
  expect(findLead(label)).toEqual({ kind: "avatar", initials, hue: pickRoleHue(label) });
});

test("a label's hue is a role hue, the same each time", () => {
  const hues = ["orbit", "notes", "billing-worker", ""].map((label) => {
    const lead = findLead(label);
    return lead.kind === "avatar" ? lead.hue : 0;
  });

  expect(hues.every((hue) => hue >= 1 && hue <= 6)).toBe(true);
  expect(findLead("orbit")).toEqual(findLead("orbit"));
});

test("a batch counts its repositories done of all", () => {
  expect(findBatchCount(makeBatch(["done", "done", "done", ...Array(7).fill("queued")]))).toBe(
    "3/10",
  );
});

test("a batch's bar has a part per tone its repositories show, queued and waiting ones left as the track", () => {
  const batch = makeBatch([
    "done",
    "running",
    "cloning",
    "stuck",
    "waiting",
    "failed",
    "queued",
    "queued",
  ]);

  expect(listBatchParts(batch)).toEqual([
    { tone: "ok", share: 12.5 },
    { tone: "running", share: 25 },
    { tone: "warn", share: 12.5 },
    { tone: "error", share: 12.5 },
  ]);
});

test.each<[string, RepoProgress["state"][], number]>([
  ["done", ["done"], 1],
  ["running", ["running", "cloning"], 2],
  ["needing attention", ["stuck", "failed"], 2],
  ["waiting", ["waiting", "queued"], 2],
])("a batch's bar counts its %s repositories together", (_, states, count) => {
  const batch = makeBatch(["done", "running", "cloning", "stuck", "failed", "waiting", "queued"]);

  expect(countRepos(batch, states)).toBe(count);
  expect(findBatchCount(batch)).toBe("1/7");
});

test("a waiting repository shows plain in its pill, its page count and the bar, as the track", () => {
  const batch = makeBatch(["waiting", "stuck"]);

  expect(REPO_TONES.waiting).toBe("plain");
  expect(listBatchCounts(batch).find(({ label }) => label === "Waiting")).toEqual({
    label: "Waiting",
    count: 1,
    tone: "plain",
  });
  expect(listBatchParts(batch)).toEqual([{ tone: "warn", share: 50 }]);
});

test("a batch without repositories has an empty bar", () => {
  expect(listBatchParts(makeBatch([]))).toEqual([]);
  expect(findBatchCount(makeBatch([]))).toBe("0/0");
});

const CODER = { agent_id: "a1", role: "coder", session: "s9", task_id: "1", workspace: "w1" };

test.each([
  ["w1", true],
  ["w2", false],
])("with a coder running in w1, workspace %s is running: %s", (id, running) => {
  const row = describeRow({ kind: "workspace", workspace: makeWorkspace(id, "mine", []) }, [CODER]);

  expect(row.running).toBe(running);
});

test.each([
  [[CODER], true],
  [[], false],
])("a workspace row with agents %j shows its running dot: %s", (agents, running) => {
  const row = describeRow(
    { kind: "workspace", workspace: makeWorkspace("w1", "mine", []) },
    agents,
  );

  expect(row.running).toBe(running);
});

test("a workspace row is keyed by its id, led by its label's initials and hue, and removable", () => {
  const row = describeRow(
    { kind: "workspace", workspace: makeWorkspace("w1", "billing-worker", []) },
    [],
  );

  expect(row).toEqual({
    key: "w1",
    lead: { kind: "avatar", initials: "BW", hue: pickRoleHue("billing-worker") },
    label: "billing-worker · /src/billing-worker",
    running: false,
    removable: true,
  });
});

test.each<[string, WorkspaceRow<Workspace>, string, object, string]>([
  [
    "a clone",
    {
      kind: "cloning",
      cloning: { type: "workspace_cloning", url: "u", phase: "Receiving", name: "proj" },
    },
    "cloning u",
    { kind: "cloning" },
    "Cloning proj… Receiving",
  ],
  [
    "a batch",
    { kind: "batch", batch: makeBatch(["done"]) },
    "batch sweep",
    { kind: "icon", icon: "batch" },
    wordBatch(makeBatch(["done"])),
  ],
  [
    "starting a batch",
    { kind: "start" },
    "start",
    { kind: "icon", icon: "start" },
    START_BATCH_LABEL,
  ],
  ["adding a path", { kind: "add" }, "add", { kind: "icon", icon: "add" }, ADD_PATH_LABEL],
])(
  "%s's row has its own key and lead, and neither runs nor can be removed",
  (_, from, key, lead, label) => {
    const row = describeRow(from, [CODER]);

    expect(row).toEqual({ key, lead, label, running: false, removable: false });
  },
);

test("a row's menu button is labelled with the actions for the row's name", () => {
  expect(wordActionsFor("main")).toBe("Actions for main");
});
