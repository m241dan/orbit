/** What the session spent, by window: a role's corner, the session's, and the breakdown by role. */

import { describeRoleCorner, describeSessionCorner, describeSpending, NO_SPENDING } from "./spend";

const ROLE_SPENT = { planner: { cost_usd: 0.42 }, experimenter: { cost_usd: 1.1 } };
const CAUSED_ONE = { planner: { experimenter: { cost_usd: 1.1 } } };
const CAUSED_THREE = {
  planner: {
    experimenter: { cost_usd: 1.1 },
    architect: { cost_usd: 0.3 },
    tester: { cost_usd: 0.3 },
  },
};

test("a role that caused spend names its consultant and the sum", () => {
  expect(describeRoleCorner("planner", ROLE_SPENT, CAUSED_ONE)).toBe(
    "planner $0.42 · via experimenter $1.10 · $1.52",
  );
});

test("a role that caused nothing shows just its own figure", () => {
  expect(describeRoleCorner("experimenter", ROLE_SPENT, CAUSED_ONE)).toBe("$1.10");
});

test("two consultants are named and more are counted", () => {
  const { tester: _tester, ...two } = CAUSED_THREE.planner;
  expect(describeRoleCorner("planner", ROLE_SPENT, { planner: two })).toBe(
    "planner $0.42 · via experimenter $1.10, architect $0.30 · $1.82",
  );
  expect(describeRoleCorner("planner", ROLE_SPENT, CAUSED_THREE)).toBe(
    "planner $0.42 · via 3 consultants $1.70 · $2.12",
  );
});

test("a role with credits only shows its credits", () => {
  expect(describeRoleCorner("kiro", { kiro: { credits: 0.62 } }, {})).toBe("0.62 credits");
});

test("a role that spent nothing itself shows no cost beside what it caused", () => {
  expect(describeRoleCorner("planner", {}, CAUSED_ONE)).toBe(
    "planner $0.00 · via experimenter $1.10 · $1.10",
  );
});

test("a role that spent nothing and caused nothing shows nothing", () => {
  expect(describeRoleCorner("planner", {}, {})).toBe("");
});

test("the session corner shows the total, credits included, or nothing", () => {
  expect(describeSessionCorner({ cost_usd: 2 })).toBe("session $2.00");
  expect(describeSessionCorner({ cost_usd: 2, credits: 0.5 })).toBe("session $2.00 · 0.50 credits");
  expect(describeSessionCorner({})).toBe("");
});

test("the breakdown lists each role's own spend and what it caused", () => {
  expect(describeSpending(ROLE_SPENT, CAUSED_ONE)).toBe(
    "planner: $0.42 itself\n  caused experimenter: $1.10\nexperimenter: $1.10 itself",
  );
  expect(describeSpending({}, {})).toBe(NO_SPENDING);
});

test("the breakdown lists a role that only caused spend, with $0.00 of its own", () => {
  expect(describeSpending({}, { planner: { tester: { credits: 0.3 } } })).toBe(
    "planner: $0.00 itself\n  caused tester: 0.30 credits",
  );
});
