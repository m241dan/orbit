import type { FooterKey } from "../view/footer";

/** The label of the footer's list of keys. */
export const KEYS_LABEL = "Keys";

/** The footer at the very bottom, listing `keys`: each key's name and what it does. */
export function KeyFooter({ keys }: { readonly keys: readonly FooterKey[] }) {
  return (
    <ul className="keys" aria-label={KEYS_LABEL}>
      {keys.map(({ key, description }) => (
        <li key={key}>
          <kbd>{key}</kbd> {description}
        </li>
      ))}
    </ul>
  );
}
