/** The keys of the web app's keys table that no journey presses yet. */

/**
 * The keys in the first column of `docs/web/keys.md` that no journey is tagged `@key:` with.
 * `src/keys-journeys.test.ts` fails on a key both here and tagged, so this list only shrinks: a
 * journey written for one of these keys takes it off.
 */
export const UNJOURNEYED_KEYS: readonly string[] = [
  // Running and stopping.
  "ctrl+x",
  "ctrl+f",
  // Left to the browser, which copies the selection.
  "ctrl+c",
  // Moving up in the pickers, lists and the conversation.
  "up",
  // Answering no to a confirm, the takeover modal or a batch view's question.
  "n",
  // Moving between windows, and up a directory in the explorer.
  "h",
  // Denying in the approval modal.
  "d",
  // The tab before, in the conversation and the task editor.
  "shift+tab",
  // Scrolling the detail pane from the conversation.
  "J",
  "K",
  // Narrowing the task list by lane.
  "L",
  // Nothing in the prompt.
  "shift+enter",
  // Stopping a batch now.
  "S",
  // Showing hidden directories in the explorer.
  ".",
];
