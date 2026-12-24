import { bindTabKeys, CYCLE_CONVERSATIONS_KEY } from "./tab-keys";

test("the key the prompt's recipient chip names is the one showing the next conversation", () => {
  const events: unknown[] = [];
  const binding = bindTabKeys((event) => events.push(event)).find(
    ({ key }) => key === CYCLE_CONVERSATIONS_KEY,
  );

  binding?.run();
  expect(events).toEqual([{ kind: "conversationsCycled" }]);
});

test("tab, shift+tab, alt+t and t are always bound", () => {
  const events: unknown[] = [];
  const bindings = bindTabKeys((event) => events.push(event));
  expect(bindings.map(({ key }) => key)).toEqual([
    "tab",
    "shift+tab",
    CYCLE_CONVERSATIONS_KEY,
    "t",
  ]);

  for (const binding of bindings) {
    binding.run();
  }
  expect(events).toEqual([
    { kind: "tabCycled", by: 1 },
    { kind: "tabCycled", by: -1 },
    { kind: "conversationsCycled" },
    { kind: "thinkingToggled" },
  ]);
});
