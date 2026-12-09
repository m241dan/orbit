/**
 * Wording many views share, ported from `orbit.wording`: a count with its noun, and a list joined
 * in English.
 */

/**
 * `singular`, or `plural` (`singular` and an s by default) unless `count` is one: `fix`,
 * `fixes`.
 */
export function wordNoun(count: number, singular: string, plural = `${singular}s`): string {
  return count === 1 ? singular : plural;
}

/** `count` and its noun, as `wordNoun` words it: `1 coder`, `2 coders`, `2 fixes`. */
export function countNoun(count: number, singular: string, plural = `${singular}s`): string {
  return `${count} ${wordNoun(count, singular, plural)}`;
}

/** `words` joined in English, as `a`, `a and b` or `a, b and c`; empty for none. */
export function joinInWords(words: readonly string[]): string {
  if (words.length <= 1) {
    return words.join("");
  }
  return `${words.slice(0, -1).join(", ")} and ${words.at(-1)}`;
}
