/**
 * Where a list's highlight goes when its rows change, ported from
 * `orbit.tui.view.common.kept_highlight`, for the session picker, the explorer and the batches.
 */

/**
 * Where the highlight on row `highlighted` of rows listing the keys `shown`, then a last row such
 * as `New session`, goes once the rows list the keys `keys` instead: on the key it was on, or,
 * once that's gone, on the row where it was, kept within the keys; on the last row if it was
 * there, or once no key is left.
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
  return index >= 0 ? index : Math.max(0, Math.min(highlighted, keys.length - 1));
}
