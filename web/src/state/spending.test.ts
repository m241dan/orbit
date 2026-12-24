import { attachTo, receive, reduceAll } from "../testing/state";
import { WORKSPACE_ROLES } from "../testing/tabs";
import {
  type AppState,
  findBanners,
  findCorner,
  findCover,
  findSpending,
  INITIAL_STATE,
  isConversationalShown,
  reduce,
} from "./app";

const ROLE_SPENT = { planner: { cost_usd: 0.42 }, coder: { cost_usd: 0.8 } };
const CAUSED = { planner: { experimenter: { cost_usd: 1.1 } } };
const OUTSIDE_SESSIONS = { session: null, workspace: null };
const STATE = { type: "session_state_changed", active: true, state: "idle", viewers: 1 };

function attachSession(
  extra: object = {},
  sessions: object[] = [{ id: "s1", name: "today" }],
): AppState {
  const workspaces = [{ id: "w1", label: "mine", sessions, agents: WORKSPACE_ROLES }];
  const catalog = { type: "catalog", agents: [], lanes: [], triggers: [], workspaces };
  return reduceAll(
    INITIAL_STATE,
    ...attachTo(receive({ type: "snapshot", session: { id: "s1", name: "today" }, ...extra }), {
      catalog: receive(catalog, OUTSIDE_SESSIONS),
    }),
  );
}

function showing(state: AppState, key: string | null): AppState {
  return reduce(state, { kind: "tabShown", key });
}

test("the latest usage reported is kept, whichever runtime and session sent it", () => {
  const usage = { type: "usage_changed", limits: [{ label: "Week", percent: 5 }] };
  const kiro = { ...usage, runtime: "kiro" };
  const shown = reduceAll(attachSession(), receive(usage, OUTSIDE_SESSIONS), receive(kiro));

  expect(attachSession().usage).toBeNull();
  expect(shown.usage).toEqual(kiro);
});

test("the snapshot gives the spend by role, and none when it says none", () => {
  const shown = attachSession({ role_spent: ROLE_SPENT, caused_spent: CAUSED });

  expect([shown.roleSpent, shown.causedSpent]).toEqual([ROLE_SPENT, CAUSED]);
  expect([attachSession().roleSpent, attachSession().causedSpent]).toEqual([{}, {}]);
});

test("the session viewed's state changes follow its spend, keeping what one doesn't say", () => {
  const shown = attachSession({ role_spent: ROLE_SPENT, caused_spent: CAUSED });
  const spent = { planner: { cost_usd: 2 } };

  const other = reduceAll(shown, receive({ ...STATE, session: "s2", role_spent: spent }));
  const unsaid = reduceAll(shown, receive({ ...STATE, session: "s1", role_spent: null }));
  const changed = reduceAll(shown, receive({ ...STATE, session: "s1", role_spent: spent }));
  const cleared = reduceAll(shown, receive({ ...STATE, session: "s1", caused_spent: {} }));

  expect([other.roleSpent, other.causedSpent]).toEqual([ROLE_SPENT, CAUSED]);
  expect([unsaid.roleSpent, unsaid.causedSpent]).toEqual([ROLE_SPENT, CAUSED]);
  expect([changed.roleSpent, changed.causedSpent]).toEqual([spent, CAUSED]);
  expect([cleared.roleSpent, cleared.causedSpent]).toEqual([ROLE_SPENT, {}]);
});

test("the corner shows nothing on All, where the panel head shows the session's total", () => {
  const shown = attachSession({ session: { id: "s1", name: "today", usage: { cost_usd: 3 } } });

  expect(findCorner(shown)).toBe("");
  expect(isConversationalShown(shown)).toBe(false);
});

test("the corner shows a conversational role's own and caused spend on its tab", () => {
  const shown = showing(attachSession({ role_spent: ROLE_SPENT, caused_spent: CAUSED }), "planner");

  expect(findCorner(shown)).toBe("planner $0.42 · via experimenter $1.10 · $1.52");
  expect(isConversationalShown(shown)).toBe(true);
});

test("the corner shows a pinned task role's own spend, or nothing before it spent", () => {
  expect(findCorner(showing(attachSession({ role_spent: ROLE_SPENT }), "coder"))).toBe("$0.80");
  expect(findCorner(showing(attachSession(), "coder"))).toBe("");
});

test("the corner shows an agent's task's cost on its tab, and nothing without one listed", () => {
  const tasks = [
    { id: "7", task: { prompt: "go", role: "bugs" }, usage: { credits: 0.5 } },
    { id: "8", task: { prompt: "go", role: "bugs" } },
  ];
  const agents = [
    { agent_id: "a7", role: "bugs", task_id: "7" },
    { agent_id: "a8", role: "bugs", task_id: "8" },
    { agent_id: "a9", role: "bugs", task_id: "9" },
  ];
  const shown = reduceAll(
    attachSession({
      tasks,
      agents: agents.map(({ agent_id, role, task_id }) => ({ agent_id, role, task_id })),
    }),
    receive(
      {
        type: "agents_changed",
        agents: agents.map((each) => ({ ...each, workspace: "w1", session: "s1" })),
      },
      OUTSIDE_SESSIONS,
    ),
  );

  expect(findCorner(showing(shown, "a7"))).toBe("0.50 credits");
  expect(findCorner(showing(shown, "a8"))).toBe("");
  expect(findCorner(showing(shown, "a9"))).toBe("");
});

test("the breakdown opens and closes, covering the page while it shows", () => {
  const shown = attachSession({ role_spent: ROLE_SPENT });
  const open = reduce(shown, { kind: "spendingOpened" });

  expect(findSpending(open)).toBe("planner: $0.42 itself\ncoder: $0.80 itself");
  expect(findCover(open)).toBe("spending");
  expect(findCover(reduce(open, { kind: "spendingClosed" }))).toBeNull();
});

function findPausedBanner(state: AppState): string | null {
  return findBanners(state).find((banner) => banner.kind === "paused")?.text ?? null;
}

test("the paused line says why the session viewed's run is paused and until when", () => {
  const paused = {
    id: "s1",
    name: "today",
    paused_until: "2026-10-16T18:01:00Z",
    paused_for: "usage_limit",
  };

  expect(findPausedBanner(attachSession({}, [paused]))).toMatch(
    /^run paused: usage limit on claude; starts again at \d\d:\d\d$/,
  );
  expect(findPausedBanner(attachSession())).toBeNull();
  expect(findPausedBanner(INITIAL_STATE)).toBeNull();
});

test("a pause starting and ending follows the session's state changes", () => {
  const until = { paused_until: "2026-10-16T14:20:00Z", paused_for: "api_unavailable" };
  const paused = reduceAll(
    attachSession(),
    receive({ ...STATE, session: "s1", ...until, paused_runtime: "kiro" }),
  );
  const resumed = reduceAll(paused, receive({ ...STATE, session: "s1" }));

  expect(findPausedBanner(paused)).toMatch(
    /^run paused: kiro's API isn't answering; trying again at \d\d:\d\d$/,
  );
  expect(findPausedBanner(resumed)).toBeNull();
});
