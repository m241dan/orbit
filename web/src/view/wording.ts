export function wordByCount(count: number, one: string, many = `${one}s`): string {
  return count === 1 ? one : many;
}

export function countNoun(count: number, singular: string, plural = `${singular}s`): string {
  return `${count} ${wordByCount(count, singular, plural)}`;
}

export function joinInWords(words: readonly string[]): string {
  if (words.length <= 1) {
    return words.join("");
  }
  return `${words.slice(0, -1).join(", ")} and ${words.at(-1)}`;
}

export function cutText(text: string, limit: number): string {
  const characters = [...text];
  return characters.length <= limit
    ? text
    : `${characters.slice(0, Math.max(0, limit - 1)).join("")}…`;
}

export function shortenCommit(commit: string): string {
  return commit.slice(0, 7);
}
