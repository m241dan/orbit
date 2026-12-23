/** Tells `heard` once, as the element next lays out, unless the function returned is called first. */
export type MeasureInView = (element: Element, heard: (ratio: number) => void) => () => void;

/** A page without `IntersectionObserver`, such as jsdom's, hears 0 at once. */
export const measureInBrowser: MeasureInView = (element, heard) => {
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
