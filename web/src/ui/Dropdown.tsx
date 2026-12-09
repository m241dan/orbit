import { type ReactNode, useId, useState } from "react";
import { wordKeyedTitle } from "../view/keys";
import { Kbd } from "./Kbd";

/**
 * An item of a dropdown: its `id`, what it says, its key, if any, shown as a badge and in its
 * title, whether it's disabled, and what it does.
 */
export interface DropdownItem {
  readonly id: string;
  readonly label: string;
  readonly title: string;
  readonly key: string | null;
  readonly disabled: boolean;
  readonly act: () => void;
}

/** What the button opening a dropdown says and is called, and its classes. */
export interface DropdownButton {
  readonly content: ReactNode;
  readonly className: string;
  readonly title: string;
  readonly label?: string;
}

/**
 * A `button` opening a menu labelled `name` of `items` while `enabled`, closing it once it
 * stops; choosing an item closes the menu and does it.
 */
export function Dropdown({
  name,
  button,
  items,
  enabled,
}: {
  readonly name: string;
  readonly button: DropdownButton;
  readonly items: readonly DropdownItem[];
  readonly enabled: boolean;
}) {
  const [open, setOpen] = useState(false);
  const menu = useId();
  if (open && !enabled) {
    // Closed for good, so it doesn't open again once what covered the page goes.
    setOpen(false);
  }
  const shown = open && enabled;
  const choose = (item: DropdownItem) => () => {
    setOpen(false);
    item.act();
  };
  return (
    <div className="dropdown">
      <button
        type="button"
        className={button.className}
        title={button.title}
        aria-label={button.label}
        aria-haspopup="menu"
        aria-expanded={shown}
        aria-controls={menu}
        disabled={!enabled}
        onClick={() => setOpen(!open)}
      >
        {button.content}
      </button>
      {shown ? (
        <div id={menu} className="menu-pop" role="menu" aria-label={name}>
          {items.map((item) => (
            <button
              key={item.id}
              type="button"
              className="mi"
              role="menuitem"
              title={item.key === null ? item.title : wordKeyedTitle(item.title, item.key)}
              disabled={item.disabled}
              onClick={choose(item)}
            >
              {item.label}
              {item.key === null ? null : <Kbd name={item.key} />}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}
