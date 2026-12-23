import { type AppState, INITIAL_STATE, type WindowName } from "../state/app";
import { NOWHERE } from "../state/place";
import { FakeClock } from "../testing/fakes";
import { CLOSE_DETAIL_KEY, COPY_DETAIL_KEY, DetailPaneControl } from "./detail-keys";

function scrolling(): { control: DetailPaneControl; scrolled: number[] } {
  const control = new DetailPaneControl({
    dispatch: () => {},
    clipboard: { writeText: async () => {} },
    clock: new FakeClock(),
  });
  const scrolled: number[] = [];
  control.attach({ scrollBy: (lines) => scrolled.push(lines) });
  return { control, scrolled };
}

function openPane(selected: WindowName, active: boolean): AppState {
  return {
    ...INITIAL_STATE,
    place: { ...NOWHERE, workspace: "w1", session: "s1" },
    selected,
    detail: { kind: "open", focus: active ? "active" : "left", note: null },
  };
}

function press(control: DetailPaneControl, state: AppState, key: string): void {
  const binding = control.keys(state).find((each) => each.key === key);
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
  });

  expect(() => control.scroll(1)).not.toThrow();
});

test("scrolling the pane once it's let go does nothing", () => {
  const { control, scrolled } = scrolling();
  control.attach(null);

  control.scroll(1);

  expect(scrolled).toEqual([]);
});

test("J and K from the conversation ask the scroller to scroll down and up a line", () => {
  const { control, scrolled } = scrolling();
  const state = openPane("conversation", false);

  press(control, state, "J");
  press(control, state, "K");

  expect(scrolled).toEqual([1, -1]);
});

test("j and k on the active pane ask the scroller to scroll down and up a line", () => {
  const { control, scrolled } = scrolling();
  const state = openPane("detail", true);

  press(control, state, "j");
  press(control, state, "k");

  expect(scrolled).toEqual([1, -1]);
});

test("the active pane moves with j and k alone, leaving the arrows unbound", () => {
  const { control } = scrolling();

  expect(control.keys(openPane("detail", true)).map(({ key }) => key)).toEqual([
    "y",
    "j",
    "k",
    "esc",
  ]);
});

test("the keys the inspector's Copy and close buttons name are the ones the pane binds", () => {
  const { control } = scrolling();
  const keys = control.keys(openPane("detail", false));
  expect(keys.map(({ key, description }) => [key, description])).toEqual(
    expect.arrayContaining([
      [COPY_DETAIL_KEY, "Copy"],
      [CLOSE_DETAIL_KEY, "Close"],
    ]),
  );
});

test("from the conversation, j doesn't select the open pane", () => {
  const { control } = scrolling();

  expect(control.keys(openPane("conversation", false)).map(({ key }) => key)).not.toContain("j");
});

test("from the selected pane, k doesn't select the conversation", () => {
  const { control } = scrolling();

  expect(control.keys(openPane("detail", false)).map(({ key }) => key)).toEqual([
    "y",
    "enter",
    "esc",
  ]);
});
