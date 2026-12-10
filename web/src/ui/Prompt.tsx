import { type ReactNode, useCallback, useId, useRef } from "react";
import { type PromptFocus, SEND_KEY } from "../control/prompt-keys";
import { CYCLE_CONVERSATIONS_KEY } from "../control/tab-keys";
import { wordKeyedTitle } from "../view/keys";
import type { Seat } from "../view/prompt";
import { RECIPIENT_LABEL, SEND_LABEL } from "../view/prompt";
import {
  type LinePart,
  PICKER_KEYS_BY_KIND,
  PICKER_NAMES,
  type PickerKind,
} from "../view/settings";
import { SHORTCUTS_HINT } from "../view/shortcuts";
import { Avatar } from "./EntryView";
import { useFitHeight } from "./fitHeight";
import { Icon } from "./Icon";
import { Kbd } from "./Kbd";

/** What focuses `box`, its cursor at the end, and lets it go. */
function bindFocus(box: HTMLTextAreaElement): PromptFocus {
  return {
    focus: () => {
      box.focus();
      box.setSelectionRange(box.value.length, box.value.length);
    },
    blur: () => box.blur(),
  };
}

/** A settings picker open over the composer: which it is, `picker`, and its menu, `node`. */
export interface OpenMenu {
  readonly picker: PickerKind;
  readonly node: ReactNode;
}

/** What a click on each of the composer's controls does. */
export interface ComposerActions {
  /** Talk to the next conversational role, as `alt+t` does. */
  readonly onRecipient: () => void;
  /** Open the settings picker `picker`, as its key does. */
  readonly onSettings: (picker: PickerKind) => void;
  /** Send the prompt, as `enter` does. */
  readonly onSend: () => void;
}

/**
 * The composer at the foot of the centre column, under the `banners`: its text box, labelled
 * `title`, holding `text` and saying `placeholder` while it's empty, then a row with the chip of
 * the `seat` it talks to, the `settings` chips once there are any, the `menu` open anchored at
 * its chip, and the send button, each doing what `actions` says; under it a note saying `title`
 * and the refusal `note`, if there is one. It's outlined while it's `selected`, and its text box
 * wraps its text and grows a line at a time up to eight, then scrolls, refitting as its width
 * changes. Typing or pasting calls
 * `onType` with the text, focusing it `onSelect`, and what focuses it goes to `onBox`, and `null`
 * once it's gone. Its keys are the app's bindings, so `enter` sends rather than typing a newline.
 */
export function Prompt({
  banners,
  title,
  placeholder,
  text,
  note,
  selected,
  seat,
  settings,
  menu,
  actions,
  onBox,
  onType,
  onSelect,
}: {
  readonly banners: ReactNode;
  readonly title: string;
  readonly placeholder: string;
  readonly text: string;
  readonly note: string | null;
  readonly selected: boolean;
  readonly seat: Seat;
  readonly settings: readonly LinePart[] | null;
  readonly menu: OpenMenu | null;
  readonly actions: ComposerActions;
  readonly onBox: (focus: PromptFocus | null) => void;
  readonly onType: (text: string) => void;
  readonly onSelect: () => void;
}) {
  const boxId = useId();
  const box = useRef<HTMLTextAreaElement | null>(null);
  const attached = useCallback(
    (element: HTMLTextAreaElement | null) => {
      box.current = element;
      onBox(element === null ? null : bindFocus(element));
    },
    [onBox],
  );
  useFitHeight(box, text);
  return (
    <section className="composer-wrap">
      {banners}
      <div className={`composer${selected ? " selected" : ""}`}>
        <textarea
          id={boxId}
          ref={attached}
          rows={1}
          placeholder={placeholder}
          value={text}
          onChange={(event) => onType(event.target.value)}
          onFocus={onSelect}
        />
        <div className="composer-row">
          <button
            type="button"
            className="chip recipient"
            title={wordKeyedTitle(RECIPIENT_LABEL, CYCLE_CONVERSATIONS_KEY)}
            onClick={actions.onRecipient}
          >
            <Avatar role={seat.name} />
            <b>{seat.label}</b>
          </button>
          <SettingsChips parts={settings ?? []} menu={menu} onSettings={actions.onSettings} />
          <span className="spacer" />
          <button
            type="button"
            className="send"
            title={wordKeyedTitle(SEND_LABEL, SEND_KEY)}
            aria-label={SEND_LABEL}
            onClick={actions.onSend}
          >
            <Icon name="SEND" />
          </button>
        </div>
      </div>
      <div className="composer-note">
        <label htmlFor={boxId}>{title}</label>
        {note === null ? null : (
          <span className="prompt-note" role="alert">
            {note}
          </span>
        )}
        <span className="shortcuts-hint">
          {SHORTCUTS_HINT.before} <Kbd name={SHORTCUTS_HINT.key} reading="read" />{" "}
          {SHORTCUTS_HINT.after}
        </span>
      </div>
    </section>
  );
}

/**
 * The settings chips, one per part of `parts`, each titled with its key, a click calling
 * `onSettings` with its picker; the `menu` open shows anchored at its chip, or at the row's end
 * when no chip shows its setting.
 */
function SettingsChips({
  parts,
  menu,
  onSettings,
}: {
  readonly parts: readonly LinePart[];
  readonly menu: OpenMenu | null;
  readonly onSettings: (picker: PickerKind) => void;
}) {
  const anchored = parts.some((part) => part.picker === menu?.picker);
  return (
    <>
      {parts.map((part) => (
        <span key={part.picker} className="chip-anchor">
          <button
            type="button"
            className="chip"
            title={wordKeyedTitle(PICKER_NAMES[part.picker], PICKER_KEYS_BY_KIND[part.picker])}
            onClick={() => onSettings(part.picker)}
          >
            {part.label} <b>{part.value}</b>
          </button>
          {menu?.picker === part.picker ? menu.node : null}
        </span>
      ))}
      {menu === null || anchored ? null : <span className="chip-anchor">{menu.node}</span>}
    </>
  );
}
