/** The wording many views share: a word's form for a count, a count with its noun, a list, a cut, a commit. */

import { countNoun, cutText, joinInWords, shortenCommit, wordByCount } from "./wording";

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

test.each<[string, number, string]>([
  ["#7 token bucket", 20, "#7 token bucket"],
  ["#7 token bucket", 15, "#7 token bucket"],
  ["#7 token bucket", 8, "#7 toke…"],
  ["#7 token bucket", 1, "…"],
  ["#7 token bucket", 0, "…"],
  ["", 0, ""],
  ["日本語", 2, "日…"],
  ["🚀🚀🚀", 3, "🚀🚀🚀"],
  ["🚀🚀🚀🚀", 3, "🚀🚀…"],
])("%j cut to %d characters reads %j", (text, limit, expected) => {
  expect(cutText(text, limit)).toBe(expected);
});

test("a full commit hash shortens to its first seven characters", () => {
  expect(shortenCommit("0123456789abcdef0123456789abcdef01234567")).toBe("0123456");
});

test("a commit hash already shorter than seven characters stays as it is", () => {
  expect(shortenCommit("abc12")).toBe("abc12");
});
