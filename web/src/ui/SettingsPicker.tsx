import { useEffect, useId } from "react";
import { type Menu, SETTINGS_HINT } from "../view/settings";
import { useFocusFollowingHighlight } from "./rowFocus";

/**
 * A settings picker, a modal titled and listing as `menu` says, each option with the id it
 * resolves to muted beside it, the option `highlighted` and the one in force marked. Its
 * highlighted option takes focus as it opens, so its keys work even when it opens while typing,
 * and focus follows the highlight. A click on an option picks it, calling `onPick` with its
 * index, and focus moving to one calls `onHighlight`. The keys are the app's bindings.
 */
export function SettingsPicker({
  menu,
  highlighted,
  onPick,
  onHighlight,
}: {
  readonly menu: Menu;
  readonly highlighted: number;
  readonly onPick: (index: number) => void;
  readonly onHighlight: (index: number) => void;
}) {
  const titleId = useId();
  const list = useFocusFollowingHighlight(highlighted);
  // biome-ignore lint/correctness/useExhaustiveDependencies: only the option highlighted on opening takes focus here.
  useEffect(() => {
    list.current?.children[highlighted]?.querySelector("button")?.focus();
  }, []);
  return (
    <div className="backdrop">
      <div className="modal picker" role="dialog" aria-modal="true" aria-labelledby={titleId}>
        <h2 id={titleId}>{menu.title}</h2>
        <ul ref={list} className="rows" aria-label={menu.title}>
          {menu.options.map((option, index) => (
            <li key={option.label}>
              <button
                type="button"
                className={index === highlighted ? "row highlighted" : "row"}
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
    </div>
  );
}
