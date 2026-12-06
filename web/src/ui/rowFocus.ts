import { type RefObject, useEffect, useRef } from "react";

/**
 * The ref for a picker's list of rows, whose highlighted (`aria-current`) row takes focus each
 * time `highlighted` changes while a row of the list has it, so the row a key moves the
 * highlight to is the one `space` clicks; focus anywhere else, such as a name box, stays put.
 */
export function useFocusFollowingHighlight(
  highlighted: number,
): RefObject<HTMLUListElement | null> {
  const list = useRef<HTMLUListElement>(null);
  useEffect(() => {
    focusHighlightedRow(list.current, highlighted);
  }, [highlighted]);
  return list;
}

/** Focus the row `highlighted` of `list`, if a row of `list` has focus. */
function focusHighlightedRow(list: HTMLUListElement | null, highlighted: number): void {
  if (list?.contains(document.activeElement) !== true) {
    return;
  }
  list.children[highlighted]?.querySelector("button")?.focus();
}
