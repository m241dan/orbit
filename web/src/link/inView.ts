/** The browser's intersection observer, which says how much of an element is in view. */

/**
 * Tell `heard` the share of `element` in view, from 0 to 1, once, as it next lays out, unless the
 * function returned is called first.
 */
export type MeasureInView = (element: Element, heard: (ratio: number) => void) => () => void;

/**
 * The browser's `IntersectionObserver`, read when it's used, since pages without one, such as
 * jsdom's, can't tell, so they hear 0 at once, the share that can't go unseen.
 */
export const measureInBrowser: MeasureInView = (element, heard) => {
  // Typed as always present, but absent from some environments.
  if (typeof globalThis.IntersectionObserver !== "function") {
    heard(0);
    return () => {};
  }
  const observer = new IntersectionObserver(
    ([entry]) => {
      observer.disconnect();
      heard(entry?.intersectionRatio ?? 0);
    },
    { threshold: [0, 0.5, 1] },
  );
  observer.observe(element);
  return () => observer.disconnect();
};
