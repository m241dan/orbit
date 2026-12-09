/** Loading Flow's Three.js code: one import shared by every caller, and another after a failure. */

import { makeLoader } from "./load";

/** An importer that counts its calls, each settling when the test says. */
function makeGatedImporter(): {
  importer: () => Promise<string>;
  imports: () => number;
  settle: (outcome: { value: string } | { error: Error }) => void;
} {
  const pending: Array<{ resolve: (value: string) => void; reject: (error: Error) => void }> = [];
  return {
    importer: () =>
      new Promise<string>((resolve, reject) => {
        pending.push({ resolve, reject });
      }),
    imports: () => pending.length,
    settle: (outcome) => {
      const last = pending[pending.length - 1];
      if ("value" in outcome) last?.resolve(outcome.value);
      else last?.reject(outcome.error);
    },
  };
}

test("a failed import is forgotten so the next call imports again", async () => {
  const gated = makeGatedImporter();
  const load = makeLoader(gated.importer);

  const first = load();
  gated.settle({ error: new Error("chunk failed") });
  await expect(first).rejects.toThrow("chunk failed");

  const second = load();
  gated.settle({ value: "kit" });
  await expect(second).resolves.toBe("kit");
  expect(gated.imports()).toBe(2);
});

test("calls while an import is pending and after it resolves share one import", async () => {
  const gated = makeGatedImporter();
  const load = makeLoader(gated.importer);

  const first = load();
  const second = load();
  gated.settle({ value: "kit" });
  await expect(Promise.all([first, second])).resolves.toEqual(["kit", "kit"]);
  await expect(load()).resolves.toBe("kit");
  expect(gated.imports()).toBe(1);
});
