/** The keyboard's edge: each key pressed on the page run by the binding it names, if any. */

import { findBinding, isTyping, keyName, type Layers } from "../control/bindings";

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
export function pressKey(event: KeyboardEvent, layers: Layers): boolean {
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
