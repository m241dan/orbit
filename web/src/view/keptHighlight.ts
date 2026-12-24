/**
 * The rows end with one past the keys, such as `New session`. A highlight whose key is gone stays
 * on its row, kept within the keys; on the last row once no key is left.
 */
export function keptHighlight(
  shown: readonly string[],
  highlighted: number,
  keys: readonly string[],
): number {
  const key = shown[highlighted];
  if (key === undefined) {
    return keys.length;
  }
  const index = keys.indexOf(key);
  return index >= 0 ? index : keepWithin(highlighted, keys.length);
}

export function keepWithin(index: number, count: number): number {
  return Math.max(0, Math.min(index, count - 1));
}

export function moveWithin(at: number, by: number, count: number): number {
  return at === -1 ? 0 : keepWithin(at + by, count);
}
