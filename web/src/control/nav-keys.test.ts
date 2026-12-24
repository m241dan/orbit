import { type AppEvent, type AppState, INITIAL_STATE, reduce } from "../state/app";
import { NAV_RAIL_KEY } from "../state/navRail";
import { FakeMedia, FakePreferences } from "../testing/fakes";
import { NARROWEST_QUERY } from "../view/nav";
import { NavRailControl, TOGGLE_NAV_KEY } from "./nav-keys";

const RAIL: AppState = { ...INITIAL_STATE, navMode: "rail" };

function control(
  state: AppState = INITIAL_STATE,
  preferences = new FakePreferences(),
  media = new FakeMedia(),
) {
  const events: AppEvent[] = [];
  const dispatch = (event: AppEvent) => events.push(event);
  const nav = new NavRailControl({ dispatch, preferences, media, read: () => state });
  return { nav, events, preferences };
}

function press(nav: NavRailControl): void {
  nav
    .keys()
    .find((binding) => binding.key === TOGGLE_NAV_KEY)
    ?.run();
}

test("alt+b is bound, not while typing, collapsing the nav as the sheet says", () => {
  const { nav } = control();

  expect(nav.keys().map(({ key }) => key)).toEqual(["alt+b"]);
  expect(nav.keys()[0]?.whileTyping).toBeUndefined();
  expect(nav.keys()[0]?.description).toBe("Collapse nav");
});

test("alt+b on the full nav collapses it to the rail, keeping rail under orbit.navRail", () => {
  const { nav, events, preferences } = control();

  press(nav);

  expect(events).toEqual([{ kind: "navModeChosen", mode: "rail" }]);
  expect(preferences.read(NAV_RAIL_KEY)).toBe("rail");
});

test("alt+b on the rail shows the nav in full, keeping full under orbit.navRail", () => {
  const { nav, events, preferences } = control(
    RAIL,
    new FakePreferences({ [NAV_RAIL_KEY]: "rail" }),
  );

  press(nav);

  expect(events).toEqual([{ kind: "navModeChosen", mode: "full" }]);
  expect(preferences.read(NAV_RAIL_KEY)).toBe("full");
});

test("two toggles against the same state leave the app's mode and the kept one agreeing", () => {
  const { nav, events, preferences } = control();

  nav.toggle();
  nav.toggle();
  const state = events.reduce(reduce, INITIAL_STATE);

  expect(state.navMode).toBe("rail");
  expect(preferences.read(NAV_RAIL_KEY)).toBe("rail");
});

test("on a narrow window, where the nav is a drawer, the toggle does nothing and keeps nothing", () => {
  const { nav, events, preferences } = control(
    INITIAL_STATE,
    new FakePreferences(),
    new FakeMedia({ [NARROWEST_QUERY]: true }),
  );

  press(nav);
  nav.toggle();

  expect(events).toEqual([]);
  expect(preferences.read(NAV_RAIL_KEY)).toBeNull();
});
