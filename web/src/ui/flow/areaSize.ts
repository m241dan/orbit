import { type RefObject, useEffect, useState } from "react";
import type { AreaSize } from "../../view/flow/orbital";

/** The size drawn at before the area is measured, or while it measures nothing, as in tests. */
export const DEFAULT_SIZE: AreaSize = { width: 960, height: 540 };

/** The size `rect` measures, or the default while it measures nothing. */
function fitSize(rect: AreaSize): AreaSize {
  return rect.width > 0 && rect.height > 0
    ? { width: rect.width, height: rect.height }
    : DEFAULT_SIZE;
}

/** The size of the element `ref` holds, measured at once and again each time it's resized. */
export function useAreaSize(ref: RefObject<HTMLElement | null>): AreaSize {
  const [size, setSize] = useState(DEFAULT_SIZE);
  useEffect(() => {
    const area = ref.current;
    if (area === null || typeof ResizeObserver === "undefined") {
      return;
    }
    setSize(fitSize(area.getBoundingClientRect()));
    const observer = new ResizeObserver((entries) => {
      const rect = entries[0]?.contentRect;
      setSize(rect === undefined ? DEFAULT_SIZE : fitSize(rect));
    });
    observer.observe(area);
    return () => observer.disconnect();
  }, [ref]);
  return size;
}
