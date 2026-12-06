/** The keys a controller binds, which the page frame runs on the keys pressed. */

/**
 * A key, named as the TUI names it, and what it does; `whileTyping` if it works in an input, and
 * the `description` the footer shows it by, if it shows it.
 */
export interface Binding {
  readonly key: string;
  readonly run: () => void;
  readonly whileTyping?: boolean;
  readonly description?: string;
}
