/** The theme choice: read from storage, cycled by the Theme button, and the theme it shows. */

import {
  labelThemeChoice,
  pickTheme,
  readThemeChoice,
  stepThemeChoice,
  type ThemeChoice,
} from "./theme";

test.each<[ThemeChoice, boolean, "light" | "dark"]>([
  ["system", true, "dark"],
  ["system", false, "light"],
  ["light", true, "light"],
  ["light", false, "light"],
  ["dark", true, "dark"],
  ["dark", false, "dark"],
])("the choice %s, the system dark %s, shows the %s theme", (choice, systemDark, theme) => {
  expect(pickTheme(choice, systemDark)).toBe(theme);
});

test.each<[string | null, ThemeChoice]>([
  ["light", "light"],
  ["dark", "dark"],
  ["system", "system"],
  ["bogus", "system"],
  [null, "system"],
])("the stored %j reads as the choice %s", (stored, choice) => {
  expect(readThemeChoice(stored)).toBe(choice);
});

test("the Theme button cycles system, light, dark and back to system", () => {
  expect(stepThemeChoice("system")).toBe("light");
  expect(stepThemeChoice("light")).toBe("dark");
  expect(stepThemeChoice("dark")).toBe("system");
});

test.each<[ThemeChoice, string]>([
  ["system", "System"],
  ["light", "Light"],
  ["dark", "Dark"],
])("the Theme button shows the choice %s as %s", (choice, label) => {
  expect(labelThemeChoice(choice)).toBe(label);
});
