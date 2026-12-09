/** The browser's WebGL is found by asking a canvas for a context. */

import { checkWebGL } from "./webgl";

/** A canvas giving `contexts` by name, nothing for any other. */
function makeCanvas(contexts: Record<string, object>): () => HTMLCanvasElement {
  return () => ({ getContext: (name: string) => contexts[name] ?? null }) as HTMLCanvasElement;
}

test.each<[string, Record<string, object>, string]>([
  ["a canvas giving WebGL 2", { webgl2: {} }, "available"],
  ["a canvas giving only WebGL 1", { webgl: {} }, "available"],
  ["a canvas giving neither", {}, "missing"],
])("%s has WebGL %s", (_, contexts, support) => {
  expect(checkWebGL(makeCanvas(contexts))).toBe(support);
});

test("a canvas that throws has WebGL missing", () => {
  const throwing = () => {
    throw new Error("no canvas");
  };

  expect(checkWebGL(throwing)).toBe("missing");
});

test("jsdom's own canvas has WebGL missing", () => {
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);

  expect(checkWebGL()).toBe("missing");
  vi.restoreAllMocks();
});
