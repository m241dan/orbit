export interface Clipboard {
  writeText(text: string): Promise<void>;
}

/**
 * Read when it's written to: browsers offer it only in secure contexts, and a page without one is
 * refused with an error rather than throwing.
 */
export const browserClipboard: Clipboard = {
  writeText: async (text) => {
    const clipboard: globalThis.Clipboard | undefined = navigator.clipboard;
    if (clipboard === undefined) {
      throw new Error("the browser offers no clipboard on this page");
    }
    return clipboard.writeText(text);
  },
};
