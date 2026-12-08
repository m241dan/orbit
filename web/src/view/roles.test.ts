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
