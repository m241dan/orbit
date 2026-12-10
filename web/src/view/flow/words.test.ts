/** Flow's shared words: the note on the earlier tasks a drawing leaves out. */

import { wordEarlier, wordLandedEarlier } from "./words";

test("no earlier tasks left out make no note", () => {
  expect(wordEarlier(0, "Metro", 30)).toBeNull();
});

test("one earlier task left out is worded in the singular, with its keeper and limit", () => {
  expect(wordEarlier(1, "the waterfall", 30)).toBe(
    "1 earlier task isn't shown; the waterfall keeps the latest 30.",
  );
});

test("many earlier tasks left out are worded in the plural, with their keeper and limit", () => {
  expect(wordEarlier(4, "Metro", 12)).toBe(
    "4 earlier tasks aren't shown; Metro keeps the latest 12.",
  );
});

test("a tab's summary of the work landed before the window counts it", () => {
  expect(wordLandedEarlier(3)).toBe("3 landed earlier");
});
