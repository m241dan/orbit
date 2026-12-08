import { type FocusEvent, useEffect, useId, useRef } from "react";
import { type Menu, SETTINGS_HINT } from "../view/settings";
import { useFocusFollowingHighlight } from "./rowFocus";

/**
 * A settings picker, a menu anchored above its chip in the composer, titled and listing as `menu`
 * says, each option with the id it resolves to muted beside it, the option `highlighted` and the
 * one in force marked. Its highlighted option takes focus as it opens, so its keys work even when
 * it opens while typing, and focus follows the highlight. A click on an option picks it, calling `onPick` with its
 * index, and focus moving to one calls `onHighlight`. A click outside it, or focus moving outside it,
 * calls `onClose`, so its keys are the only ones bound while it's open. The keys are the app's
 * bindings.
 */
export function SettingsPicker({
  menu,
  highlighted,
  onPick,
  onHighlight,
  onClose,
}: {
  readonly menu: Menu;
  readonly highlighted: number;
  readonly onPick: (index: number) => void;
  readonly onHighlight: (index: number) => void;
  readonly onClose: () => void;
}) {
  const titleId = useId();
  const list = useFocusFollowingHighlight(highlighted);
  const pane = useClosingOnClickOutside(onClose);
  // biome-ignore lint/correctness/useExhaustiveDependencies: only the option highlighted on opening takes focus here.
  useEffect(() => {
    list.current?.children[highlighted]?.querySelector("button")?.focus();
  }, []);
  return (
    <div
      ref={pane}
      className="menu-pop settings-menu"
      role="dialog"
      aria-labelledby={titleId}
      onBlur={(event) => closeOnFocusLeaving(event, onClose)}
    >
      <h2 id={titleId}>{menu.title}</h2>
      <ul ref={list} aria-label={menu.title}>
        {menu.options.map((option, index) => (
          <li key={option.label}>
            <button
              type="button"
              className={index === highlighted ? "mi highlighted" : "mi"}
              aria-current={index === highlighted ? "true" : undefined}
              aria-pressed={index === menu.current}
              onClick={() => onPick(index)}
              onFocus={() => onHighlight(index)}
            >
              {option.label}
              {option.id === null ? null : <span className="model-id">{`  ${option.id}`}</span>}
            </button>
          </li>
        ))}
      </ul>
      <p className="hint">{SETTINGS_HINT}</p>
    </div>
  );
}

/** The ref for a menu, whose `onClose` a pointer pressed anywhere outside it calls. */
function useClosingOnClickOutside(onClose: () => void) {
  const pane = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const closeOutside = (event: PointerEvent) => {
      if (!(event.target instanceof Node && pane.current?.contains(event.target) === true)) {
        onClose();
      }
    };
    document.addEventListener("pointerdown", closeOutside);
    return () => document.removeEventListener("pointerdown", closeOutside);
  }, [onClose]);
  return pane;
}

/**
 * Call `onClose` when the focus `event` moves out of the menu to somewhere else on the page; focus
 * leaving the page keeps the menu open.
 */
function closeOnFocusLeaving(event: FocusEvent<HTMLDivElement>, onClose: () => void): void {
  const next = event.relatedTarget;
  if (next !== null && !event.currentTarget.contains(next)) {
    onClose();
  }
}
