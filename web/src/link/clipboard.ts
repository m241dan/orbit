/** The system clipboard, which the detail pane copies its call to. */

/** Writes text to the clipboard, settling once it's written or refused. */
export interface Clipboard {
  writeText(text: string): Promise<void>;
}

/**
 * The browser's clipboard, read when it's written to, since pages without one have none: browsers
 * offer it only in secure contexts, so a page served over plain HTTP from another host than
 * `localhost` is refused with an error, as any throw is, rather than throwing.
 */
export const browserClipboard: Clipboard = {
  writeText: async (text) => {
    // Typed as always present, but undefined outside secure contexts.
    const clipboard: globalThis.Clipboard | undefined = navigator.clipboard;
    if (clipboard === undefined) {
      throw new Error("the browser offers no clipboard on this page");
    }
    return clipboard.writeText(text);
  },
};
