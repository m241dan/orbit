import { type KeyboardEvent, type ReactNode, useEffect, useId, useRef } from "react";
import type { AgentEntry } from "../protocol";
import type { TaskEditor as Editor, SettingPick, TextField } from "../state/taskEditor";
import {
  EFFORT_OPTIONS,
  EFFORT_TITLE,
  type Effort,
  LEVEL_DESCRIPTIONS,
  LEVEL_OPTIONS,
  labelEffort,
  listModelOptions,
  listRoleOptions,
  MODEL_TITLE,
  ROLE_TITLE,
  TASK_EDITOR_HINT,
  TASK_PROMPT_TITLE,
  TASK_SKILLS_TITLE,
  TASK_TITLE_TITLE,
  TOOL_ACCESS_TITLE,
  titleEditor,
  UNSET_EFFORT,
  WEB_TITLE,
  type WorkspaceLevel,
} from "../view/taskEditor";

/** The labels of the editor's buttons. */
export const CANCEL_LABEL = "Cancel";
export const SAVE_LABEL = "Save";

/** What the user does in the task editor, each told to its listener. */
export interface EditorActions {
  readonly onType: (field: TextField, text: string) => void;
  readonly onRole: (role: string) => void;
  readonly onPick: (pick: SettingPick) => void;
  readonly onSave: () => void;
  readonly onCancel: () => void;
}

/** What the editor offers: the workspace's `agents`, and the model `choices` with their `ids`. */
export interface EditorChoices {
  readonly agents: readonly AgentEntry[];
  readonly choices: readonly string[];
  readonly ids: Readonly<Record<string, string>>;
}

/**
 * The task editor showing `editor`, its seven fields offering what `offered` says, and why its
 * last save was refused, if it was, its Save button disabled while a save awaits the control
 * plane's answer; what the user does goes to `actions`. Its title field takes
 * the focus; `tab` and `shift+tab` move between the fields, wrapping round, arrows pick within
 * a picker, and `enter` saves, but in the prompt, where it adds a line, and on a button, which it
 * presses. `esc` and `ctrl+s` are bound on the page.
 */
export function TaskEditor({
  editor,
  offered,
  actions,
}: {
  readonly editor: Editor;
  readonly offered: EditorChoices;
  readonly actions: EditorActions;
}) {
  const titleId = useId();
  const first = useRef<HTMLInputElement>(null);
  const last = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    first.current?.focus();
  }, []);
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (isSaving(event)) {
      event.preventDefault();
      actions.onSave();
    } else if (event.key === "Tab" && wrapFocus(event, first.current, last.current)) {
      event.preventDefault();
    }
  };
  const { onType } = actions;
  return (
    <div className="backdrop">
      <div
        className="modal task-editor"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onKeyDown={onKeyDown}
      >
        <h2 id={titleId}>{titleEditor(editor.taskId)}</h2>
        <label className="field">
          {TASK_TITLE_TITLE}
          <input
            ref={first}
            value={editor.title}
            onChange={(event) => onType("title", event.target.value)}
          />
        </label>
        <label className="field">
          {TASK_PROMPT_TITLE}
          <textarea
            rows={6}
            value={editor.body}
            onChange={(event) => onType("body", event.target.value)}
          />
        </label>
        <Picker
          legend={ROLE_TITLE}
          options={listRoleOptions(offered.agents, editor.role).map(({ name, label }) => ({
            key: name,
            label,
          }))}
          checked={editor.role}
          onPick={actions.onRole}
        />
        <label className="field">
          {TASK_SKILLS_TITLE}
          <input value={editor.skills} onChange={(event) => onType("skills", event.target.value)} />
        </label>
        <SettingsPickers editor={editor} offered={offered} onPick={actions.onPick} />
        {editor.note === null ? null : (
          <p className="editor-note" role="alert">
            {editor.note}
          </p>
        )}
        <div className="choices">
          <span className="hint">{TASK_EDITOR_HINT}</span>
          <button type="button" onClick={actions.onCancel}>
            {CANCEL_LABEL}
          </button>
          <button
            ref={last}
            type="button"
            aria-disabled={editor.stage === "saving"}
            onClick={actions.onSave}
          >
            {SAVE_LABEL}
          </button>
        </div>
      </div>
    </div>
  );
}

