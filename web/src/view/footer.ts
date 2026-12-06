/** The footer's keys, as `orbit.tui.footer` picks them from the bindings in force. */

/** A key the footer shows: its name, and what it does. */
export interface FooterKey {
  readonly key: string;
  readonly description: string;
}

/**
 * What the footer reads of a binding: its key, the `description` it shows it by, if it shows it,
 * and `whileTyping` if it works in an input.
 */
export interface BoundKey {
  readonly key: string;
  readonly description?: string;
  readonly whileTyping?: boolean;
}

/** Whether `binding` runs: any binding does, but while `typing`, only one that works in an input. */
export function worksWhileTyping(binding: BoundKey, typing: boolean): boolean {
  return !typing || binding.whileTyping === true;
}

/**
 * The keys the footer shows of `layers`, the selected window's first, then the app's: the
 * described bindings among those that run, the first of each key, and the first of each
 * description, in order; while `typing`, only those that work in an input run.
 */
export function listFooterKeys(
  layers: readonly (readonly BoundKey[])[],
  typing: boolean,
): FooterKey[] {
  const bindings = layers.flat().filter((binding) => worksWhileTyping(binding, typing));
  const running = firsts(bindings, (binding) => binding.key);
  const described = running.flatMap(({ key, description }) =>
    description === undefined ? [] : [{ key, description }],
  );
  return firsts(described, (shown) => shown.description);
}

/** The first of `items` with each `keyOf`, in order. */
function firsts<Item>(items: readonly Item[], keyOf: (item: Item) => string): Item[] {
  const keys = items.map(keyOf);
  return items.filter((_item, index) => keys.indexOf(keys[index] as string) === index);
}
