// @vitest-environment node

import type { AgentRef, BatchSummary, RepoProgress, SessionSummary } from "../src/protocol";
import { type AppState, INITIAL_STATE, type Workspace } from "../src/state/app";
import { NOWHERE } from "../src/state/place";
import { describeNavLists, readNavSource } from "../src/view/nav";

const SESSIONS = 300;
const WORKSPACES = 40;
const BATCHES = 10;
const REPOS = 20;

function makeSession(at: number): SessionSummary {
  return {
    id: `s${at}`,
    name: `session ${at}`,
    active: at === 0,
    last_active: new Date(Date.UTC(2026, 11, 1) - at * 60_000).toISOString(),
  };
}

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

function makeBatch(at: number): BatchSummary {
  return {
    name: `batch-${at}`,
    spec: { name: `batch-${at}` },
    state: "running",
    repos: Array.from({ length: REPOS }, (_, repo) => makeProgress(at, repo)),
  };
}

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

describe(`describing the nav of ${SESSIONS} sessions`, () => {
  test(`${SESSIONS} sessions, ${WORKSPACES} workspaces and ${BATCHES} batches`, async ({
    bench,
  }) => {
    await bench("nav lists", () => {
      describeNavLists(source);
    }).run();
  });
});
