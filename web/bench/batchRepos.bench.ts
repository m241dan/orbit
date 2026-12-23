// @vitest-environment node

import type { BatchSummary, RepoProgress } from "../src/protocol";
import {
  filterRepos,
  findBatchSession,
  NO_FILTER,
  nameRepo,
  type Served,
} from "../src/view/batches";

const REPOS = 400;

function makeProgress(at: number): RepoProgress {
  const states: readonly RepoProgress["state"][] = ["running", "done", "stuck", "queued"];
  return {
    repo: `/src/repo-${at}`,
    state: states[at % states.length] ?? "queued",
    reason: "",
    stage: 0,
    phase: 0,
    workspace_id: `W${at}`,
  };
}

function makeWorkspace(at: number): Served {
  return {
    id: `W${at}`,
    label: `repo-${at}`,
    path: `/src/repo-${at}`,
    sessions: [{ id: `s${at}`, name: "batch: bug-sweep" }],
  };
}

const REPO_LIST = Array.from({ length: REPOS }, (_, at) => makeProgress(at));
const BATCH: BatchSummary = {
  name: "bug-sweep",
  state: "running",
  repos: REPO_LIST,
  spec: { name: "bug-sweep", repos: REPO_LIST.map((progress) => progress.repo), stages: [] },
};
const WORKSPACES = Array.from({ length: REPOS }, (_, at) => makeWorkspace(at));

function showRows(text: string): void {
  const workspaces = [...WORKSPACES];
  const rows = filterRepos(BATCH, { ...NO_FILTER, text }, workspaces);
  for (const progress of rows) {
    nameRepo(progress, workspaces);
    findBatchSession(progress, BATCH.name, workspaces);
  }
}

describe(`the batch page over ${REPOS} served repositories`, () => {
  test("with no filter", async ({ bench }) => {
    await bench("filter and name every repository", () => {
      showRows("");
    }).run();
  });

  test("filtered by text", async ({ bench }) => {
    await bench("filter by text and name the matches", () => {
      showRows("repo-1");
    }).run();
  });
});
