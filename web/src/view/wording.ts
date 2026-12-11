/**
 * Wording many views share, ported from `orbit.wording`: a word's form for a count, a count with
 * its noun, a list joined in English, text cut to fit, and a commit's short hash.
 */

/**
 * The form of a word for `count`: `one` when it's one, else `many` (`one` and an s by default):
 * `fix`, `fixes`; `isn't`, `aren't`.
 */
export function wordByCount(count: number, one: string, many = `${one}s`): string {
  return count === 1 ? one : many;
}

/** `count` and its noun, as `wordByCount` words it: `1 coder`, `2 coders`, `2 fixes`. */
export function countNoun(count: number, singular: string, plural = `${singular}s`): string {
  return `${count} ${wordByCount(count, singular, plural)}`;
}

/** `words` joined in English, as `a`, `a and b` or `a, b and c`; empty for none. */
export function joinInWords(words: readonly string[]): string {
  if (words.length <= 1) {
    return words.join("");
  }
  return `${words.slice(0, -1).join(", ")} and ${words.at(-1)}`;
}

/**
 * `text`, or as much of it as fits `limit` characters with an ellipsis after it, counting code
 * points, so an emoji or other astral character counts as one.
 */
export function cutText(text: string, limit: number): string {
  const characters = [...text];
  return characters.length <= limit
    ? text
    : `${characters.slice(0, Math.max(0, limit - 1)).join("")}…`;
}

/** The first seven characters of `commit`, as the views show a commit's hash. */
export function shortenCommit(commit: string): string {
  return commit.slice(0, 7);
}
