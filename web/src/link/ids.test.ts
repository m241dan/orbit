import { randomId } from "./ids";

function feedBytes(bytes: (length: number) => Uint8Array): void {
  vi.stubGlobal("crypto", { getRandomValues: (array: Uint8Array) => bytes(array.length) });
}

function countingBytes(first: number): (length: number) => Uint8Array {
  return (length) => Uint8Array.from({ length }, (_, index) => (first + index) % 256);
}

afterEach(() => {
  vi.unstubAllGlobals();
});

test("fixed bytes make the UUID they spell, with version and variant set", () => {
  feedBytes(countingBytes(0));

  expect(randomId()).toBe("00010203-0405-4607-8809-0a0b0c0d0e0f");
});

test("bytes all set keep only the bits the version and variant leave", () => {
  feedBytes((length) => new Uint8Array(length).fill(0xff));

  expect(randomId()).toBe("ffffffff-ffff-4fff-bfff-ffffffffffff");
});

test("different bytes make different ids", () => {
  feedBytes(countingBytes(0));
  const first = randomId();
  feedBytes(countingBytes(1));

  expect(randomId()).not.toBe(first);
});

test("bytes of the wrong length are refused", () => {
  feedBytes((length) => new Uint8Array(length - 1));

  expect(() => randomId()).toThrow("A UUID takes 16 bytes, not 15.");
});

test("random ids are made without crypto.randomUUID", () => {
  const getRandomValues = crypto.getRandomValues.bind(crypto);
  vi.stubGlobal("crypto", { getRandomValues });

  const ids = [randomId(), randomId()];

  expect(ids[0]).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
  expect(ids[0]).not.toBe(ids[1]);
});
