/** The role hues and initials: the same hue for the same name, always one `orbit.css` has. */

import { findRoleInitial, pickRoleHue, ROLE_HUES } from "./roles";

test("a role's hue is the same on every call, and one of the role hues", () => {
  const hue = pickRoleHue("coder");

  expect(pickRoleHue("coder")).toBe(hue);
  expect(hue).toBeGreaterThanOrEqual(1);
  expect(hue).toBeLessThanOrEqual(ROLE_HUES);
});

test.each([
  "coder",
  "planner",
  "bugs-reviewer",
  "tests-reviewer",
  "experimenter",
  "",
  "a",
  "ünïcødé",
])("the hue of %j is a whole number from 1 to 6", (role) => {
  const hue = pickRoleHue(role);

  expect(Number.isInteger(hue)).toBe(true);
  expect(hue).toBeGreaterThanOrEqual(1);
  expect(hue).toBeLessThanOrEqual(6);
});

test("a role's avatar shows its name's first letter, upper case, and nothing for no name", () => {
  expect(findRoleInitial("coder")).toBe("C");
  expect(findRoleInitial("bugs-reviewer")).toBe("B");
  expect(findRoleInitial("")).toBe("");
});

/** Orbit's built-in roles, as `orbit.agent.external.instructions`' `roles.toml` names them. */
const BUILT_IN_ROLES = [
  "planner",
  "experimenter",
  "coder",
  "reviewer",
  "fit-reviewer",
  "bugs-reviewer",
  "tests-reviewer",
  "logic-reviewer",
  "security-reviewer",
  "performance-reviewer",
  "style-reviewer",
  "drift-reviewer",
  "scaling-reviewer",
  "knowledge-reviewer",
  "overview-writer",
  "habitat-builder",
];

test.each([
  ["coder", 2],
  ["planner", 5],
  ["reviewer", 4],
  ["bugs-reviewer", 6],
  ["tests-reviewer", 5],
  ["experimenter", 6],
  ["fit-reviewer", 2],
  ["logic-reviewer", 1],
  ["knowledge-reviewer", 3],
  ["overview-writer", 1],
])("the role %j keeps hue %i, so users' role colours don't change", (role, hue) => {
  expect(pickRoleHue(role)).toBe(hue);
});

test("orbit's built-in roles together cover every role hue", () => {
  expect(new Set(BUILT_IN_ROLES.map(pickRoleHue)).size).toBe(ROLE_HUES);
});
