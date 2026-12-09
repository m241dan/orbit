/** What the app's state holds of usage: the limits, the spend by role, its corner and pauses. */

import { WORKSPACE_ROLES } from "../testing/tabs";
import {
  type AppEvent,
  type AppState,
  findCorner,
  findCover,
  findPaused,
  findSpending,
  INITIAL_STATE,
  isConversationalShown,
  reduce,
} from "./app";

const ROLE_SPENT = { planner: { cost_usd: 0.42 }, coder: { cost_usd: 0.8 } };
const CAUSED = { planner: { experimenter: { cost_usd: 1.1 } } };
const STATE = { type: "session_state_changed", active: true, state: "idle", viewers: 1 };

/** The event of `payload`, of `session` on w1, or of none for `null`. */
function received(payload: object, session: string | null = "s1"): AppEvent {
  const envelope = { seq: 1, workspace: session && "w1", session, payload };
  return { kind: "received", envelope, at: 0 } as AppEvent;
}

/** `state` once each of `events` happened. */
function after(state: AppState, ...events: AppEvent[]): AppState {
  return events.reduce<AppState>(reduce, state);
}

/** The app on w1, its sessions `sessions`, viewing s1, whose Snapshot has `extra` fields. */
function viewing(extra: object = {}, sessions: object[] = [{ id: "s1", name: "today" }]): AppState {
  const workspaces = [{ id: "w1", label: "mine", sessions, agents: WORKSPACE_ROLES }];
  return after(
    INITIAL_STATE,
    received({ type: "catalog", agents: [], lanes: [], triggers: [], workspaces }, null),
    { kind: "attachSent", attach: { type: "attach", workspace: "w1", session: "s1" } },
    received({ type: "snapshot", session: { id: "s1", name: "today" }, ...extra }),
  );
}

/** `state` showing the tab keyed `key`. */
function showing(state: AppState, key: string | null): AppState {
  return reduce(state, { kind: "tabShown", key });
}

test("the latest usage reported is kept, whichever runtime and session sent it", () => {
  const usage = { type: "usage_changed", limits: [{ label: "Week", percent: 5 }] };
  const kiro = { ...usage, runtime: "kiro" };
  const shown = after(viewing(), received(usage, null), received(kiro));

  expect(viewing().usage).toBeNull();
  expect(shown.usage).toEqual(kiro);
});

test("the snapshot gives the spend by role, and none when it says none", () => {
  const shown = viewing({ role_spent: ROLE_SPENT, caused_spent: CAUSED });

  expect([shown.roleSpent, shown.causedSpent]).toEqual([ROLE_SPENT, CAUSED]);
  expect([viewing().roleSpent, viewing().causedSpent]).toEqual([{}, {}]);
});

test("the session viewed's state changes follow its spend, keeping what one doesn't say", () => {
  const shown = viewing({ role_spent: ROLE_SPENT, caused_spent: CAUSED });
  const spent = { planner: { cost_usd: 2 } };

  const other = after(shown, received({ ...STATE, session: "s2", role_spent: spent }));
  const unsaid = after(shown, received({ ...STATE, session: "s1", role_spent: null }));
  const changed = after(shown, received({ ...STATE, session: "s1", role_spent: spent }));
  const cleared = after(shown, received({ ...STATE, session: "s1", caused_spent: {} }));

  expect([other.roleSpent, other.causedSpent]).toEqual([ROLE_SPENT, CAUSED]);
  expect([unsaid.roleSpent, unsaid.causedSpent]).toEqual([ROLE_SPENT, CAUSED]);
  expect([changed.roleSpent, changed.causedSpent]).toEqual([spent, CAUSED]);
  expect([cleared.roleSpent, cleared.causedSpent]).toEqual([ROLE_SPENT, {}]);
});

test("the corner shows nothing on All, where the panel head shows the session's total", () => {
  const shown = viewing({ session: { id: "s1", name: "today", usage: { cost_usd: 3 } } });

  expect(findCorner(shown)).toBe("");
  expect(isConversationalShown(shown)).toBe(false);
});

test("the corner shows a conversational role's own and caused spend on its tab", () => {
  const shown = showing(viewing({ role_spent: ROLE_SPENT, caused_spent: CAUSED }), "planner");

  expect(findCorner(shown)).toBe("planner $0.42 · via experimenter $1.10 · $1.52");
  expect(isConversationalShown(shown)).toBe(true);
});

test("the corner shows a pinned task role's own spend, or nothing before it spent", () => {
  expect(findCorner(showing(viewing({ role_spent: ROLE_SPENT }), "coder"))).toBe("$0.80");
  expect(findCorner(showing(viewing(), "coder"))).toBe("");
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
  const shown = after(
    viewing({
      tasks,
      agents: agents.map(({ agent_id, role, task_id }) => ({ agent_id, role, task_id })),
    }),
    received(
      {
        type: "agents_changed",
        agents: agents.map((each) => ({ ...each, workspace: "w1", session: "s1" })),
      },
      null,
    ),
  );

  expect(findCorner(showing(shown, "a7"))).toBe("0.50 credits");
  expect(findCorner(showing(shown, "a8"))).toBe("");
  expect(findCorner(showing(shown, "a9"))).toBe("");
});

test("the breakdown opens and closes, covering the page while it shows", () => {
  const shown = viewing({ role_spent: ROLE_SPENT });
  const open = reduce(shown, { kind: "spendingOpened" });

  expect(findSpending(open)).toBe("planner: $0.42 itself\ncoder: $0.80 itself");
  expect(findCover(open)).toBe("spending");
  expect(findCover(reduce(open, { kind: "spendingClosed" }))).toBeNull();
});

test("the paused line says why the session viewed's run is paused and until when", () => {
  const paused = {
    id: "s1",
    name: "today",
    paused_until: "2026-10-16T18:01:00Z",
    paused_for: "usage_limit",
  };

  expect(findPaused(viewing({}, [paused]), "UTC")).toBe(
    "run paused: usage limit on claude; starts again at 18:01",
  );
  expect(findPaused(viewing(), "UTC")).toBeNull();
  expect(findPaused(INITIAL_STATE)).toBeNull();
});

test("a pause starting and ending follows the session's state changes", () => {
  const until = { paused_until: "2026-10-16T14:20:00Z", paused_for: "api_unavailable" };
  const paused = after(
    viewing(),
    received({ ...STATE, session: "s1", ...until, paused_runtime: "kiro" }),
  );
  const resumed = after(paused, received({ ...STATE, session: "s1" }));

  expect(findPaused(paused, "UTC")).toBe(
    "run paused: kiro's API isn't answering; trying again at 14:20",
  );
  expect(findPaused(resumed, "UTC")).toBeNull();
});
