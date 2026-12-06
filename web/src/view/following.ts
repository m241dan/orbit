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
