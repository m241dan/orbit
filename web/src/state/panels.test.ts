import { attachTo, receive, reduceAll } from "../testing/state";
import {
  type AppEvent,
  type AppState,
  findHighlightedAgent,
  findViewedRunning,
  INITIAL_STATE,
} from "./app";

const REVIEW = { type: "review_status", paused: false, open_batches: 2 };

function attachSession(extra: object = {}, at = 0): AppState {
  const snapshot = { type: "snapshot", session: { id: "s1", name: "s1" }, steps: [], ...extra };
  return reduceAll(INITIAL_STATE, ...attachTo(receive(snapshot, { at })));
}

test("the snapshot gives the steps, their title and a failed set's output", () => {
  const steps = [{ name: "Lint", status: "running" }];
  const shown = attachSession({ steps, steps_title: "mutation", steps_output: "boom" }, 5_000);

  expect(shown.conversation.verification).toEqual({
    steps,
    title: "mutation",
    output: "boom",
    running: 0,
    since: 5_000,
  });
});

test("a snapshot without steps reports none", () => {
  const shown = attachSession({ steps: undefined });

  expect(shown.conversation.verification.steps).toEqual([]);
});

test("a VerificationChanged of the session viewed follows the steps, timing the running one", () => {
  const steps = [
    { name: "Lint", status: "passed" },
    { name: "Tests", status: "running" },
  ];
  const shown = reduceAll(
    attachSession(),
    receive({ type: "verification_changed", steps, title: "Startup check" }, { at: 3_000 }),
  );

  expect(shown.conversation.verification).toMatchObject({
    steps,
    title: "Startup check",
    output: "",
    running: 1,
    since: 3_000,
  });
});

test("the snapshot gives the review, and the session's ReviewStatus follows it", () => {
  const reviewed = attachSession({ review: REVIEW });
  const paused = { ...REVIEW, paused: true };

  expect(reviewed.review).toEqual(REVIEW);
  expect(reduceAll(reviewed, receive(paused)).review).toEqual(paused);
  expect(attachSession({ review: null }).review).toBeNull();
  expect(attachSession().review).toBeNull();
});

test("another session's ReviewStatus leaves the review as it is", () => {
  expect(
    reduceAll(
      attachSession({ review: REVIEW }),
      receive({ ...REVIEW, paused: true }, { session: "s2" }),
    ).review,
  ).toEqual(REVIEW);
});

test("the sidebar shows Work until the user picks another tab, which a new Snapshot keeps", () => {
  const reviews = reduceAll(attachSession(), { kind: "panelViewShown", view: "reviews" });
  const snapshot = receive({ type: "snapshot", session: { id: "s1", name: "s1" }, steps: [] });

  expect(attachSession().panelView).toBe("work");
  expect(reduceAll(reviews, snapshot).panelView).toBe("reviews");
  expect(reduceAll(reviews, { kind: "panelViewShown", view: "checks" }).panelView).toBe("checks");
});

function catalog(sessions: object[]): AppEvent {
  const workspaces = [{ id: "w1", label: "mine", sessions, agents: [] }];
  const envelope = {
    seq: 1,
    workspace: null,
    session: null,
    payload: { type: "catalog", agents: [], lanes: [], triggers: [], workspaces },
  };
  return { kind: "received", envelope, at: 0 } as AppEvent;
}

const RUNNING = { state: "running", activity: [{ kind: "task_run" }] };

test("the viewed session's running pill shows while it runs, and not another's", () => {
  const running = reduceAll(
    attachSession(),
    catalog([{ id: "s1", name: "s1", active: true, ...RUNNING }]),
  );
  const other = reduceAll(
    attachSession(),
    catalog([
      { id: "s1", name: "s1" },
      { id: "s2", name: "s2", active: true, ...RUNNING },
    ]),
  );

  expect(findViewedRunning(running)).toEqual({
    words: "Run in progress",
    title: "Run in progress",
  });
  expect(findViewedRunning(other)).toBeNull();
  expect(findViewedRunning(attachSession())).toBeNull();
});

const AGENTS = [{ agent_id: "agent-1", role: "coder", task_id: "7" }];

test("the agent highlighted is the keys' while Work shows the agents pane", () => {
  const clicked = reduceAll(attachSession({ agents: AGENTS }), {
    kind: "agentClicked",
    id: "agent-1",
  });

  expect(findHighlightedAgent(clicked)).toBe("agent-1");
  expect(findHighlightedAgent(attachSession({ agents: AGENTS }))).toBeNull();
});

test.each<[string, AppEvent]>([
  ["Reviews", { kind: "panelViewShown", view: "reviews" }],
  ["Checks", { kind: "panelViewShown", view: "checks" }],
  ["the sidebar hidden", { kind: "sidebarToggled" }],
])("with %s, no agent highlighted is the keys'", (_, event) => {
  const clicked = reduceAll(attachSession({ agents: AGENTS }), {
    kind: "agentClicked",
    id: "agent-1",
  });
  const hidden = reduceAll(clicked, event);

  expect(hidden.agentsPane.highlighted).toBe("agent-1");
  expect(findHighlightedAgent(hidden)).toBeNull();
});

test("a click in one list lets the other go", () => {
  const agent = reduceAll(attachSession({ agents: AGENTS }), {
    kind: "agentClicked",
    id: "agent-1",
  });
  const task = reduceAll(agent, { kind: "taskClicked", id: "+" });
  const back = reduceAll(task, { kind: "agentClicked", id: "agent-1" });

  expect(task.agentsPane.highlighted).toBeNull();
  expect(task.taskList.following).toBe("picked");
  expect(back.taskList.following).toBe("following");
  expect(back.agentsPane.highlighted).toBe("agent-1");
});
