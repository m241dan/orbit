/** The browser's clipboard is written through `navigator.clipboard`, where the page has one. */

import { browserClipboard } from "./clipboard";

test("the browser's clipboard writes through navigator.clipboard", async () => {
  const writeText = vi.fn(async () => {});
  vi.stubGlobal("navigator", { clipboard: { writeText } });

  await browserClipboard.writeText("copied");

  expect(writeText).toHaveBeenCalledWith("copied");
  vi.unstubAllGlobals();
});

test("the browser's clipboard rejects, rather than throws, when the page has no clipboard", async () => {
  vi.stubGlobal("navigator", {});

  await expect(browserClipboard.writeText("x")).rejects.toThrow(
    "the browser offers no clipboard on this page",
  );
  vi.unstubAllGlobals();
});
