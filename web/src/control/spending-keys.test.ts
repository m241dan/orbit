/** The breakdown of usage by role's controller, apart from the app. */

import { type AppEvent, type AppState, INITIAL_STATE, reduce } from "../state/app";
import { WORKSPACE_ROLES } from "../testing/tabs";
import { SpendingControl } from "./spending-keys";

/** A controller recording what it dispatches and what it asks its scroller to scroll by. */
function control(): { spending: SpendingControl; events: AppEvent[]; scrolled: number[] } {
  const events: AppEvent[] = [];
  const spending = new SpendingControl({ dispatch: (event) => events.push(event) });
  const scrolled: number[] = [];
  spending.attach({ scrollBy: (lines) => scrolled.push(lines) });
  return { spending, events, scrolled };
}

/** The app on w1 viewing s1, if `viewed`, showing the tab keyed `key`. */
function showing(key: string | null, viewed = true): AppState {
  const workspaces = [{ id: "w1", label: "mine", sessions: [], agents: WORKSPACE_ROLES }];
  const envelope = {
    seq: 1,
    workspace: null,
    session: null,
    payload: { type: "catalog", agents: [], lanes: [], triggers: [], workspaces },
  };
  const served = reduce(INITIAL_STATE, { kind: "received", envelope, at: 0 } as AppEvent);
  const place = { ...served.place, workspace: "w1", session: viewed ? "s1" : null };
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
  ["viewing no session", showing("planner", false)],
  [
    "with the workspace picker open",
    { ...showing("planner"), picker: { kind: "open", highlighted: 0, note: null } },
  ],
])("u binds nothing %s", (_, state) => {
  expect(control().spending.keys(state)).toEqual([]);
});

test("while it shows, j and k scroll it and esc closes it, as its button does", () => {
  const { spending, events, scrolled } = control();
  const keys = spending.openKeys();
  for (const key of ["j", "k", "esc"]) {
    keys.find((binding) => binding.key === key)?.run();
  }
  spending.close();

  expect(scrolled).toEqual([1, -1]);
  expect(events).toEqual([{ kind: "spendingClosed" }, { kind: "spendingClosed" }]);
});

test("its keys scroll nothing once its scroller has gone", () => {
  const { spending, scrolled } = control();
  spending.attach(null);
  spending.openKeys()[0]?.run();

  expect(scrolled).toEqual([]);
});
