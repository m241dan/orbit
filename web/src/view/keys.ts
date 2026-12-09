/** How words that end with the keys doing them read: keyed titles and confirmation messages. */

/** The title of a button or menu item that does `what`, ending with its `key`: `Stop run (ctrl+s)`. */
export function wordKeyedTitle(what: string, key: string): string {
  return `${what} (${key})`;
}
