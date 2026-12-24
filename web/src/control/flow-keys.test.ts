import { type AppEvent, type AppState, INITIAL_STATE } from "../state/app";
import { FLOW_WINDOW_KEY, NO_FLOW } from "../state/flow";
import { NOWHERE } from "../state/place";
import { FakePreferences } from "../testing/fakes";
import { FlowControl, SWITCH_VIEW_KEY } from "./flow-keys";

const VIEWING: AppState = {
  ...INITIAL_STATE,
  place: { ...NOWHERE, workspace: "w1", session: "s1" },
};

const IN_FLOW: AppState = { ...VIEWING, flow: { ...NO_FLOW, view: "flow" } };

function control(
  state: AppState = VIEWING,
  preferences = new FakePreferences(),
): {
  flow: FlowControl;
  events: AppEvent[];
} {
  const events: AppEvent[] = [];
  const dispatch = (event: AppEvent) => events.push(event);
  return { flow: new FlowControl({ dispatch, preferences, read: () => state }), events };
}

function keysIn(flow: FlowControl): string[] {
  return flow.keys().map(({ key }) => key);
}

function press(flow: FlowControl, key: string): void {
  flow
    .keys()
    .find((binding) => binding.key === key)
    ?.run();
}

test("showing the conversation, only alt+v is bound, switching to Flow, not while typing", () => {
  const { flow, events } = control();

  expect(keysIn(flow)).toEqual([SWITCH_VIEW_KEY]);
  expect(flow.keys()[0]?.whileTyping).toBeUndefined();
  press(flow, "alt+v");

  expect(events).toEqual([{ kind: "centreShown", view: "flow" }]);
});

test("with Flow shown, 1, 2 and 3 pick its tabs, j/k step, enter shows, alt+v switches back", () => {
  const { flow, events } = control(IN_FLOW);

  expect(keysIn(flow)).toEqual(["1", "2", "3", "j", "k", "enter", "alt+v"]);
  for (const key of ["3", "1", "2", "j", "k", "enter", "alt+v"]) {
    press(flow, key);
  }

  expect(events).toEqual([
    { kind: "flowTabShown", tab: "trace" },
    { kind: "flowTabShown", tab: "orbital" },
    { kind: "flowTabShown", tab: "metro" },
    { kind: "flowMoved", by: 1 },
    { kind: "flowMoved", by: -1 },
    { kind: "flowEntered" },
    { kind: "centreShown", view: "conversation" },
  ]);
});

test("the tool row's clicks pick the tab, the filter and a task", () => {
  const { flow, events } = control();

  flow.pickTab("trace");
  flow.filter("attention");
  flow.selectTask("8");
  flow.show("conversation");

  expect(events).toEqual([
    { kind: "flowTabShown", tab: "trace" },
    { kind: "flowFiltered", filter: "attention" },
    { kind: "flowSelected", id: "8" },
    { kind: "centreShown", view: "conversation" },
  ]);
});

test("choosing Session keeps the choice and shows it, with no key bound for it", () => {
  const preferences = new FakePreferences();
  const { flow, events } = control(IN_FLOW, preferences);

  flow.chooseWindow("session");

  expect(events).toEqual([{ kind: "flowWindowChosen", window: "session" }]);
  expect(preferences.read(FLOW_WINDOW_KEY)).toBe("session");
  expect(keysIn(flow)).toEqual(["1", "2", "3", "j", "k", "enter", "alt+v"]);
});
