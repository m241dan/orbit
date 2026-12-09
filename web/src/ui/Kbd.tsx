/**
 * How assistive technology meets a key badge: `hidden`, on a button or menu item whose title
 * carries the key, or `read`, standing alone in running text that would lack it.
 */
export type KbdReading = "hidden" | "read";

/**
 * A key, `name`, as `docs/web/keys.md` names it (`ctrl+r`), as a badge; hidden from assistive
 * technology unless its `reading` is `read`, as a button's title carries the key.
 */
export function Kbd({
  name,
  reading = "hidden",
}: {
  readonly name: string;
  readonly reading?: KbdReading;
}) {
  return <kbd aria-hidden={reading === "hidden" ? "true" : undefined}>{name}</kbd>;
}

/** The title of a button or menu item that does `what`, ending with its `key`: `Stop run (ctrl+s)`. */
export function wordKeyedTitle(what: string, key: string): string {
  return `${what} (${key})`;
}
