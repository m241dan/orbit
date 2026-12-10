/** The nav's mode, full or rail, apart from the app. */

import { type AppState, INITIAL_STATE, reduce } from "./app";
import { NAV_RAIL_KEY, readNavMode, switchNavMode } from "./navRail";

test("the nav's choice is kept under orbit.navRail", () => {
  expect(NAV_RAIL_KEY).toBe("orbit.navRail");
});

test("a stored rail starts the nav as a rail, and anything else in full", () => {
  expect(readNavMode("rail")).toBe("rail");
  expect(readNavMode("full")).toBe("full");
  expect(readNavMode(null)).toBe("full");
  expect(readNavMode("wide")).toBe("full");
});

test("switching the nav's mode goes from full to rail and back", () => {
  expect(switchNavMode("full")).toBe("rail");
  expect(switchNavMode("rail")).toBe("full");
});

test("the app starts with the nav in full", () => {
  expect(INITIAL_STATE.navMode).toBe("full");
});

test("choosing a nav mode sets it, and choosing rail twice leaves the rail", () => {
  const rail = reduce(INITIAL_STATE, { kind: "navModeChosen", mode: "rail" });

  expect(rail.navMode).toBe("rail");
  expect(reduce(rail, { kind: "navModeChosen", mode: "rail" }).navMode).toBe("rail");
  expect(reduce(rail, { kind: "navModeChosen", mode: "full" }).navMode).toBe("full");
});

test("a reconnect keeps the nav's mode", () => {
  const rail: AppState = { ...INITIAL_STATE, navMode: "rail" };

  expect(reduce(rail, { kind: "reconnected" }).navMode).toBe("rail");
});
