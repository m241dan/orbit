/** How words that end with the keys doing them read: keyed titles and confirmation messages. */

/**
 * `what` ending with the keys doing it, in parentheses: a button or menu item's title with its
 * key, `Stop run (ctrl+s)`, or a confirmation's message with its whole hint,
 * `Delete "x"? … (y delete · n/esc cancel)`.
 */
export function wordKeyedTitle(what: string, keys: string): string {
  return `${what} (${keys})`;
}
