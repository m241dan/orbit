/** The browser's media queries, which say how wide the window is and which theme the system has. */

/** Reads and watches a media query. */
export interface Media {
  /** Whether `query` matches now. */
  matches(query: string): boolean;
  /**
   * Tell `heard` whether `query` matches now, then each time that changes, until the function
   * returned is called.
   */
  watch(query: string, heard: (matches: boolean) => void): () => void;
}

/**
 * The browser's `matchMedia`, read when it's used, since pages without one, such as jsdom's,
 * match nothing and never change.
 */
export const browserMedia: Media = {
  // Typed as always present, but absent from some environments.
  matches: (query) => typeof globalThis.matchMedia === "function" && matchMedia(query).matches,
  watch: (query, heard) => {
    // Typed as always present, but absent from some environments.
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
