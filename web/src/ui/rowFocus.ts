import { type RefObject, useEffect, useRef } from "react";

/**
 * The highlighted row takes focus while a row of the list has it, so the row a key moves to is the
 * one `space` clicks; a row without a button hands focus to the page holding the list. Focus
 * elsewhere, such as a name box, stays put.
 */
export function useFocusFollowingHighlight<List extends HTMLElement = HTMLUListElement>(
  highlighted: number,
): RefObject<List | null> {
  const list = useRef<List>(null);
  useEffect(() => {
    focusHighlightedRow(list.current, highlighted);
  }, [highlighted]);
  return list;
}

function focusHighlightedRow(list: HTMLElement | null, highlighted: number): void {
  if (list?.contains(document.activeElement) !== true) {
    return;
  }
  const button = list.children[highlighted]?.querySelector("button");
  (button ?? list.closest<HTMLElement>("[tabindex]"))?.focus();
}
