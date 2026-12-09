/** What the app's state holds for the sidebar's panels: the verification steps and the review. */

import { type AppEvent, type AppState, findViewedRunning, INITIAL_STATE, reduce } from "./app";

const REVIEW = { type: "review_status", paused: false, open_batches: 2 };

/** The event of `payload` coming `at`, of `session` on w1. */
function received(payload: object, session = "s1", at = 0): AppEvent {
  const envelope = { seq: 1, workspace: "w1", session, payload };
  return { kind: "received", envelope, at } as AppEvent;
}

/** `state` once each of `events` happened. */
function after(state: AppState, ...events: AppEvent[]): AppState {
  return events.reduce<AppState>(reduce, state);
}

/** The app viewing s1 on w1, whose Snapshot, received `at`, has `extra` fields. */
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

test("switching to a tab that hides the window selected selects the conversation", () => {
  const steps = after(viewing(), { kind: "windowSelected", window: "steps" });
  const reviews = after(steps, { kind: "panelViewShown", view: "reviews" });
  const checks = after(steps, { kind: "panelViewShown", view: "checks" });

  expect(steps.selected).toBe("steps");
  expect(reviews.selected).toBe("conversation");
  expect(checks.selected).toBe("steps");
});

test("a window the tab shown doesn't show can't be selected", () => {
  const checks = after(viewing(), { kind: "panelViewShown", view: "checks" });

  expect(after(checks, { kind: "windowSelected", window: "tasks" }).selected).toBe("conversation");
});

/** The catalog listing w1 with `sessions`. */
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

test("switching to a tab that hides the active agents pane leaves it, selecting the conversation", () => {
  const entered = after(
    viewing(),
    { kind: "windowSelected", window: "agents" },
    {
      kind: "agentsEntered",
    },
  );
  const reviews = after(entered, { kind: "panelViewShown", view: "reviews" });
  const checks = after(entered, { kind: "panelViewShown", view: "checks" });

  expect(entered.agentsPane.focus).toBe("active");
  expect(reviews.selected).toBe("conversation");
  expect(reviews.agentsPane.focus).toBe("left");
  expect(checks.selected).toBe("conversation");
  expect(checks.agentsPane.focus).toBe("left");
});
