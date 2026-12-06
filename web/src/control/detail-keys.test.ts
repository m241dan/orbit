/** The detail pane's controller, apart from the app. */

import { FakeClock } from "../testing/fakes";
import { DetailPaneControl } from "./detail-keys";

test("scrolling the pane before it's shown does nothing", () => {
  const control = new DetailPaneControl({
    dispatch: () => {},
    clipboard: { writeText: async () => {} },
    clock: new FakeClock(),
  });

  expect(() => control.scroll(1)).not.toThrow();
});
