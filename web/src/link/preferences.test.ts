/** The browser's preferences are kept in `localStorage`, and storage that throws reads as empty. */

import { browserPreferences } from "./preferences";

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

test("a preference written is read back from localStorage", () => {
  browserPreferences.write("orbit.theme", "dark");

  expect(localStorage.getItem("orbit.theme")).toBe("dark");
  expect(browserPreferences.read("orbit.theme")).toBe("dark");
});

test("a preference never written reads as null", () => {
  expect(browserPreferences.read("orbit.theme")).toBeNull();
});

test("storage that throws reads as empty and drops a write without throwing", () => {
  const refusing = {
    getItem: () => {
      throw new Error("refused");
    },
    setItem: () => {
      throw new Error("refused");
    },
  };
  vi.stubGlobal("localStorage", refusing);

  expect(browserPreferences.read("orbit.theme")).toBeNull();
  expect(() => browserPreferences.write("orbit.theme", "dark")).not.toThrow();
});
