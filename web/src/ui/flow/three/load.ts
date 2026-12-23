import type { ThreeKit } from "./wiring";

/** Imports once however often it's asked, and again after a failure. */
export function makeLoader<T>(importer: () => Promise<T>): () => Promise<T> {
  let loading: Promise<T> | null = null;
  return () => {
    loading ??= importer().catch((error: unknown) => {
      loading = null;
      throw error;
    });
    return loading;
  };
}

export const loadThreeKit: () => Promise<ThreeKit> = makeLoader(() =>
  import("./kit").then((module) => module.kit),
);
