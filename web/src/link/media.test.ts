/** The browser's media queries are watched through `matchMedia`, where the page has one. */

import { browserMedia } from "./media";

afterEach(() => vi.unstubAllGlobals());

/** A `matchMedia` whose one list matches as `matches` does, its listeners kept. */
function makeMatchMedia(matches: boolean) {
  const listeners = new Set<(event: { matches: boolean }) => void>();
  const list = {
    matches,
    addEventListener: (_type: string, listener: (event: { matches: boolean }) => void) =>
      listeners.add(listener),
    removeEventListener: (_type: string, listener: (event: { matches: boolean }) => void) =>
      listeners.delete(listener),
  };
  const matchMedia = vi.fn(() => list);
  return { matchMedia, listeners };
}

test("a query watched is heard at once, then on each change, until the watch stops", () => {
  const { matchMedia, listeners } = makeMatchMedia(true);
  vi.stubGlobal("matchMedia", matchMedia);
  const heard: boolean[] = [];

  const stop = browserMedia.watch("(prefers-color-scheme: dark)", (matches) => heard.push(matches));
  for (const listener of listeners) {
    listener({ matches: false });
  }
  stop();

  expect(matchMedia).toHaveBeenCalledWith("(prefers-color-scheme: dark)");
  expect(heard).toEqual([true, false]);
  expect(listeners.size).toBe(0);
});

test("a page without matchMedia matches nothing and hears nothing", () => {
  vi.stubGlobal("matchMedia", undefined);
  const heard: boolean[] = [];

  const stop = browserMedia.watch("(width < 1100px)", (matches) => heard.push(matches));
  stop();

  expect(heard).toEqual([]);
});
