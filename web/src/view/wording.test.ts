/** The wording many views share: a word's form for a count, a count with its noun, a list. */

import { countNoun, joinInWords, wordByCount } from "./wording";

test.each([
  [1, "coder", undefined, "1 coder"],
  [2, "coder", undefined, "2 coders"],
  [0, "coder", undefined, "0 coders"],
  [1, "fix", "fixes", "1 fix"],
  [3, "repository", "repositories", "3 repositories"],
])("%d of %j (plural %j) counts as %j", (count, singular, plural, words) => {
  expect(countNoun(count, singular, plural)).toBe(words);
});

test("a noun alone is plural unless its count is one", () => {
  expect([wordByCount(1, "match", "matches"), wordByCount(0, "match", "matches")]).toEqual([
    "match",
    "matches",
  ]);
});

test("a verb agrees with its count", () => {
  expect([wordByCount(1, "isn't", "aren't"), wordByCount(2, "isn't", "aren't")]).toEqual([
    "isn't",
    "aren't",
  ]);
});

test("no words join into nothing", () => {
  expect(joinInWords([])).toBe("");
});
