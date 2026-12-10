import {
  Fragment,
  type KeyboardEvent,
  type ReactNode,
  type Ref,
  useEffect,
  useId,
  useRef,
} from "react";
import type { AgentEntry, TaskState } from "../protocol";
import type { TaskEditor as Editor, SettingPick, TextField } from "../state/taskEditor";
import {
  CANCEL_LABEL,
  EFFORT_OPTIONS,
  EFFORT_TITLE,
  type Effort,
  LEVEL_DESCRIPTIONS,
  LEVEL_OPTIONS,
  labelEffort,
  labelModelOption,
  listModelOptions,
  listRoleOptions,
  MODEL_TITLE,
  ROLE_TITLE,
  SAVE_LABEL,
  TASK_EDITOR_HINT,
  TASK_PROMPT_TITLE,
  TASK_SKILLS_HELP,
  TASK_SKILLS_TITLE,
  TASK_TITLE_TITLE,
  TOOL_ACCESS_TITLE,
  titleEditor,
  UNSET_EFFORT,
  WEB_TITLE,
  type WorkspaceLevel,
  wordEditorSubtitle,
} from "../view/taskEditor";
import { Kbd } from "./Kbd";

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
 * The task editor showing `editor`, headed with the task `task` it edits, if it edits one, its
 * status and who edited it under the title, its seven fields offering what `offered` says, and why its
 * last save was refused, if it was, its Save button disabled while a save awaits the control
 * plane's answer; what the user does goes to `actions`. Its title field takes
 * the focus; `tab` and `shift+tab` move between the fields, wrapping round, arrows pick within
 * a picker, and `enter` saves, but in the prompt, where it adds a line, and on a button, which it
 * presses. `esc` and `ctrl+s` are bound on the page.
 */
