/**
 * The keyboard: each key pressed named as the TUI names it, and the bindings it runs, the
 * focused window's before the app's.
 */

import type { Binding } from "../control/bindings";
import { worksWhileTyping } from "../view/footer";

/** The TUI's names of the keys whose `KeyboardEvent.key` names them otherwise. */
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
function heldBase(event: KeyboardEvent): string | null {
  const place = /^(?:Key|Digit)([A-Z0-9])$/.exec(event.code);
  return place === null ? null : String(place[1]).toLowerCase();
}

/** Whether `event`'s key is held with `ctrl`, `alt` or `meta`. */
function isHeld(event: KeyboardEvent): boolean {
  return event.ctrlKey || event.altKey || event.metaKey;
}

/** The name of the key `key` names, as the TUI names it: `j`, `J`, `enter`, `f5`. */
function nameOf(key: string): string {
  const named = KEY_NAMES[key];
  if (named !== undefined) {
    return named;
  }
  return key.length === 1 ? key : key.toLowerCase();
}

/** The key `event` is of, without its modifiers: `j`, `J`, `enter`, `tab`. */
function baseName(event: KeyboardEvent): string {
  const held = isHeld(event) ? heldBase(event) : null;
  return held === null ? nameOf(event.key) : held;
}

/** The modifiers a key's name may carry, in the order it carries them. */
const MODIFIERS: readonly [string, (event: KeyboardEvent) => boolean][] = [
  ["ctrl+", (event) => event.ctrlKey],
  ["alt+", (event) => event.altKey],
  ["meta+", (event) => event.metaKey],
];

/**
 * The key `event` is of, as the TUI names it: `j`, `J`, `enter`, `esc`, `tab`, `shift+tab`,
 * `ctrl+p`, `alt+w`. A key that types a character carries `shift` in it, as `J` does; another
 * names it, as `shift+tab` does.
 */
export function keyName(event: KeyboardEvent): string {
  const base = baseName(event);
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

/**
 * The binding the key `name` runs among `layers`, the focused window's first, then the app's;
 * while `typing`, only one that works in an input.
 */
export function findBinding(
  layers: readonly (readonly Binding[])[],
  name: string,
  typing: boolean,
): Binding | null {
  const usable = (binding: Binding) => binding.key === name && worksWhileTyping(binding, typing);
  return layers.flat().find(usable) ?? null;
}

/**
 * Whether `event` is a key an input method is composing with, such as the `enter` confirming a
 * Japanese conversion; some browsers say so only by its key code, 229.
 */
function isComposing(event: KeyboardEvent): boolean {
  return event.isComposing || event.keyCode === 229;
}

/**
 * Run the binding among `layers` the key `event` is of, if any and nothing handled the key
 * already and no input method is composing with it, keeping the browser from acting on it too;
 * whether one ran.
 */
export function pressKey(event: KeyboardEvent, layers: readonly (readonly Binding[])[]): boolean {
  if (event.defaultPrevented || isComposing(event)) {
    return false;
  }
  const binding = findBinding(layers, keyName(event), isTyping(event.target));
  if (binding === null) {
    return false;
  }
  event.preventDefault();
  binding.run();
  return true;
}
