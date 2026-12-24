import { type AppState, INITIAL_STATE } from "../state/app";
import { NOWHERE } from "../state/place";
import { FakeClock } from "../testing/fakes";
import { COPY_DETAIL_KEY, DetailPaneControl } from "./detail-keys";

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

const VIEWING: AppState = {
  ...INITIAL_STATE,
  place: { ...NOWHERE, workspace: "w1", session: "s1" },
};

const OPEN_PANE: AppState = { ...VIEWING, detail: { kind: "open", note: null } };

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

test("the closed pane binds no keys", () => {
  const { control } = scrolling();

  expect(control.keys(VIEWING)).toEqual([]);
});

test("the open pane binds y, J and K alone, leaving j, k, tab and enter to others", () => {
  const { control } = scrolling();

  expect(control.keys(OPEN_PANE).map(({ key }) => key)).toEqual(["y", "J", "K"]);
});

test("J and K ask the scroller to scroll down and up a line", () => {
  const { control, scrolled } = scrolling();

  press(control, OPEN_PANE, "J");
  press(control, OPEN_PANE, "K");

  expect(scrolled).toEqual([1, -1]);
});

test("the key the inspector's Copy button names is the one the pane binds", () => {
  const { control } = scrolling();
  const keys = control.keys(OPEN_PANE);
  expect(keys.map(({ key, description }) => [key, description])).toContainEqual([
    COPY_DETAIL_KEY,
    "Copy",
  ]);
});
