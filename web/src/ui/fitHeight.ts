import { type RefObject, useEffect, useLayoutEffect, useRef } from "react";

/** Set `box`'s height to its content's as the browser lays it out, its CSS `max-height` the cap. */
function fitHeight(box: HTMLElement): void {
  box.style.height = "auto";
  box.style.height = `${box.scrollHeight}px`;
}

/**
 * Fit the height of the element `ref` holds to its content: each time its `text` changes, and
 * each time its width does, so text that wraps onto more or fewer lines grows or shrinks it.
 */
export function useFitHeight(ref: RefObject<HTMLElement | null>, text: string): void {
  // biome-ignore lint/correctness/useExhaustiveDependencies: the box refits each time its text changes.
  useLayoutEffect(() => {
    fitHeight(ref.current as HTMLElement);
  }, [ref, text]);
  const lastFittedWidth = useRef<number | null>(null);
  useEffect(() => {
    const box = ref.current;
    if (box === null || typeof ResizeObserver === "undefined") {
      return;
    }
    const observer = new ResizeObserver((entries) => {
      const resized = entries[0]?.contentRect.width;
      if (resized === undefined || resized === lastFittedWidth.current) {
        return;
      }
      lastFittedWidth.current = resized;
      fitHeight(box);
    });
    observer.observe(box);
    return () => observer.disconnect();
  }, [ref]);
}
