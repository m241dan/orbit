import {
  type ChangeEvent,
  type DragEvent,
  type ReactNode,
  useCallback,
  useId,
  useRef,
} from "react";
import { type PickedAttachment, type PromptFocus, SEND_KEY } from "../control/prompt-keys";
import { CYCLE_CONVERSATIONS_KEY } from "../control/tab-keys";
import {
  ATTACH_LABEL,
  ATTACHED_FILES_LABEL,
  type PromptFile,
  wordFile,
  wordRemoveLabel,
} from "../view/attachments";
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
import { takeChosenFiles } from "./chosenFiles";
import { Avatar } from "./EntryView";
import { useFitHeight } from "./fitHeight";
import { Icon } from "./Icon";
import { Kbd } from "./Kbd";

function bindFocus(box: HTMLTextAreaElement): PromptFocus {
  return {
    focus: () => {
      box.focus();
      box.setSelectionRange(box.value.length, box.value.length);
    },
    blur: () => box.blur(),
  };
}

export interface OpenMenu {
  readonly picker: PickerKind;
  readonly node: ReactNode;
}

export interface ComposerActions {
  readonly onRecipient: () => void;
  readonly onSettings: (picker: PickerKind) => void;
  readonly onSend: () => void;
  readonly onAttach: (files: readonly PickedAttachment[]) => void;
  readonly onRemove: (index: number) => void;
}

/** What focuses its text box goes to `onBox`, and `null` once it's gone. */
export function Prompt({
  banners,
  title,
  placeholder,
  text,
  files,
  attachRefusal,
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
  readonly files: readonly PromptFile[];
  readonly attachRefusal: string | null;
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
  const onDrop = (event: DragEvent<HTMLElement>) => {
    event.preventDefault();
    actions.onAttach([...event.dataTransfer.files]);
  };
  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: dropping files is a pointer's shortcut; the attach button does the same from the keyboard.
    <section
      className="composer-wrap"
      onDragOver={(event) => event.preventDefault()}
      onDrop={onDrop}
    >
      {banners}
      <div className={`composer${selected ? " selected" : ""}`}>
        <FileChips files={files} onRemove={actions.onRemove} />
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
          <AttachButton refusal={attachRefusal} onAttach={actions.onAttach} />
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

function FileChips({
  files,
  onRemove,
}: {
  readonly files: readonly PromptFile[];
  readonly onRemove: (index: number) => void;
}) {
  if (files.length === 0) {
    return null;
  }
  return (
    <ul className="composer-files" aria-label={ATTACHED_FILES_LABEL}>
      {files.map((file, index) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: files may share a name, and each is removed by its place.
        <li key={`${index}:${file.name}`} className="chip file">
          {wordFile(file)}
          <button
            type="button"
            aria-label={wordRemoveLabel(file.name)}
            onClick={() => onRemove(index)}
          >
            <Icon name="CROSS" />
          </button>
        </li>
      ))}
    </ul>
  );
}

function AttachButton({
  refusal,
  onAttach,
}: {
  readonly refusal: string | null;
  readonly onAttach: (files: readonly PickedAttachment[]) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const onChange = (event: ChangeEvent<HTMLInputElement>) => {
    const files = takeChosenFiles(event.currentTarget);
    onAttach(files);
  };
  return (
    <>
      <input ref={input} type="file" multiple hidden onChange={onChange} />
      <button
        type="button"
        className="attach"
        title={refusal ?? ATTACH_LABEL}
        aria-label={ATTACH_LABEL}
        disabled={refusal !== null}
        onClick={() => input.current?.click()}
      >
        <Icon name="ATTACH" />
      </button>
    </>
  );
}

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
