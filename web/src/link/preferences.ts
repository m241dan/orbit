export interface Preferences {
  read(key: string): string | null;
  /** Drops `value` when the storage refuses it, rather than throwing. */
  write(key: string, value: string): void;
}

/** Storage that throws, as in a private window, reads as empty and drops what's written. */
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
    } catch {}
  },
};
