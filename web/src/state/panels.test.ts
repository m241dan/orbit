import {
  type AppEvent,
  type AppState,
  findHighlightedAgent,
  findViewedRunning,
  INITIAL_STATE,
  reduce,
} from "./app";

const REVIEW = { type: "review_status", paused: false, open_batches: 2 };

function received(payload: object, session = "s1", at = 0): AppEvent {
  const envelope = { seq: 1, workspace: "w1", session, payload };
  return { kind: "received", envelope, at } as AppEvent;
}

function after(state: AppState, ...events: AppEvent[]): AppState {
  return events.reduce<AppState>(reduce, state);
}

function viewing(extra: object = {}, at = 0): AppState {
  return after(
    INITIAL_STATE,
    { kind: "attachSent", attach: { type: "attach", workspace: "w1", session: "s1" } },
    received(
      { type: "snapshot", session: { id: "s1", name: "s1" }, steps: [], ...extra },
      "s1",
      at,
    ),
  );
}

test("the snapshot gives the steps, their title and a failed set's output", () => {
  const steps = [{ name: "Lint", status: "running" }];
  const shown = viewing({ steps, steps_title: "mutation", steps_output: "boom" }, 5_000);

  expect(shown.conversation.verification).toEqual({
    steps,
    title: "mutation",
    output: "boom",
    running: 0,
    since: 5_000,
  });
});

test("a snapshot without steps reports none", () => {
  const shown = viewing({ steps: undefined });

  expect(shown.conversation.verification.steps).toEqual([]);
});

test("a VerificationChanged of the session viewed follows the steps, timing the running one", () => {
  const steps = [
    { name: "Lint", status: "passed" },
    { name: "Tests", status: "running" },
  ];
  const shown = after(
    viewing(),
    received({ type: "verification_changed", steps, title: "Startup check" }, "s1", 3_000),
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
  const reviewed = viewing({ review: REVIEW });
  const paused = { ...REVIEW, paused: true };

  expect(reviewed.review).toEqual(REVIEW);
  expect(after(reviewed, received(paused)).review).toEqual(paused);
  expect(viewing({ review: null }).review).toBeNull();
  expect(viewing().review).toBeNull();
});

test("another session's ReviewStatus leaves the review as it is", () => {
  expect(
    after(viewing({ review: REVIEW }), received({ ...REVIEW, paused: true }, "s2")).review,
  ).toEqual(REVIEW);
});

test("the sidebar shows Work until the user picks another tab, which a new Snapshot keeps", () => {
  const reviews = after(viewing(), { kind: "panelViewShown", view: "reviews" });
  const snapshot = received({ type: "snapshot", session: { id: "s1", name: "s1" }, steps: [] });

  expect(viewing().panelView).toBe("work");
  expect(after(reviews, snapshot).panelView).toBe("reviews");
  expect(after(reviews, { kind: "panelViewShown", view: "checks" }).panelView).toBe("checks");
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
  const running = after(viewing(), catalog([{ id: "s1", name: "s1", active: true, ...RUNNING }]));
  const other = after(
    viewing(),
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
  expect(findViewedRunning(viewing())).toBeNull();
});

const AGENTS = [{ agent_id: "agent-1", role: "coder", task_id: "7" }];

test("the agent highlighted is the keys' while Work shows the agents pane", () => {
  const clicked = after(viewing({ agents: AGENTS }), { kind: "agentClicked", id: "agent-1" });

  expect(findHighlightedAgent(clicked)).toBe("agent-1");
  expect(findHighlightedAgent(viewing({ agents: AGENTS }))).toBeNull();
});

test.each<[string, AppEvent]>([
  ["Reviews", { kind: "panelViewShown", view: "reviews" }],
  ["Checks", { kind: "panelViewShown", view: "checks" }],
  ["the sidebar hidden", { kind: "sidebarToggled" }],
])("with %s, no agent highlighted is the keys'", (_, event) => {
  const clicked = after(viewing({ agents: AGENTS }), { kind: "agentClicked", id: "agent-1" });
  const hidden = after(clicked, event);

  expect(hidden.agentsPane.highlighted).toBe("agent-1");
  expect(findHighlightedAgent(hidden)).toBeNull();
});

test("a click in one list lets the other go", () => {
  const agent = after(viewing({ agents: AGENTS }), { kind: "agentClicked", id: "agent-1" });
  const task = after(agent, { kind: "taskClicked", id: "+" });
  const back = after(task, { kind: "agentClicked", id: "agent-1" });

  expect(task.agentsPane.highlighted).toBeNull();
  expect(task.taskList.following).toBe("picked");
  expect(back.taskList.following).toBe("following");
  expect(back.agentsPane.highlighted).toBe("agent-1");
});
