export interface Media {
  matches(query: string): boolean;
  /** Tells `heard` now, then on each change, until the function returned is called. */
  watch(query: string, heard: (matches: boolean) => void): () => void;
}

/** A page without `matchMedia`, such as jsdom's, matches nothing and never changes. */
export const browserMedia: Media = {
  matches: (query) => typeof globalThis.matchMedia === "function" && matchMedia(query).matches,
  watch: (query, heard) => {
    if (typeof globalThis.matchMedia !== "function") {
      return () => {};
    }
    const list = matchMedia(query);
    const changed = (event: MediaQueryListEvent) => heard(event.matches);
    heard(list.matches);
    list.addEventListener("change", changed);
    return () => list.removeEventListener("change", changed);
  },
};
