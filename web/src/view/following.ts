const SLACK = 2;

export function isAtBottom(scrollTop: number, clientHeight: number, scrollHeight: number): boolean {
  return scrollHeight - clientHeight - scrollTop <= SLACK;
}

export function isAtTop(scrollTop: number): boolean {
  return scrollTop <= 0;
}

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
