/**
 * The keys a controller binds, which the page frame runs on the keys pressed: each key named as
 * `docs/web/keys.md` names it, and the binding it runs, the focused window's before the app's.
 */

/**
 * A key, named as the keys table names it, and what it does; `whileTyping` if it works in an input, and
 * the `description` it's known by, if it has one.
 */
export interface Binding {
  readonly key: string;
  readonly run: () => void;
  readonly whileTyping?: boolean;
  readonly description?: string;
}

/** The keys the app binds, the focused window's first; none while a modal asks about the link. */
export type Layers = readonly (readonly Binding[])[];

/** The keys table's names of the keys whose `KeyboardEvent.key` names them otherwise. */
const KEY_NAMES: Readonly<Record<string, string>> = {
  Enter: "enter",
  Escape: "esc",
  Tab: "tab",
  ArrowUp: "up",
  ArrowDown: "down",
  ArrowLeft: "left",
  ArrowRight: "right",
  Backspace: "backspace",
  Delete: "delete",
  Home: "home",
  End: "end",
  PageUp: "pageup",
  PageDown: "pagedown",
  " ": "space",
};

/** What a key held with `ctrl`, `alt` or `meta` names, from the key's place, not what it types. */
function findHeldKey(event: KeyboardEvent): string | null {
  const place = /^(?:Key|Digit)([A-Z0-9])$/.exec(event.code);
  return place === null ? null : String(place[1]).toLowerCase();
}

/** Whether `event`'s key is held with `ctrl`, `alt` or `meta`. */
function isHeld(event: KeyboardEvent): boolean {
  return event.ctrlKey || event.altKey || event.metaKey;
}

/** The name of the key `key` names, as the keys table names it: `j`, `J`, `enter`, `f5`. */
function translateKey(key: string): string {
  const named = KEY_NAMES[key];
  if (named !== undefined) {
    return named;
  }
  return key.length === 1 ? key : key.toLowerCase();
}

/** The key `event` is of, without its modifiers: `j`, `J`, `enter`, `tab`. */
function findBaseKey(event: KeyboardEvent): string {
  const held = isHeld(event) ? findHeldKey(event) : null;
  return held === null ? translateKey(event.key) : held;
}

/** The modifiers a key's name may carry, in the order it carries them. */
const MODIFIERS: readonly [string, (event: KeyboardEvent) => boolean][] = [
  ["ctrl+", (event) => event.ctrlKey],
  ["alt+", (event) => event.altKey],
  ["meta+", (event) => event.metaKey],
];

/**
 * The key `event` is of, as the keys table names it: `j`, `J`, `enter`, `esc`, `tab`, `shift+tab`,
 * `ctrl+p`, `alt+w`. A key that types a character carries `shift` in it, as `J` does; another
 * names it, as `shift+tab` does.
 */
export function nameKey(event: KeyboardEvent): string {
  const base = findBaseKey(event);
  const shifted = event.shiftKey && (base.length > 1 || isHeld(event));
  const held = MODIFIERS.filter(([, isOn]) => isOn(event)).map(([prefix]) => prefix);
  return [...held, shifted ? "shift+" : "", base].join("");
}

/** Whether `target` takes typing: an input, a text area, a select or editable text. */
export function isTyping(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) {
    return false;
  }
  return target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName);
}

/** Whether `binding` runs: any binding does, but while `typing`, only one that works in an input. */
export function worksWhileTyping(binding: Binding, typing: boolean): boolean {
  return !typing || binding.whileTyping === true;
}

/**
 * The binding the key `name` runs among `layers`, the focused window's first, then the app's;
 * while `typing`, only one that works in an input.
 */
export function findBinding(layers: Layers, name: string, typing: boolean): Binding | null {
  const usable = (binding: Binding) => binding.key === name && worksWhileTyping(binding, typing);
  return layers.flat().find(usable) ?? null;
}
