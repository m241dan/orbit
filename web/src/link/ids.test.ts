/** Command ids, made without a secure context. */

import { ID_BYTES, randomId, uuidFrom } from "./ids";

/** `ID_BYTES` bytes, counting up from `first`. */
function countingBytes(first: number): Uint8Array {
  return Uint8Array.from({ length: ID_BYTES }, (_, index) => (first + index) % 256);
}

afterEach(() => {
  vi.unstubAllGlobals();
});

test("fixed bytes make the UUID they spell, with version and variant set", () => {
  expect(uuidFrom(countingBytes(0))).toBe("00010203-0405-4607-8809-0a0b0c0d0e0f");
});

test("bytes all set keep only the bits the version and variant leave", () => {
  expect(uuidFrom(new Uint8Array(ID_BYTES).fill(0xff))).toBe(
    "ffffffff-ffff-4fff-bfff-ffffffffffff",
  );
});

test("different bytes make different ids", () => {
  expect(uuidFrom(countingBytes(0))).not.toBe(uuidFrom(countingBytes(1)));
});

test("bytes of the wrong length are refused", () => {
  expect(() => uuidFrom(new Uint8Array(15))).toThrow("A UUID takes 16 bytes, not 15.");
});

test("random ids are made without crypto.randomUUID", () => {
  const getRandomValues = crypto.getRandomValues.bind(crypto);
  vi.stubGlobal("crypto", { getRandomValues });

  const ids = [randomId(), randomId()];

  expect(ids[0]).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
  expect(ids[0]).not.toBe(ids[1]);
});
