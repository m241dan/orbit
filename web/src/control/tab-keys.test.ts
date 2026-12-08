/** The conversation's tab keys, apart from the app. */

import { bindTabKeys, CYCLE_CONVERSATIONS_KEY } from "./tab-keys";

test("the key the prompt's recipient chip names is the one showing the next conversation", () => {
  const events: unknown[] = [];
  const binding = bindTabKeys((event) => events.push(event), null).find(
    ({ key }) => key === CYCLE_CONVERSATIONS_KEY,
  );

  binding?.run();
  expect(events).toEqual([{ kind: "conversationsCycled" }]);
});
