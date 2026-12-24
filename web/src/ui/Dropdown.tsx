import { type ReactNode, useId, useState } from "react";
import { wordKeyedTitle } from "../view/keys";
import { Kbd } from "./Kbd";

export interface MenuItem {
  readonly id?: string;
  readonly label: string;
  readonly title?: string;
  readonly key?: string | null;
  readonly disabled: boolean;
  readonly act: () => void;
}

export interface MenuButton {
  readonly content: ReactNode;
  readonly className: string;
  readonly title?: string;
  readonly label?: string;
  readonly controls?: string;
  readonly disabled?: boolean;
}

export interface MenuControl {
  readonly open: boolean;
  readonly onOpen: (open: boolean) => void;
}

export function Menu({
  className,
  name,
  button,
  items,
  control: { open, onOpen },
  tabIndex,
}: {
  readonly className: string;
  readonly name: string;
  readonly button: MenuButton;
  readonly items: readonly MenuItem[];
  readonly control: MenuControl;
  readonly tabIndex?: number;
}) {
  const choose = (item: MenuItem) => () => {
    onOpen(false);
    item.act();
  };
  return (
    <div className={className}>
      <button
        type="button"
        tabIndex={tabIndex}
        className={button.className}
        title={button.title}
        aria-label={button.label}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={button.controls}
        disabled={button.disabled}
        onClick={() => onOpen(!open)}
      >
        {button.content}
      </button>
      {open ? (
        <div id={button.controls} className="menu-pop" role="menu" aria-label={name}>
          {items.map((item) => (
            <button
              key={item.id ?? item.label}
              type="button"
              className="mi"
              role="menuitem"
              tabIndex={tabIndex}
              title={wordItemTitle(item)}
              disabled={item.disabled}
              onClick={choose(item)}
            >
              {item.label}
              {item.key == null ? null : <Kbd name={item.key} />}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}

function wordItemTitle({ title, key }: MenuItem): string | undefined {
  return title === undefined || key == null ? title : wordKeyedTitle(title, key);
}

/** The menu closes once `enabled` stops. */
export function Dropdown({
  name,
  button,
  items,
  enabled,
}: {
  readonly name: string;
  readonly button: MenuButton;
  readonly items: readonly MenuItem[];
  readonly enabled: boolean;
}) {
  const [open, setOpen] = useState(false);
  const menu = useId();
  if (open && !enabled) {
    setOpen(false);
  }
  return (
    <Menu
      className="dropdown"
      name={name}
      button={{ ...button, controls: menu, disabled: !enabled }}
      items={items}
      control={{ open: open && enabled, onOpen: setOpen }}
    />
  );
}
