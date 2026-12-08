import { useId, useState } from "react";
import type { TriggerEntry } from "../protocol";

/** The label of the toolbar's Triggers button and of the menu it opens. */
export const TRIGGERS_LABEL = "Triggers";

/**
 * The toolbar's Triggers button, left out while there are no `triggers`, opening a menu of them
 * by their labels while `enabled`, and closing it once it stops; choosing one closes the menu and
 * tells `onFire` its name.
 */
export function TriggerMenu({
  triggers,
  enabled,
  onFire,
}: {
  readonly triggers: readonly TriggerEntry[];
  readonly enabled: boolean;
  readonly onFire: (trigger: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const menu = useId();
  const offered = enabled && triggers.length > 0;
  if (open && !offered) {
    // Closed for good, so it doesn't open again once what covered the page goes.
    setOpen(false);
  }
  const shown = open && offered;
  const choose = (trigger: string) => {
    setOpen(false);
    onFire(trigger);
  };
  if (triggers.length === 0) {
    return null;
  }
  return (
    <div className="trigger-menu">
      <button
        type="button"
        className="tool-button"
        aria-haspopup="menu"
        aria-expanded={shown}
        aria-controls={menu}
        disabled={!offered}
        onClick={() => setOpen(!open)}
      >
        {TRIGGERS_LABEL}
      </button>
      {shown ? (
        <div id={menu} role="menu" aria-label={TRIGGERS_LABEL}>
          {triggers.map(({ name, label }) => (
            <button
              key={name}
              type="button"
              className="trigger-item"
              role="menuitem"
              onClick={() => choose(name)}
            >
              {label}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}
