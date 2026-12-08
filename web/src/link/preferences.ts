/** The browser's storage, which keeps the user's preferences, such as the theme, between visits. */

/** Reads and writes a preference, a string kept by key. */
export interface Preferences {
  /** The preference kept under `key`, or null while none is. */
  read(key: string): string | null;
  /** Keep `value` under `key`, or drop it when the storage refuses. */
  write(key: string, value: string): void;
}

/**
 * The browser's `localStorage`, read when it's used, since a private window or a page whose
 * storage is turned off may throw on any use: storage that throws reads as empty, and a write it
 * refuses is dropped.
 */
export const browserPreferences: Preferences = {
  read: (key) => {
    try {
      return localStorage.getItem(key);
    } catch {
      return null;
    }
  },
  write: (key, value) => {
    try {
      localStorage.setItem(key, value);
    } catch {
      // Dropped: the choice still holds for this visit.
    }
  },
};
