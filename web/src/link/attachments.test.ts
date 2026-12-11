/**
 * The attachment limits: each kind's fits in a message, and every extension is lower case; and
 * sizes in words, as the cases Python's tests share say them.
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
import cases from "./attachments.cases.json";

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

test.each(cases.sizes)("$size bytes read $words, as word_size says them", ({ size, words }) => {
  expect(wordSize(size)).toBe(words);
});
