import { findBinding, isTyping, type Layers, nameKey } from "../control/bindings";

/** Some browsers say an input method is composing only by the key code 229. */
function isComposing(event: KeyboardEvent): boolean {
  return event.isComposing || event.keyCode === 229;
}

export function pressKey(event: KeyboardEvent, layers: Layers): boolean {
  if (event.defaultPrevented || isComposing(event)) {
    return false;
  }
  const binding = findBinding(layers, nameKey(event), isTyping(event.target));
  if (binding === null) {
    return false;
  }
  event.preventDefault();
  binding.run();
  return true;
}
