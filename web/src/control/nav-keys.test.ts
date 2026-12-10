/** The nav rail's controller, apart from the app. */

import { type AppEvent, type AppState, INITIAL_STATE, reduce } from "../state/app";
import { NAV_RAIL_KEY } from "../state/navRail";
import { FakeMedia, FakePreferences } from "../testing/fakes";
import { NARROWEST_QUERY } from "../view/nav";
import { NavRailControl, TOGGLE_NAV_KEY } from "./nav-keys";

/** A controller recording what it dispatches, keeping `preferences`, the window as `media` says. */
function control(preferences = new FakePreferences(), media = new FakeMedia()) {
  const events: AppEvent[] = [];
  const nav = new NavRailControl({ dispatch: (event) => events.push(event), preferences, media });
  return { nav, events, preferences };
}

const RAIL: AppState = { ...INITIAL_STATE, navMode: "rail" };

/** Run the binding of `alt+b` that `nav` binds in `state`. */
function press(nav: NavRailControl, state: AppState): void {
  nav
    .keys(state)
    .find((binding) => binding.key === TOGGLE_NAV_KEY)
    ?.run();
}

test("alt+b is bound, not while typing, collapsing the nav as the sheet says", () => {
  const { nav } = control();

  expect(nav.keys(INITIAL_STATE).map(({ key }) => key)).toEqual(["alt+b"]);
  expect(nav.keys(INITIAL_STATE)[0]?.whileTyping).toBeUndefined();
  expect(nav.keys(INITIAL_STATE)[0]?.description).toBe("Collapse nav");
});

test("alt+b on the full nav collapses it to the rail, keeping rail under orbit.navRail", () => {
  const { nav, events, preferences } = control();

  press(nav, INITIAL_STATE);

  expect(events).toEqual([{ kind: "navModeChosen", mode: "rail" }]);
  expect(preferences.read(NAV_RAIL_KEY)).toBe("rail");
});

test("alt+b on the rail shows the nav in full, keeping full under orbit.navRail", () => {
  const { nav, events, preferences } = control(new FakePreferences({ [NAV_RAIL_KEY]: "rail" }));

  press(nav, RAIL);

  expect(events).toEqual([{ kind: "navModeChosen", mode: "full" }]);
  expect(preferences.read(NAV_RAIL_KEY)).toBe("full");
});

test("two toggles against the same state leave the app's mode and the kept one agreeing", () => {
  const { nav, events, preferences } = control();

  nav.toggle(INITIAL_STATE);
  nav.toggle(INITIAL_STATE);
  const state = events.reduce(reduce, INITIAL_STATE);

  expect(state.navMode).toBe("rail");
  expect(preferences.read(NAV_RAIL_KEY)).toBe("rail");
});

test("on a narrow window, where the nav is a drawer, the toggle does nothing and keeps nothing", () => {
  const { nav, events, preferences } = control(
    new FakePreferences(),
    new FakeMedia({ [NARROWEST_QUERY]: true }),
  );

  press(nav, INITIAL_STATE);
  nav.toggle(INITIAL_STATE);

  expect(events).toEqual([]);
  expect(preferences.read(NAV_RAIL_KEY)).toBeNull();
});
