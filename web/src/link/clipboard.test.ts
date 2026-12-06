/** The browser's clipboard is written through `navigator.clipboard`. */

import { browserClipboard } from "./clipboard";

test("the browser's clipboard writes through navigator.clipboard", async () => {
  const writeText = vi.fn(async () => {});
  vi.stubGlobal("navigator", { clipboard: { writeText } });

  await browserClipboard.writeText("copied");

  expect(writeText).toHaveBeenCalledWith("copied");
  vi.unstubAllGlobals();
});
