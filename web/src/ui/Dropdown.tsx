import { type ReactNode, useId, useState } from "react";
import { wordKeyedTitle } from "../view/keys";
import { Kbd } from "./Kbd";

export interface DropdownItem {
  readonly id: string;
  readonly label: string;
  readonly title: string;
  readonly key: string | null;
  readonly disabled: boolean;
  readonly act: () => void;
}

export interface DropdownButton {
  readonly content: ReactNode;
  readonly className: string;
  readonly title: string;
  readonly label?: string;
}

/** The menu closes once `enabled` stops. */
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
