import { type RefObject, useEffect, useState } from "react";

/** The drawing area's size in pixels. */
export interface Size {
  readonly width: number;
  readonly height: number;
}

/** The size drawn at before the area is measured, or while it measures nothing, as in tests. */
export const DEFAULT_SIZE: Size = { width: 960, height: 540 };

/** The size `rect` measures, or the default while it measures nothing. */
function fitSize(rect: Size): Size {
  return rect.width > 0 && rect.height > 0
    ? { width: rect.width, height: rect.height }
    : DEFAULT_SIZE;
}

/** The size of the element `ref` holds, measured at once and again each time it's resized. */
export function useAreaSize(ref: RefObject<HTMLElement | null>): Size {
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
