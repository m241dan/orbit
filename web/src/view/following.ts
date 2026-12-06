/** When the conversation follows the latest output, scrolling to it as entries arrive. */

/** How far from the bottom, in pixels, still counts as at it, for rounding in scroll offsets. */
const SLACK = 2;

/**
 * Whether a list scrolled `scrollTop` pixels down, showing `clientHeight` of its
 * `scrollHeight`, is at its bottom, where it follows the latest output; scrolled up, it stops.
 */
export function isAtBottom(scrollTop: number, clientHeight: number, scrollHeight: number): boolean {
  return scrollHeight - clientHeight - scrollTop <= SLACK;
}

/** Whether a list scrolled `scrollTop` pixels down is at its top, where earlier entries load. */
export function isAtTop(scrollTop: number): boolean {
  return scrollTop <= 0;
}

/**
 * How far down to scroll a list scrolled `viewTop` pixels down, showing `viewHeight` of it, so
 * that its item `itemHeight` tall, `itemTop` pixels down it, is in view: as little as it takes,
 * the item's top first, and not at all when it's in view.
 */
export function revealedTop(
  itemTop: number,
  itemHeight: number,
  viewTop: number,
  viewHeight: number,
): number {
  if (itemTop < viewTop) {
    return itemTop;
  }
  return Math.max(viewTop, itemTop + Math.min(itemHeight, viewHeight) - viewHeight);
}
