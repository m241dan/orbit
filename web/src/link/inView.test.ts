/** How much of an element is in view is measured once through `IntersectionObserver`. */

import { measureInBrowser } from "./inView";

afterEach(() => vi.unstubAllGlobals());

/** An `IntersectionObserver` whose observers are kept, each telling its callback by hand. */
function makeObserver() {
  const made: {
    readonly callback: (entries: { intersectionRatio: number }[]) => void;
    readonly observed: Element[];
    disconnected: number;
  }[] = [];
  class FakeObserver {
    readonly #made: (typeof made)[number];

    constructor(callback: (entries: { intersectionRatio: number }[]) => void) {
      this.#made = { callback, observed: [], disconnected: 0 };
      made.push(this.#made);
    }

    observe(element: Element): void {
      this.#made.observed.push(element);
    }

    disconnect(): void {
      this.#made.disconnected += 1;
    }
  }
  return { FakeObserver, made };
}

test("an element measured is heard once with its ratio in view, and the observer stops", () => {
  const { FakeObserver, made } = makeObserver();
  vi.stubGlobal("IntersectionObserver", FakeObserver);
  const element = document.createElement("div");
  const heard: number[] = [];

  measureInBrowser(element, (ratio) => heard.push(ratio));
  made[0]?.callback([{ intersectionRatio: 0.4 }]);

  expect(made[0]?.observed).toEqual([element]);
  expect(heard).toEqual([0.4]);
  expect(made[0]?.disconnected).toBe(1);
});

test("an observer telling no entry is heard as 0", () => {
  const { FakeObserver, made } = makeObserver();
  vi.stubGlobal("IntersectionObserver", FakeObserver);
  const heard: number[] = [];

  measureInBrowser(document.createElement("div"), (ratio) => heard.push(ratio));
  made[0]?.callback([]);

  expect(heard).toEqual([0]);
});

test("a measure stopped before it lays out stops the observer", () => {
  const { FakeObserver, made } = makeObserver();
  vi.stubGlobal("IntersectionObserver", FakeObserver);

  const stop = measureInBrowser(document.createElement("div"), () => {});
  stop();

  expect(made[0]?.disconnected).toBe(1);
});

test("a page without IntersectionObserver hears 0 at once", () => {
  vi.stubGlobal("IntersectionObserver", undefined);
  const heard: number[] = [];

  const stop = measureInBrowser(document.createElement("div"), (ratio) => heard.push(ratio));
  stop();

  expect(heard).toEqual([0]);
});
