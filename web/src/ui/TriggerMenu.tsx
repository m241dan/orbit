import type { TriggerEntry } from "../protocol";
import { findTriggerKeyName } from "../state/triggers";
import { Dropdown } from "./Dropdown";
import { Icon } from "./Icon";

/** The label of the top bar's Triggers button and of the menu it opens. */
export const TRIGGERS_LABEL = "Triggers";

/**
 * The top bar's Triggers button, its bolt and chevron about its label, left out while there are
 * no `triggers`, opening a menu of them
 * by their labels, each with its key where it has one, while `enabled`, and closing it once it
 * stops; choosing one closes the menu and tells `onFire` its name.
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
  if (triggers.length === 0) {
    return null;
  }
  const items = triggers.map(({ name, label }) => ({
    id: name,
    label,
    title: label,
    key: findTriggerKeyName(name),
    disabled: false,
    act: () => onFire(name),
  }));
  return (
    <Dropdown
      name={TRIGGERS_LABEL}
      button={{
        content: (
          <>
            <Icon name="BOLT" />
            {TRIGGERS_LABEL}
            <Icon name="CHEVRON_DOWN" />
          </>
        ),
        className: "btn",
        title: TRIGGERS_LABEL,
      }}
      items={items}
      enabled={enabled}
    />
  );
}
