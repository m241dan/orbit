/** `key` is named as `docs/web/keys.md` names it. */
export interface Binding {
  readonly key: string;
  readonly run: () => void;
  readonly whileTyping?: boolean;
  readonly description?: string;
}

/** The focused window's keys first, the app's last; none while a modal asks about the link. */
export type Layers = readonly (readonly Binding[])[];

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

function findHeldKey(event: KeyboardEvent): string | null {
  const place = /^(?:Key|Digit)([A-Z0-9])$/.exec(event.code);
  return place === null ? null : String(place[1]).toLowerCase();
}

function isHeld(event: KeyboardEvent): boolean {
  return event.ctrlKey || event.altKey || event.metaKey;
}

function translateKey(key: string): string {
  const named = KEY_NAMES[key];
  if (named !== undefined) {
    return named;
  }
  return key.length === 1 ? key : key.toLowerCase();
}

function findBaseKey(event: KeyboardEvent): string {
  const held = isHeld(event) ? findHeldKey(event) : null;
  return held === null ? translateKey(event.key) : held;
}

const MODIFIERS: readonly [string, (event: KeyboardEvent) => boolean][] = [
  ["ctrl+", (event) => event.ctrlKey],
  ["alt+", (event) => event.altKey],
  ["meta+", (event) => event.metaKey],
];

/**
 * A key that types a character carries `shift` in it, as `J` does; another names it, as `shift+tab`
 * does.
 */
export function nameKey(event: KeyboardEvent): string {
  const base = findBaseKey(event);
  const shifted = event.shiftKey && (base.length > 1 || isHeld(event));
  const held = MODIFIERS.filter(([, isOn]) => isOn(event)).map(([prefix]) => prefix);
  return [...held, shifted ? "shift+" : "", base].join("");
}

export function isTyping(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) {
    return false;
  }
  return target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName);
}

export function worksWhileTyping(binding: Binding, typing: boolean): boolean {
  return !typing || binding.whileTyping === true;
}

export function findBinding(layers: Layers, name: string, typing: boolean): Binding | null {
  const usable = (binding: Binding) => binding.key === name && worksWhileTyping(binding, typing);
  return layers.flat().find(usable) ?? null;
}
