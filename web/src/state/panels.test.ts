/** What the app's state holds for the sidebar's panels: the verification steps and the review. */

import { type AppEvent, type AppState, INITIAL_STATE, reduce } from "./app";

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