export function TaskEditor({
  editor,
  task,
  offered,
  actions,
}: {
  readonly editor: Editor;
  readonly task: TaskState | null;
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
  return (
    <div className="overlay">
      <div
        className="dialog task-editor"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onKeyDown={onKeyDown}
      >
        <div className="dialog-head">
          <h2 id={titleId}>{titleEditor(editor.taskId)}</h2>
          {task === null ? null : <p>{wordEditorSubtitle(task)}</p>}
        </div>
        <div className="dialog-body">
          <TextFields editor={editor} offered={offered} first={first} actions={actions} />
          <SettingsPickers editor={editor} offered={offered} onPick={actions.onPick} />
          {editor.note === null ? null : (
            <p className="editor-note" role="alert">
              {editor.note}
            </p>
          )}
        </div>
        <EditorFoot editor={editor} last={last} actions={actions} />
      </div>
    </div>
  );
}

/**
 * The editor's foot: its hint, each key a badge, its Cancel button and its primary Save button, held by `last`,
 * disabled while `editor`'s save awaits the control plane's answer; presses go to `actions`.
 */
function EditorFoot({
  editor,
  last,
  actions,
}: {
  readonly editor: Editor;
  readonly last: Ref<HTMLButtonElement>;
  readonly actions: EditorActions;
}) {
  return (
    <div className="dialog-foot">
      <EditorHint />
      <button type="button" className="btn" onClick={actions.onCancel}>
        {CANCEL_LABEL}
      </button>
      <button
        type="button"
        className="btn btn-primary"
        aria-disabled={editor.stage === "saving"}
        onClick={actions.onSave}
        ref={last}
      >
        {SAVE_LABEL}
      </button>
    </div>
  );
}

/** The editor's hint: each of its parts' keys as badges, then what they do, `·` between parts. */
function EditorHint() {
  return (
    <span className="hint">
      {TASK_EDITOR_HINT.map(({ keys, does }, part) => (
        <Fragment key={does}>
          {part === 0 ? null : " · "}
          {keys.map((key, index) => (
            <Fragment key={key}>
              {index === 0 ? null : "/"}
              <Kbd name={key} reading="read" />
            </Fragment>
          ))}{" "}
          {does}
        </Fragment>
      ))}
    </span>
  );
}

/**
 * The editor's title, prompt, role and skills fields, showing `editor`'s, the title held by
 * `first`; what's typed goes to `onType`, and the role picked to `onRole`.
 */
function TextFields({
  editor,
  offered,
  first,
  actions,
}: {
  readonly editor: Editor;
  readonly offered: EditorChoices;
  readonly first: Ref<HTMLInputElement>;
  readonly actions: EditorActions;
}) {
  const ids = { title: useId(), body: useId(), skills: useId(), help: useId() };
  const { onType } = actions;
  return (
    <>
      <div className="field">
        <label htmlFor={ids.title}>{TASK_TITLE_TITLE}</label>
        <input
          id={ids.title}
          ref={first}
          className="input"
          value={editor.title}
          onChange={(event) => onType("title", event.target.value)}
        />
      </div>
      <div className="field">
        <label htmlFor={ids.body}>{TASK_PROMPT_TITLE}</label>
        <textarea
          id={ids.body}
          className="textarea"
          rows={4}
          value={editor.body}
          onChange={(event) => onType("body", event.target.value)}
        />
      </div>
      <Segmented
        legend={ROLE_TITLE}
        options={listRoleOptions(offered.agents, editor.role).map(({ name, label }) => ({
          key: name,
          label,
        }))}
        checked={editor.role}
        onPick={actions.onRole}
      />
      <div className="field">
        <label htmlFor={ids.skills}>{TASK_SKILLS_TITLE}</label>
        <input
          id={ids.skills}
          className="input"
          aria-describedby={ids.help}
          value={editor.skills}
          onChange={(event) => onType("skills", event.target.value)}
        />
        <span id={ids.help} className="help">
          {TASK_SKILLS_HELP}
        </span>
      </div>
    </>
  );
}

/**
 * The editor's model select, effort and tool access pickers and web access checkbox, showing
 * `editor`'s settings, offering the models `offered`; what's picked goes to `onPick`.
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
  const { workspace_level: level, web, effort } = editor.settings;
  return (
    <>
      <div className="row settings-row">
        <ModelSelect editor={editor} offered={offered} onPick={onPick} />
        <Segmented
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
      </div>
      <Segmented
        legend={TOOL_ACCESS_TITLE}
        options={LEVEL_OPTIONS.map((option) => ({ key: option, label: option }))}
        checked={level}
        help={LEVEL_DESCRIPTIONS[level]}
        onPick={(key) => onPick({ field: "workspace_level", value: key as WorkspaceLevel })}
      >
        <label className="check">
          <input
            type="checkbox"
            checked={web}
            onChange={(event) => onPick({ field: "web", value: event.target.checked })}
          />
          {WEB_TITLE}
        </label>
      </Segmented>
    </>
  );
}

/**
 * The model select, showing `editor`'s model as its alias with the id it resolves to muted
 * beside it, offering the default and the models `offered`, each listed with its id; what's
 * picked goes to `onPick`.
 */
function ModelSelect({
  editor,
  offered,
  onPick,
}: {
  readonly editor: Editor;
  readonly offered: EditorChoices;
  readonly onPick: (pick: SettingPick) => void;
}) {
  const id = useId();
  const { model } = editor.settings;
  const models = listModelOptions(offered.choices, offered.ids, model);
  return (
    <div className="field">
      <label htmlFor={id}>{MODEL_TITLE}</label>
      <div className="select model-select">
        {models
          .filter((option) => option.model === model)
          .map((option) => (
            <span key={option.label} className="model-face" aria-hidden="true">
              {option.label}
              {option.id === null ? null : <span className="model-id">{option.id}</span>}
            </span>
          ))}
        <select
          id={id}
          value={model ?? ""}
          onChange={(event) =>
            onPick({ field: "model", value: event.target.value === "" ? null : event.target.value })
          }
        >
          {models.map((option) => (
            <option key={option.model ?? ""} value={option.model ?? ""}>
              {labelModelOption(option)}
            </option>
          ))}
        </select>
      </div>
    </div>
  );
}

/** An option of a picker: the `key` picking it, and its `label`. */
interface PickerOption {
  readonly key: string;
  readonly label: string;
}

/**
 * A segmented picker titled `legend`, a radio group of its `options`, of which `checked` is, so
 * `tab` reaches it as one field and arrows pick within it; the key picked goes to `onPick`.
 * `children` follow the group, beside it, and `help`, if given, is the line under it, describing
 * the group.
 */
function Segmented({
  legend,
  options,
  checked,
  onPick,
  help = null,
  children,
}: {
  readonly legend: string;
  readonly options: readonly PickerOption[];
  readonly checked: string;
  readonly onPick: (key: string) => void;
  readonly help?: string | null;
  readonly children?: ReactNode;
}) {
  const name = useId();
  const legendId = useId();
  const helpId = useId();
  return (
    <div className="field">
      <span id={legendId} className="field-label">
        {legend}
      </span>
      <div className="segmented-line">
        <div
          className="segmented"
          role="radiogroup"
          aria-labelledby={legendId}
          aria-describedby={help === null ? undefined : helpId}
        >
          {options.map((option) => (
            <label key={option.key}>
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
        </div>
        {children}
      </div>
      {help === null ? null : (
        <span id={helpId} className="help">
          {help}
        </span>
      )}
    </div>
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
