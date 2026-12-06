/** The footer's keys, as `orbit.tui.footer` picks them from the bindings in force. */

import type { Binding } from "../control/bindings";

/** A key the footer shows: its name, and what it does. */
export interface FooterKey {
  readonly key: string;
  readonly description: string;
}

/**
 * The keys the footer shows of `layers`, the selected window's first, then the app's: the
 * described bindings among those that run, the first of each key, and the first of each
 * description, in order.
 */
export function footerKeys(layers: readonly (readonly Binding[])[]): FooterKey[] {
  const bindings = layers.flat();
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
