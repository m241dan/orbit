// @vitest-environment node
/**
 * Describing the nav's lists, as the nav does whenever the slices it reads change: a workspace
 * of 300 sessions viewed among 40 workspaces, a few with agents running, beside 10 batches of 20
 * repositories, each repository served as its own workspace.
 */

import type { AgentRef, BatchSummary, RepoProgress, SessionSummary } from "../src/protocol";
import { type AppState, INITIAL_STATE, type Workspace } from "../src/state/app";
import { NOWHERE } from "../src/state/place";
import { describeNavLists, readNavSource } from "../src/view/nav";

const SESSIONS = 300;
const WORKSPACES = 40;
const BATCHES = 10;
const REPOS = 20;

/** Session `at` of the viewed workspace, active a minute before the last. */
function makeSession(at: number): SessionSummary {
  return {
    id: `s${at}`,
    name: `session ${at}`,
    active: at === 0,
    last_active: new Date(Date.UTC(2026, 11, 1) - at * 60_000).toISOString(),
  };
}

/** The workspace `id`, labelled `label`, holding `sessions`. */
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

/** The progress of batch `batch` in its repository `at`, served as its own workspace. */
function makeProgress(batch: number, at: number): RepoProgress {
  return {
    repo: `/src/b${batch}-repo-${at}`,
    state: at % 2 === 0 ? "running" : "done",
    reason: "",
    stage: 0,
    phase: 0,
    workspace_id: `B${batch}-${at}`,
  };
}

/** Batch `at`, of `REPOS` repositories. */
function makeBatch(at: number): BatchSummary {
  return {
    name: `batch-${at}`,
    spec: { name: `batch-${at}` },
    state: "running",
    repos: Array.from({ length: REPOS }, (_, repo) => makeProgress(at, repo)),
  };
}

/** An agent running in every fifth workspace. */
function makeAgent(at: number): AgentRef {
  return {
    agent_id: `agent-${at}`,
    role: "coder",
    session: "s0",
    task_id: `t${at}`,
    workspace: `w${at * 5}`,
  };
}

const viewed = makeWorkspace(
  "w0",
  "viewed",
  Array.from({ length: SESSIONS }, (_, at) => makeSession(at)),
);
const others = Array.from({ length: WORKSPACES - 1 }, (_, at) =>
  makeWorkspace(`w${at + 1}`, `repo-${at + 1}`, []),
);
const batched = Array.from({ length: BATCHES * REPOS }, (_, at) =>
  makeWorkspace(`B${Math.floor(at / REPOS)}-${at % REPOS}`, `b-repo-${at}`, []),
);
const state: AppState = {
  ...INITIAL_STATE,
  workspaces: [viewed, ...others, ...batched],
  batches: Array.from({ length: BATCHES }, (_, at) => makeBatch(at)),
  agents: Array.from({ length: WORKSPACES / 5 }, (_, at) => makeAgent(at)),
  place: { ...NOWHERE, workspace: "w0", session: "s0" },
};

const source = readNavSource(state);

// Vitest runs these only under `vitest bench`, in its own project, one benchmark at a time.
describe(`describing the nav of ${SESSIONS} sessions`, () => {
  test(`${SESSIONS} sessions, ${WORKSPACES} workspaces and ${BATCHES} batches`, async ({
    bench,
  }) => {
    await bench("nav lists", () => {
      describeNavLists(source);
    }).run();
  });
});
