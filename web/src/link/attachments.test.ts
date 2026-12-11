/**
 * The attachment limits: each kind's fits in a message, and every extension is lower case; and
 * sizes in words.
 */

import {
  IMAGE_EXTENSIONS,
  MAX_FILES,
  MAX_IMAGE_BYTES,
  MAX_MESSAGE_BYTES,
  MAX_PDF_BYTES,
  MAX_PDF_PAGES,
  MAX_TEXT_BYTES,
  PDF_EXTENSIONS,
  TEXT_EXTENSIONS,
  wordSize,
} from "./attachments";

test("each kind's largest file fits in a message", () => {
  for (const limit of [MAX_TEXT_BYTES, MAX_PDF_BYTES, MAX_IMAGE_BYTES]) {
    expect(limit).toBeLessThanOrEqual(MAX_MESSAGE_BYTES);
  }
  expect(MAX_FILES).toBeGreaterThan(0);
  expect(MAX_PDF_PAGES).toBeGreaterThan(0);
});

test("every extension is lower case, with its dot", () => {
  for (const extension of [...TEXT_EXTENSIONS, ...PDF_EXTENSIONS, ...IMAGE_EXTENSIONS]) {
    expect(extension).toMatch(/^\.[a-z]+$/);
  }
});

test.each([
  [0, "0 B"],
  [999, "999 B"],
  [1_000, "1 KB"],
  [12_000, "12 KB"],
  [12_499, "12 KB"],
  [12_500, "13 KB"],
  [999_499, "999 KB"],
  [999_500, "1 MB"],
  [3_400_000, "3.4 MB"],
  [3_449_999, "3.4 MB"],
  [5_000_000, "5 MB"],
  [40_000_000, "40 MB"],
])("%i bytes read %s, as word_size says them", (size, words) => {
  expect(wordSize(size)).toBe(words);
});
