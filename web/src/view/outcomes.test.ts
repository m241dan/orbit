/** What awaits the outcomes of the commands sent. */

import { awaiting, NO_OUTCOMES, SUPERSEDED, settleOutcome } from "./outcomes";

test("settling a command gives what awaited it, once", () => {
  const awaited = { supersedes: false };
  const outcomes = awaiting(NO_OUTCOMES, "c1", "attach", awaited);

  const [rest, found] = settleOutcome(outcomes, "c1");

  expect(found).toBe(awaited);
  expect(settleOutcome(rest, "c1")[1]).toBeNull();
});

test("a superseding command takes the place of the earlier one of its kind", () => {
  const outcomes = awaiting(
    awaiting(NO_OUTCOMES, "c1", "attach", { supersedes: true }),
    "c2",
    "attach",
    { supersedes: true },
  );

  expect([...outcomes.awaiting.keys()]).toEqual(["c2"]);
});

test("a superseding command of another scope keeps the earlier one of its kind awaited", () => {
  const outcomes = awaiting(
    awaiting(NO_OUTCOMES, "c1", "history", { supersedes: true, scope: "" }),
    "c2",
    "history",
    { supersedes: true, scope: "planner" },
  );

  expect([...outcomes.awaiting.keys()]).toEqual(["c1", "c2"]);
  expect(outcomes.superseded.size).toBe(0);
});

test("a superseding command of the same scope takes the place of the earlier one", () => {
  const outcomes = awaiting(
    awaiting(NO_OUTCOMES, "c1", "history", { supersedes: true, scope: "planner" }),
    "c2",
    "history",
    { supersedes: true, scope: "planner" },
  );

  expect([...outcomes.awaiting.keys()]).toEqual(["c2"]);
  expect([...outcomes.superseded]).toEqual(["c1"]);
});

test.each([
  ["of another kind", "watch", true, true],
  ["not superseding", "attach", true, false],
  ["after one not superseding", "attach", false, true],
])("a command %s keeps the earlier one awaited", (_, kind, first, second) => {
  const outcomes = awaiting(
    awaiting(NO_OUTCOMES, "c1", "attach", { supersedes: first }),
    "c2",
    kind,
    { supersedes: second },
  );

  expect([...outcomes.awaiting.keys()]).toEqual(["c1", "c2"]);
});

test("settling a superseded command says it was superseded, and forgets it", () => {
  const outcomes = awaiting(
    awaiting(NO_OUTCOMES, "c1", "attach", { supersedes: true }),
    "c2",
    "attach",
    { supersedes: true },
  );

  const [rest, settled] = settleOutcome(outcomes, "c1");

  expect(settled).toBe(SUPERSEDED);
  expect(rest.superseded.size).toBe(0);
  expect([...rest.awaiting.keys()]).toEqual(["c2"]);
});

test("settling a command nothing awaited gives nothing", () => {
  expect(settleOutcome(NO_OUTCOMES, "c1")[1]).toBeNull();
});
