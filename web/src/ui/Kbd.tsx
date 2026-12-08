/**
 * A key, `name`, as `docs/web/keys.md` names it (`ctrl+r`), as a badge on a button or menu item;
 * hidden from assistive technology, as the button's title carries the key.
 */
export function Kbd({ name }: { readonly name: string }) {
  // biome-ignore lint/a11y/noAriaHiddenOnFocusable: a kbd takes no focus; the title carries the key.
  return <kbd aria-hidden="true">{name}</kbd>;
}

/** The title of a button or menu item that does `what`, ending with its `key`: `Stop run (ctrl+s)`. */
export function wordKeyedTitle(what: string, key: string): string {
  return `${what} (${key})`;
}
