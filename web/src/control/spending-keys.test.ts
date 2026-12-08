/** The breakdown of usage by role's controller, apart from the app. */

import { type AppEvent, type AppState, INITIAL_STATE, reduce } from "../state/app";
import { WORKSPACE_ROLES } from "../testing/tabs";
import { OPEN_SPENDING_KEY, SpendingControl } from "./spending-keys";

/** A controller recording what it dispatches and what it asks its scroller to scroll by. */
function control(): { spending: SpendingControl; events: AppEvent[]; scrolled: number[] } {
  const events: AppEvent[] = [];
  const spending = new SpendingControl({ dispatch: (event) => events.push(event) });
  const scrolled: number[] = [];
  spending.attach({ scrollBy: (lines) => scrolled.push(lines) });
  return { spending, events, scrolled };
}

/** The app on w1 viewing s1, showing the tab keyed `key`. */
function showing(key: string | null): AppState {
  const workspaces = [{ id: "w1", label: "mine", sessions: [], agents: WORKSPACE_ROLES }];
  const envelope = {
    seq: 1,
    workspace: null,
    session: null,
    payload: { type: "catalog", agents: [], lanes: [], triggers: [], workspaces },
  };
  const served = reduce(INITIAL_STATE, { kind: "received", envelope, at: 0 } as AppEvent);
  const place = { ...served.place, workspace: "w1", session: "s1" };
  return reduce({ ...served, place, picker: { kind: "closed" } }, { kind: "tabShown", key });
}

test("u opens the breakdown on a conversational role's tab", () => {
  const { spending, events } = control();
  const [binding] = spending.keys(showing("architect"));

  expect(binding?.key).toBe("u");
  expect(binding?.description).toBe("Usage");
  binding?.run();
  expect(events).toEqual([{ kind: "spendingOpened" }]);
});

test.each<[string, AppState]>([
  ["on All", showing(null)],
  ["on a task role's tab", showing("coder")],
])("u binds nothing %s", (_, state) => {
  expect(control().spending.keys(state)).toEqual([]);
});

test("while it shows, j and k scroll it and esc closes it, as its button does", () => {
  const { spending, events, scrolled } = control();
  const keys = spending.openKeys();
  for (const key of ["j", "k", "esc"]) {
    const binding = keys.find((each) => each.key === key);
    if (binding === undefined) {
      throw new Error(`Nothing binds ${key}.`);
    }
    binding.run();
  }
  spending.close();

  expect(keys.map(({ key }) => key)).toEqual(["j", "k", "esc"]);
  expect(scrolled).toEqual([1, -1]);
  expect(events).toEqual([{ kind: "spendingClosed" }, { kind: "spendingClosed" }]);
});

test("its keys scroll nothing once its scroller has gone", () => {
  const { spending, scrolled } = control();
  spending.attach(null);
  spending.openKeys()[0]?.run();

  expect(scrolled).toEqual([]);
});

test("the key the usage button names is the one that opens the breakdown", () => {
  const keys = control().spending.keys(showing("architect"));
  expect(keys.map(({ key, description }) => [key, description])).toContainEqual([
    OPEN_SPENDING_KEY,
    "Usage",
  ]);
});
