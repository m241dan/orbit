/** The system clipboard, which the detail pane copies its call to. */

/** Writes text to the clipboard, settling once it's written or refused. */
export interface Clipboard {
  writeText(text: string): Promise<void>;
}

/** The browser's clipboard, read when it's written to, since pages without one have none. */
export const browserClipboard: Clipboard = {
  writeText: (text) => navigator.clipboard.writeText(text),
};
