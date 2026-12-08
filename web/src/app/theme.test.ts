/** The theme the page shows before the app renders, from the stored choice and the system's. */

import { FakeMedia, FakePreferences } from "../testing/fakes";
import { findStartingTheme } from "./theme";

const DARK = "(prefers-color-scheme: dark)";

test("no stored choice on a dark system starts dark", () => {
  expect(findStartingTheme(new FakePreferences(), new FakeMedia({ [DARK]: true }))).toBe("dark");
});

test("no stored choice on a light system starts light", () => {
  expect(findStartingTheme(new FakePreferences(), new FakeMedia())).toBe("light");
});

test("a stored dark choice on a light system starts dark", () => {
  const preferences = new FakePreferences({ "orbit.theme": "dark" });

  expect(findStartingTheme(preferences, new FakeMedia())).toBe("dark");
});

test("a stored light choice on a dark system starts light", () => {
  const preferences = new FakePreferences({ "orbit.theme": "light" });

  expect(findStartingTheme(preferences, new FakeMedia({ [DARK]: true }))).toBe("light");
});
