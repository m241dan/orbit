import { useEffect, useId, useRef } from "react";
import {
  CLOSE_SHORTCUTS_LABEL,
  NO_SHORTCUTS,
  SHORTCUTS_FILTER_LABEL,
  SHORTCUTS_NOTE,
  SHORTCUTS_TITLE,
  type ShortcutEntry,
  type ShortcutGroup,
  splitShortcutColumns,
} from "../view/shortcuts";
import { Kbd } from "./Kbd";

/**
 * The sheet of keyboard shortcuts, listing `groups`, already narrowed by `filter`, in three
 * columns, each group whole in one, its body scrolling under its head, each key as a badge, and a filter box holding `filter`, focused as it opens, whose text
 * goes to `onFilter`; its close button tells `onClose`. Its keys are bound on the page.
 */
export function ShortcutSheet({
  groups,
  filter,
  onFilter,
  onClose,
}: {
  readonly groups: readonly ShortcutGroup[];
  readonly filter: string;
  readonly onFilter: (text: string) => void;
  readonly onClose: () => void;
}) {
  const titleId = useId();
  const box = useRef<HTMLInputElement>(null);
  useEffect(() => {
    box.current?.focus();
  }, []);
  return (
    <div className="overlay">
      <div className="dialog shortcuts" role="dialog" aria-modal="true" aria-labelledby={titleId}>
        <div className="dialog-head shortcuts-head">
          <div className="shortcuts-title">
            <h2 id={titleId}>{SHORTCUTS_TITLE}</h2>
            <p>{SHORTCUTS_NOTE}</p>
          </div>
          <input
            ref={box}
            className="input"
            aria-label={SHORTCUTS_FILTER_LABEL}
            placeholder={SHORTCUTS_FILTER_LABEL}
            value={filter}
            onChange={(event) => onFilter(event.target.value)}
          />
          <button type="button" className="btn btn-ghost" onClick={onClose}>
            {CLOSE_SHORTCUTS_LABEL}
          </button>
        </div>
        <div className="dialog-body shortcuts-body">
          {groups.length === 0 ? <p className="hint">{NO_SHORTCUTS}</p> : drawColumns(groups)}
        </div>
      </div>
    </div>
  );
}

/** The sheet's three columns, each holding its run of `groups`. */
function drawColumns(groups: readonly ShortcutGroup[]) {
  return splitShortcutColumns(groups).map((column, index) => (
    // biome-ignore lint/suspicious/noArrayIndexKey: the columns are fixed, three in place
    <div key={index} className="shortcut-column">
      {column.map(drawGroup)}
    </div>
  ));
}

/** A group of the sheet: its title over its keys. */
function drawGroup(group: ShortcutGroup) {
  return (
    <section key={group.title} className="shortcut-group" aria-label={group.title}>
      <h3 className="nav-section">{group.title}</h3>
      <ul>{group.entries.map(drawEntry)}</ul>
    </section>
  );
}

/** An entry of a group, named for assistive technology by what it does and its keys. */
function drawEntry(shortcut: ShortcutEntry, index: number) {
  return (
    <li
      key={index}
      className="step"
      aria-label={`${shortcut.description}: ${shortcut.keys.join(", ")}`}
    >
      {shortcut.description}
      <span className="dur">
        {shortcut.keys.map((key) => (
          <Kbd key={key} name={key} />
        ))}
      </span>
    </li>
  );
}
