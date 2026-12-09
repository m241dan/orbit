/** Loading Flow's Three.js code, once, the first time a tab is drawn in 3D. */

import type { ThreeKit } from "./wiring";

/** What `importer` gives, imported once however often it's asked for, and again after a failure. */
export function makeLoader<T>(importer: () => Promise<T>): () => Promise<T> {
  let loading: Promise<T> | null = null;
  return () => {
    // A failed import (a network blip, `orbit web` restarting) is forgotten, so 3D can try again.
    loading ??= importer().catch((error: unknown) => {
      loading = null;
      throw error;
    });
    return loading;
  };
}

/** Flow's Three.js code, in a chunk of its own that the first page load doesn't fetch. */
export const loadThreeKit: () => Promise<ThreeKit> = makeLoader(() =>
  import("./kit").then((module) => module.kit),
);
