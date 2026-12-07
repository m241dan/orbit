import { Fragment, useCallback, useId } from "react";
import type { PromptFocus } from "../control/prompt-keys";
import { promptRows } from "../view/prompt";
import type { LinePart, PickerKind } from "../view/settings";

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

/**
 * The prompt box at the bottom, under the line saying what the active session is doing while the
 * session's viewed read-only, `viewing`, the line saying the run is `paused`, while it is, and the
 * line in red saying the session is `halted` because storage failed, while it is, titled
 * `title`, holding `text`, saying `placeholder` while it's
 * empty and `note` by it if there is one, outlined while it's `selected`, with the `settings`
 * line under it once there is one. It wraps its text and grows a line at a time up to eight, then
 * scrolls. Typing or pasting calls `onType` with the text, focusing it `onSelect`, a click on a
 * part of the settings line `onSettings` with its picker, and what focuses it goes to `onBox`,
 * and `null` once it's gone. Its keys are the app's bindings, so `enter` sends rather than typing
 * a newline.
 */
export function Prompt({
  viewing = null,
  paused = null,
  halted = null,
  title,
  placeholder,
  text,
  note,
  selected,
  settings,
  onBox,
  onType,
  onSelect,
  onSettings,
}: {
  readonly viewing?: string | null;
  readonly paused?: string | null;
  readonly halted?: string | null;
  readonly title: string;
  readonly placeholder: string;
  readonly text: string;
  readonly note: string | null;
  readonly selected: boolean;
  readonly settings: readonly LinePart[] | null;
  readonly onBox: (focus: PromptFocus | null) => void;
  readonly onType: (text: string) => void;
  readonly onSelect: () => void;
  readonly onSettings: (picker: PickerKind) => void;
}) {
  const boxId = useId();
  const attached = useCallback(
    (box: HTMLTextAreaElement | null) => onBox(box === null ? null : bindFocus(box)),
    [onBox],
  );
  return (
    <section className={`prompt${selected ? " selected" : ""}`}>
      {viewing === null ? null : <p className="viewing-line">{viewing}</p>}
      {paused === null ? null : <p className="paused-line">{paused}</p>}
      {halted === null ? null : <p className="halt-line">{halted}</p>}
      <label htmlFor={boxId}>{title}</label>
      <textarea
        id={boxId}
        ref={attached}
        rows={promptRows(text)}
        placeholder={placeholder}
        value={text}
        onChange={(event) => onType(event.target.value)}
        onFocus={onSelect}
      />
      {note === null ? null : (
        <p className="prompt-note" role="alert">
          {note}
        </p>
      )}
      {settings === null ? null : <SettingsLine parts={settings} onSettings={onSettings} />}
    </section>
  );
}

/** The settings line, its `parts` between dots, a click on each calling `onSettings` with its picker. */
function SettingsLine({
  parts,
  onSettings,
}: {
  readonly parts: readonly LinePart[];
  readonly onSettings: (picker: PickerKind) => void;
}) {
  return (
    <p className="settings-line">
      {parts.map((part, index) => (
        <Fragment key={part.picker}>
          {index === 0 ? null : " · "}
          <button type="button" className="settings-part" onClick={() => onSettings(part.picker)}>
            {part.text}
          </button>
        </Fragment>
      ))}
    </p>
  );
}