/**
 * The editor's model, tool access and effort pickers, showing `editor`'s settings, offering the
 * models `offered`, each with the id it resolves to muted beside it; what's picked goes to
 * `onPick`.
 */
function SettingsPickers({
  editor,
  offered,
  onPick,
}: {
  readonly editor: Editor;
  readonly offered: EditorChoices;
  readonly onPick: (pick: SettingPick) => void;
}) {
  const { model, workspace_level: level, web, effort } = editor.settings;
  const models = listModelOptions(offered.choices, offered.ids, model);
  return (
    <>
      <Picker
        legend={MODEL_TITLE}
        options={models.map((option) => ({
          key: option.model ?? "",
          label: (
            <>
              {option.label}
              {option.id === null ? null : <span className="model-id">{`  ${option.id}`}</span>}
            </>
          ),
        }))}
        checked={model ?? ""}
        onPick={(key) => onPick({ field: "model", value: key === "" ? null : key })}
      />
      <Picker
        legend={TOOL_ACCESS_TITLE}
        options={LEVEL_OPTIONS.map((option) => ({
          key: option,
          label: LEVEL_DESCRIPTIONS[option],
        }))}
        checked={level}
        onPick={(key) => onPick({ field: "workspace_level", value: key as WorkspaceLevel })}
      >
        <label className="choice">
          <input
            type="checkbox"
            checked={web}
            onChange={(event) => onPick({ field: "web", value: event.target.checked })}
          />
          {WEB_TITLE}
        </label>
      </Picker>
      <Picker
        legend={EFFORT_TITLE}
        options={EFFORT_OPTIONS.map((option) => ({
          key: labelEffort(option),
          label: labelEffort(option),
        }))}
        checked={labelEffort(effort)}
        onPick={(key) =>
          onPick({ field: "effort", value: key === UNSET_EFFORT ? null : (key as Effort) })
        }
      />
    </>
  );
}

/** An option of a picker: the `key` picking it, and its `label`. */
interface PickerOption {
  readonly key: string;
  readonly label: ReactNode;
}

/**
 * A picker titled `legend`, its `options` radio buttons, of which `checked` is, so `tab` reaches
 * it as one field and arrows pick within it; the key picked goes to `onPick`. `children` follow
 * the options.
 */
function Picker({
  legend,
  options,
  checked,
  onPick,
  children,
}: {
  readonly legend: string;
  readonly options: readonly PickerOption[];
  readonly checked: string;
  readonly onPick: (key: string) => void;
  readonly children?: ReactNode;
}) {
  const name = useId();
  return (
    <fieldset className="picker">
      <legend>{legend}</legend>
      {options.map((option) => (
        <label key={option.key} className="choice">
          <input
            type="radio"
            name={name}
            value={option.key}
            checked={option.key === checked}
            onChange={() => onPick(option.key)}
          />
          {option.label}
        </label>
      ))}
      {children}
    </fieldset>
  );
}

/**
 * Whether the `tab` of `event` wrapped round, focusing the `first` field from the `last`, or the
 * last from the first with `shift`.
 */
function wrapFocus(
  event: KeyboardEvent<HTMLDivElement>,
  first: HTMLElement | null,
  last: HTMLElement | null,
): boolean {
  const [from, to] = event.shiftKey ? [first, last] : [last, first];
  if (event.target !== from) {
    return false;
  }
  to?.focus();
  return true;
}

/**
 * Whether the key `event` saves the editor: `enter`, unless an input method composes with it, or
 * it's in the prompt, where it adds a line, or on a button, which it presses.
 */
function isSaving(event: KeyboardEvent<HTMLDivElement>): boolean {
  const target = event.target as HTMLElement;
  const composing = event.nativeEvent.isComposing || event.keyCode === 229;
  return event.key === "Enter" && !composing && !["TEXTAREA", "BUTTON"].includes(target.tagName);
}
