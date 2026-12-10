// @vitest-environment node
/**
 * Filtering and naming a batch's repositories, as the batch page does on every render: a batch of
 * 400 repositories, each served as its own workspace among them all, filtered by text and named
 * by its workspace's label, the way `RepoTable` names each row and finds its batch session; the
 * workspaces arrive as a new array each time, as every server change makes them.
 */

import type { BatchSummary, RepoProgress } from "../src/protocol";
import {
  filterRepos,
  findBatchSession,
  NO_FILTER,
  nameRepo,
  type Served,
} from "../src/view/batches";

const REPOS = 400;

/** The progress of the batch in repository `at`, served as workspace `W<at>`. */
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

/** The workspace serving repository `at`, holding its batch session. */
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

/** Filter the batch by `text` and name each row and find its session, as the batch page does. */
function showRows(text: string): void {
  const workspaces = [...WORKSPACES];
  const rows = filterRepos(BATCH, { ...NO_FILTER, text }, workspaces);
  for (const progress of rows) {
    nameRepo(progress, workspaces);
    findBatchSession(progress, BATCH.name, workspaces);
  }
}

// Vitest runs these only under `vitest bench`, in its own project, one benchmark at a time.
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
