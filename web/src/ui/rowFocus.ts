import { type RefObject, useEffect, useRef } from "react";

/**
 * The ref for a picker's list of rows, a list or a table's body, whose highlighted
 * (`aria-current`) row takes focus each time `highlighted` changes while a row of the list has it,
 * so the row a key moves the highlight to is the one `space` clicks; a row without a button, such as
 * a batch's repository not started yet, hands focus to the page holding the list instead, so no
 * other row's button keeps it. Focus anywhere else, such as a name box, stays put.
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

/**
 * Focus the row `highlighted` of `list`, or the focusable page holding it while that row has no
 * button, if a row of `list` has focus.
 */
function focusHighlightedRow(list: HTMLElement | null, highlighted: number): void {
  if (list?.contains(document.activeElement) !== true) {
    return;
  }
  const button = list.children[highlighted]?.querySelector("button");
  (button ?? list.closest<HTMLElement>("[tabindex]"))?.focus();
}
