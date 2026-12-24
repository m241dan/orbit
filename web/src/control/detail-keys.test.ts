import { type AppEvent, type AppState, INITIAL_STATE, reduce } from "../state/app";
import { NOWHERE } from "../state/place";
import { FakeClock } from "../testing/fakes";
import { COPY_DETAIL_KEY, DetailPaneControl } from "./detail-keys";

function scrolling(state: AppState = INITIAL_STATE): {
  control: DetailPaneControl;
  scrolled: number[];
} {
  const control = new DetailPaneControl({
    dispatch: () => {},
    clipboard: { writeText: async () => {} },
    clock: new FakeClock(),
    read: () => state,
  });
  const scrolled: number[] = [];
  control.attach({ scrollBy: (lines) => scrolled.push(lines) });
  return { control, scrolled };
}

const VIEWING: AppState = {
  ...INITIAL_STATE,
  place: { ...NOWHERE, workspace: "w1", session: "s1" },
};

const OPEN_PANE: AppState = { ...VIEWING, detail: { kind: "open", note: null } };

function press(control: DetailPaneControl, key: string): void {
  const binding = control.keys().find((each) => each.key === key);
  if (binding === undefined) {
    throw new Error(`Nothing binds ${key}.`);
  }
  binding.run();
}

test("scrolling the pane before it's shown does nothing", () => {
  const control = new DetailPaneControl({
    dispatch: () => {},
    clipboard: { writeText: async () => {} },
    clock: new FakeClock(),
    read: () => INITIAL_STATE,
  });

  expect(() => control.scroll(1)).not.toThrow();
});

test("scrolling the pane once it's let go does nothing", () => {
  const { control, scrolled } = scrolling();
  control.attach(null);

  control.scroll(1);

  expect(scrolled).toEqual([]);
});

test("the closed pane binds no keys", () => {
  const { control } = scrolling(VIEWING);

  expect(control.keys()).toEqual([]);
});

test("the open pane binds y, J and K alone, leaving j, k, tab and enter to others", () => {
  const { control } = scrolling(OPEN_PANE);

  expect(control.keys().map(({ key }) => key)).toEqual(["y", "J", "K"]);
});

test("J and K ask the scroller to scroll down and up a line", () => {
  const { control, scrolled } = scrolling(OPEN_PANE);

  press(control, "J");
  press(control, "K");

  expect(scrolled).toEqual([1, -1]);
});

test("the key the inspector's Copy button names is the one the pane binds", () => {
  const { control } = scrolling(OPEN_PANE);
  const keys = control.keys();
  expect(keys.map(({ key, description }) => [key, description])).toContainEqual([
    COPY_DETAIL_KEY,
    "Copy",
  ]);
});

function openOnCall(): AppState {
  const events = [
    {
      kind: "received",
      envelope: {
        seq: 1,
        payload: {
          type: "catalog",
          agents: [],
          lanes: [],
          triggers: [],
          workspaces: [
            { id: "w1", label: "w1", sessions: [{ id: "s1", name: "s1", active: true }] },
          ],
        },
      },
      at: 0,
    },
    { kind: "attachSent", attach: { type: "attach", workspace: "w1", session: "s1" } },
    {
      kind: "received",
      envelope: {
        seq: 2,
        workspace: "w1",
        payload: {
          type: "snapshot",
          session: { id: "s1", name: "s1" },
          transcript: [
            {
              seq: 1,
              session: "s1",
              payload: {
                type: "tool_call_started",
                agent_id: null,
                turn_id: "u1",
                call_id: "k1",
                name: "Read",
                arguments: { file_path: "a.py" },
              },
            },
          ],
        },
      },
      at: 0,
    },
    { kind: "markMoved", by: -1 },
    { kind: "conversationEntered" },
  ] as AppEvent[];
  return events.reduce(reduce, INITIAL_STATE);
}

test("a copy bound before the state changes copies the call the state marks when it runs", () => {
  const copied: string[] = [];
  const shown = { state: OPEN_PANE };
  const control = new DetailPaneControl({
    dispatch: () => {},
    clipboard: { writeText: async (text) => void copied.push(text) },
    clock: new FakeClock(),
    read: () => shown.state,
  });
  const copy = control.keys().find(({ key }) => key === COPY_DETAIL_KEY);

  shown.state = openOnCall();
  copy?.run();

  expect(copied).toHaveLength(1);
  expect(copied[0]).toContain("a.py");
});
